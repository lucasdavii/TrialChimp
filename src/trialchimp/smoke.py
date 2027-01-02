import asyncio
import re
import time
from collections.abc import Awaitable, Callable
from contextlib import nullcontext
from dataclasses import InitVar, dataclass, field, replace
from typing import Literal

import httpx

from trialchimp.auth import AuthError, RequestAuth, private_transport_logs
from trialchimp.contract import (
    ContractError,
    ResponseContract,
    check_response,
    compile_contracts,
)
from trialchimp.http_client import response_origin

MAX_CASES = 20
MAX_PATH_LENGTH = 1024
RUN_SECONDS = 30
INVESTIGATION_SECONDS = 60
Outcome = Literal["passed", "failed", "communication_error", "not_run", "inconclusive", "interrupted"]
FailurePolicy = Literal["continue", "fail-fast", "interactive"]
Decision = Literal["next", "all", "stop"]


class PlanError(ValueError):
    pass


@dataclass(frozen=True)
class SmokeCase:
    method: str
    path: str
    expected_status: int


@dataclass(frozen=True)
class SmokePlan:
    cases: tuple[SmokeCase, ...]
    timeout: int
    openapi: InitVar[bytes | None] = None
    contracts: tuple[ResponseContract | None, ...] = field(init=False, default=(), repr=False)

    def __post_init__(self, openapi) -> None:
        from trialchimp.suite import AuthoredCase

        if type(self.timeout) is not int or not 1 <= self.timeout <= RUN_SECONDS:
            raise PlanError(f"Smoke timeout must be between 1 and {RUN_SECONDS} seconds.")
        if not isinstance(self.cases, tuple) or not 1 <= len(self.cases) <= MAX_CASES:
            raise PlanError(f"Specify between 1 and {MAX_CASES} smoke cases.")
        authored_ids = set()
        for index, case in enumerate(self.cases, 1):
            if (
                not isinstance(case, SmokeCase)
                or type(case.method) is not str
                or (case.method not in ("GET", "HEAD")
                    and not (case.method == "POST" and isinstance(case, AuthoredCase)))
                or type(case.expected_status) is not int
                or not 200 <= case.expected_status <= 599
                or type(case.path) is not str
                or len(case.path) > MAX_PATH_LENGTH
                or not re.fullmatch(r"/[A-Za-z0-9._~/-]*", case.path)
                or "//" in case.path
                or any(segment in (".", "..") for segment in case.path.split("/"))
            ):
                raise PlanError(
                    f"Invalid case {index}. Use GET or HEAD, a plain absolute path and status 200 to 599."
                )
            if isinstance(case, AuthoredCase):
                case.validate()
                if case.case_id in authored_ids:
                    raise PlanError("[suite_invalid] Check suite-wide unique case IDs. No cases were sent.")
                authored_ids.add(case.case_id)
        if openapi is None and any(getattr(case, "contract", False) for case in self.cases):
            raise PlanError("Supply --openapi for cases requiring a contract.")
        if openapi is not None:
            if not isinstance(openapi, bytes):
                raise ContractError("contract_document")
            object.__setattr__(self, "contracts", compile_contracts(openapi, self.cases))
            for case, contract in zip(self.cases, self.contracts):
                if getattr(case, "comparisons", ()) and contract is not None and contract.validator is None:
                    raise PlanError("[suite_invalid] Contract does not allow a JSON body. No cases were sent.")


@dataclass(frozen=True)
class CaseResult:
    index: int
    method: str
    expected_status: int
    outcome: Outcome
    observed_status: int | None = None
    origin: Literal["direct", "api", "proxy", "unknown"] | None = None
    reason: str | None = None
    rule: str | None = None
    expected_kind: str | None = None
    observed_kind: str | None = None
    case_id: str | None = None
    checked_contract: bool = False


@dataclass(frozen=True)
class SmokeResult:
    target: Literal["url", "docker"]
    duration_seconds: float
    cases: tuple[CaseResult, ...]
    contract_mode: bool = False
    stop_reason: str | None = None
    transport_failure: str | None = None


def _direct_transport():
    return httpx.AsyncHTTPTransport(verify=True, trust_env=False, retries=0, http2=False)


class _AuthenticatedTransport:
    def __init__(self, transport: httpx.AsyncBaseTransport | None):
        self.transport = transport
        self.failure: str | None = None

    async def __aenter__(self) -> httpx.AsyncBaseTransport | None:
        with private_transport_logs():
            try:
                if self.transport is None:
                    self.transport = _direct_transport()
                await self.transport.__aenter__()
            except Exception:  # noqa: BLE001 - Não propaga detalhes internos do transporte autenticado.
                self.failure = "auth_transport_open"
                return None
        return self.transport

    async def __aexit__(self, exc_type, exc, traceback):
        if self.transport is None or self.failure is not None:
            return
        with private_transport_logs():
            try:
                await self.transport.__aexit__(exc_type, exc, traceback)
            except Exception:  # noqa: BLE001 - Preserva os resultados e a causa anterior da interrupção.
                self.failure = "auth_transport_close"


def case_result(plan, index, case, outcome, reason):
    return CaseResult(index + 1, case.method, case.expected_status, outcome, reason=reason,
                      case_id=getattr(case, "case_id", None),
                      checked_contract=bool(plan.contracts and plan.contracts[index]))


def stopped_before_run(plan, selected, *, proxied):
    indices = selected if selected is not None else range(len(plan.cases))
    cases = tuple(case_result(plan, i, plan.cases[i], "not_run", "cancelled") for i in indices)
    return SmokeResult("docker" if proxied else "url", 0, cases, bool(plan.contracts), "cancelled")


@dataclass
class _Budget:
    execution_deadline: float
    session_deadline: float
    investigation: float = INVESTIGATION_SECONDS

    def request_timeout(self, case_timeout):
        return min(case_timeout, min(self.execution_deadline, self.session_deadline) - time.monotonic())

    def expired(self, now=None):
        if now is None:
            now = time.monotonic()
        if now >= min(self.session_deadline, self.execution_deadline):
            return "session_expired" if self.session_deadline <= self.execution_deadline else "run_deadline"
        return None

    async def investigate(self, result, decide):
        started = time.monotonic()
        if reason := self.expired(started):
            return "stop", reason
        deadline = min(started + self.investigation, self.session_deadline)
        try:
            if started >= deadline:
                raise TimeoutError
            async with asyncio.timeout(deadline - started):
                decision = await decide(result, deadline)
            if time.monotonic() >= deadline:
                raise TimeoutError
            return decision, None
        except TimeoutError:
            reason = "session_expired" if deadline == self.session_deadline else "investigation_deadline"
            return "stop", reason
        finally:
            elapsed = max(0, time.monotonic() - started)
            self.execution_deadline += elapsed
            self.investigation -= elapsed


def validate_origin(url: httpx.URL, *, proxied: bool = False) -> None:
    if (
        url.scheme not in ("http", "https") or not url.host or url.userinfo
        or url.raw_path != b"/" or url.fragment or url.port == 0
        or (proxied and (url.scheme != "http" or url.host != "127.0.0.1" or url.port is None))
    ):
        raise PlanError("Supply an HTTP or HTTPS origin without credentials, path, query or fragment.")


async def run_smoke(
    plan: SmokePlan, url: httpx.URL, *, proxied: bool = False,
    transport: httpx.AsyncBaseTransport | None = None, selected: tuple[int, ...] | None = None,
    confirmation: str | None = None,
    policy: FailurePolicy | None = None,
    decide: Callable[[CaseResult, float], Awaitable[Decision]] | None = None,
    auth: RequestAuth | None = None,
) -> SmokeResult:
    validate_origin(url, proxied=proxied)
    if auth is not None:
        if proxied:
            raise AuthError("[auth_request] Authentication is only supported for direct HTTPS requests.")
        auth.validate_origin(url)
    cases = plan.cases
    if any(hasattr(case, "case_id") for case in cases):
        from copy import deepcopy

        for case in cases:
            if hasattr(case, "case_id"):
                case.validate()
        cases = deepcopy(cases)
    if selected is None and any(hasattr(case, "case_id") for case in plan.cases):
        raise PlanError("Select suite cases explicitly.")
    if selected is not None and (not selected or any(type(i) is not int or not 0 <= i < len(plan.cases)
                                                      for i in selected)):
        raise PlanError("Invalid suite selection.")
    writes = selected is not None and any(cases[i].method == "POST" for i in selected)
    if policy is None:
        policy = "interactive" if writes else "continue"
    if policy not in ("continue", "fail-fast", "interactive") or (policy != "interactive" and decide is not None):
        raise PlanError("Invalid failure policy.")
    lease = None
    if writes:
        if not proxied or transport is not None or confirmation != "RUN" or policy != "interactive":
            raise PlanError("POST requires RUN confirmation and an active trusted Docker demo session.")
        try:
            from trialchimp.docker_environment import claim_post_session
        except ModuleNotFoundError:
            raise PlanError("POST requires the Docker extra and a trusted demo session.") from None

        lease = claim_post_session(url)
        if lease is None:
            raise PlanError("POST requires an active trusted Docker demo session. No cases were sent.")
    if policy == "interactive" and decide is None:
        raise PlanError("Interactive failure policy requires a decision handler.")
    session_deadline = float("inf")
    if proxied:
        try:
            from trialchimp.docker_environment import demo_session_deadline

            session_deadline = demo_session_deadline(url)
        except ModuleNotFoundError:
            pass
    started = time.monotonic()
    budget = _Budget(started + RUN_SECONDS, session_deadline)
    results = []
    indices = tuple(i for i in range(len(cases)) if selected is None or i in selected)
    stop = None
    in_flight = None
    authenticated = _AuthenticatedTransport(transport) if auth is not None else None
    try:
        if authenticated is None and transport is None:
            transport = _direct_transport()
        async with (authenticated if authenticated is not None else transport) as opened:
            if authenticated is not None:
                transport = opened
            for i in indices if transport is not None else ():
                stop = "session_expired" if lease is not None and not lease.active else budget.expired()
                if stop:
                    break
                case = cases[i]
                contract = plan.contracts[i] if plan.contracts else None
                timeout = budget.request_timeout(plan.timeout)
                if timeout <= 0:
                    stop = budget.expired() or "run_deadline"
                    break
                in_flight = i
                result = await _run_case(transport, url, i + 1, case, timeout, proxied=proxied, contract=contract,
                                         auth=auth)
                if hasattr(case, "case_id"):
                    result = replace(result, case_id=case.case_id, checked_contract=bool(contract))
                results.append(result)
                in_flight = None
                if result.outcome == "passed" or len(results) == len(indices):
                    continue
                if stop := budget.expired():
                    break
                if policy == "fail-fast":
                    stop = "fail_fast"
                    break
                if policy == "interactive":
                    choice, stop = await budget.investigate(result, decide)
                    if choice == "all":
                        policy = "continue"
                    elif choice != "next":
                        stop = stop or "user_stopped"
                        break
    except (asyncio.CancelledError, KeyboardInterrupt):
        stop = "cancelled"
        if in_flight is not None and len(results) < len(indices) and in_flight == indices[len(results)]:
            results.append(case_result(plan, in_flight, cases[in_flight], "interrupted", stop))
    transport_failure = authenticated.failure if authenticated is not None else None
    stop = stop or transport_failure
    results.extend(case_result(plan, i, cases[i], "not_run", stop) for i in indices[len(results):])
    return SmokeResult("docker" if proxied else "url", time.monotonic() - started,
                       tuple(results), bool(plan.contracts), stop, transport_failure)


async def _run_case(transport, url, index, case, timeout, *, proxied, contract, auth=None):
    comparisons = getattr(case, "comparisons", ())
    headers = dict(getattr(case, "headers", ()))
    if contract or comparisons:
        headers.update({"Accept-Encoding": "identity", "Accept": "application/json"})
    body = getattr(case, "body", None)
    if body is not None:
        headers["Content-Type"] = "application/json"
    request = httpx.Request(
        case.method, url.copy_with(path=case.path),
        headers=headers, params=getattr(case, "query", None), content=body,
        extensions={"timeout": httpx.Timeout(timeout).as_dict()},
    )
    status = origin = None
    try:
        deadline = time.monotonic() + timeout if contract or comparisons else None
        with auth.apply(request) if auth is not None else nullcontext():
            async with asyncio.timeout(timeout):
                response = await transport.handle_async_request(request)
                try:
                    status = response.status_code
                    origin = (response_origin(response.headers) or "unknown") if proxied else "direct"
                    if origin in ("direct", "api") and status == case.expected_status:
                        if any(name not in response.headers for name in getattr(case, "required_headers", ())):
                            raise ContractError("suite_header")
                        if contract or comparisons:
                            instance = await check_response(contract, response, deadline, read_json=bool(comparisons))
                            if comparisons:
                                from trialchimp.suite import verify_values

                                verify_values(instance, comparisons, deadline)
                finally:
                    await response.aclose()
    except ContractError as error:
        incomplete = {"contract_limit", "contract_encoding", "contract_media_parameter"}
        outcome = "inconclusive" if error.code in incomplete else "failed"
        return CaseResult(index, case.method, case.expected_status, outcome, status, origin,
                          error.code, error.rule, error.expected, error.observed)
    except (TimeoutError, httpx.TimeoutException):
        return CaseResult(index, case.method, case.expected_status, "communication_error", status, origin, "timeout")
    except httpx.RequestError:
        return CaseResult(index, case.method, case.expected_status, "communication_error", status, origin, "transport")
    except AuthError:
        raise
    except Exception:
        if auth is None:
            raise
        return CaseResult(index, case.method, case.expected_status, "communication_error", reason="transport")
    if origin in ("proxy", "unknown"):
        return CaseResult(index, case.method, case.expected_status, "communication_error", status, origin, origin)
    outcome = "passed" if status == case.expected_status else "failed"
    reason = "contract_status" if contract and outcome == "failed" else None
    if outcome == "failed" and not contract and hasattr(case, "case_id"):
        reason = "suite_status"
    return CaseResult(index, case.method, case.expected_status, outcome, status, origin, reason)

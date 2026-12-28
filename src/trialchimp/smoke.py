import asyncio
import re
import time
from dataclasses import dataclass
from typing import Literal

import httpx

from trialchimp.http_client import response_origin

MAX_CASES = 20
MAX_PATH_LENGTH = 1024
RUN_SECONDS = 30
Outcome = Literal["passed", "failed", "communication_error", "not_run"]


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

    def __post_init__(self) -> None:
        if type(self.timeout) is not int or not 1 <= self.timeout <= RUN_SECONDS:
            raise PlanError(f"Smoke timeout must be between 1 and {RUN_SECONDS} seconds.")
        if not isinstance(self.cases, tuple) or not 1 <= len(self.cases) <= MAX_CASES:
            raise PlanError(f"Specify between 1 and {MAX_CASES} smoke cases.")
        for index, case in enumerate(self.cases, 1):
            if (
                not isinstance(case, SmokeCase)
                or type(case.method) is not str
                or case.method not in ("GET", "HEAD")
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


@dataclass(frozen=True)
class CaseResult:
    index: int
    method: str
    expected_status: int
    outcome: Outcome
    observed_status: int | None = None
    origin: Literal["direct", "api", "proxy", "unknown"] | None = None
    reason: str | None = None


@dataclass(frozen=True)
class SmokeResult:
    target: Literal["url", "docker"]
    duration_seconds: float
    cases: tuple[CaseResult, ...]


def validate_origin(url: httpx.URL, *, proxied: bool = False) -> None:
    if (
        url.scheme not in ("http", "https") or not url.host or url.userinfo
        or url.raw_path != b"/" or url.fragment or url.port == 0
        or (proxied and (url.scheme != "http" or url.host != "127.0.0.1" or url.port is None))
    ):
        raise PlanError("Supply an HTTP or HTTPS origin without credentials, path, query or fragment.")


async def run_smoke(
    plan: SmokePlan, url: httpx.URL, *, proxied: bool = False,
    transport: httpx.AsyncBaseTransport | None = None,
) -> SmokeResult:
    validate_origin(url, proxied=proxied)
    started = time.monotonic()
    deadline = started + RUN_SECONDS
    results = []
    if transport is None:
        transport = httpx.AsyncHTTPTransport(verify=True, trust_env=False, retries=0, http2=False)
    async with transport:
        for index, case in enumerate(plan.cases, 1):
            timeout = min(plan.timeout, deadline - time.monotonic())
            if timeout <= 0:
                result = CaseResult(index, case.method, case.expected_status, "not_run", reason="run_deadline")
            else:
                result = await _run_case(transport, url, index, case, timeout, proxied=proxied)
            results.append(result)
    return SmokeResult("docker" if proxied else "url", time.monotonic() - started, tuple(results))


async def _run_case(transport, url, index, case, timeout, *, proxied):
    request = httpx.Request(
        case.method, url.copy_with(path=case.path),
        extensions={"timeout": httpx.Timeout(timeout).as_dict()},
    )
    try:
        async with asyncio.timeout(timeout):
            response = await transport.handle_async_request(request)
            try:
                status = response.status_code
                origin = (response_origin(response.headers) or "unknown") if proxied else "direct"
            finally:
                await response.aclose()
    except (TimeoutError, httpx.TimeoutException):
        return CaseResult(index, case.method, case.expected_status, "communication_error", reason="timeout")
    except httpx.RequestError:
        return CaseResult(index, case.method, case.expected_status, "communication_error", reason="transport")
    if origin in ("proxy", "unknown"):
        return CaseResult(index, case.method, case.expected_status, "communication_error", status, origin, origin)
    outcome = "passed" if status == case.expected_status else "failed"
    return CaseResult(index, case.method, case.expected_status, outcome, status, origin)

import json
import re
from collections import Counter
from http import HTTPStatus

from trialchimp.openapi import Operation
from trialchimp.smoke import CaseResult, SmokeResult


def http_status(status: int, *, compact: bool) -> str:
    label = f"HTTP {status}"
    if compact:
        return label
    try:
        return f"{label} {HTTPStatus(status).phrase}"
    except ValueError:
        return label


LABELS = {
    "passed": "Passed", "failed": "Failed", "communication_error": "Communication failure",
    "not_run": "Not run", "inconclusive": "Inconclusive", "interrupted": "Interrupted",
}
REASONS = {
    "timeout": "Request timed out.", "transport": "HTTP request failed.",
    "proxy": "Response came from the demo proxy.", "unknown": "Response origin is undetermined.",
    "run_deadline": "Execution time budget reached.", "fail_fast": "Stopped by fail-fast.",
    "user_stopped": "Stopped by the user.", "cancelled": "Execution interrupted.",
    "session_expired": "Docker session expired.", "investigation_deadline": "Investigation time budget reached.",
    "auth_transport_open": "Could not open the authenticated HTTP transport. No requests were sent.",
    "auth_transport_close": "Could not close the authenticated HTTP transport. Completed results were kept.",
}


def case_line(case: CaseResult, *, contract_mode=False):
    from trialchimp.contract import MESSAGES, describe

    label = case.case_id or case.index
    line = f"Case {label} {case.method}: {LABELS[case.outcome]}. Expected HTTP {case.expected_status}."
    if case.observed_status is not None:
        line += f" Observed {http_status(case.observed_status, compact=False)}."
    if case.reason is not None:
        message = describe(case.reason, case.rule) if case.reason in MESSAGES else REASONS[case.reason]
        line += f" {message}"
    if case.expected_kind is not None:
        line += f" Expected {case.expected_kind}. Observed {case.observed_kind}."
    if case.outcome == "interrupted":
        line += "Request outcome is unknown."
    if case.checked_contract or (contract_mode and case.case_id is None):
        if case.outcome == "passed":
            line += " Selected response contract matched."
        elif case.outcome == "communication_error":
            advice = "Check demo readiness and the response origin." if case.reason in ("proxy", "unknown") else (
                "Check connectivity and the time budget."
            )
            line += f" [{case.reason}] Contract unverified. {advice}"
    return line


def smoke_lines(result: SmokeResult):
    counts = Counter(case.outcome for case in result.cases)
    for case in result.cases:
        yield case_line(case, contract_mode=result.contract_mode)
    if result.stop_reason:
        yield f"Run ended: {REASONS[result.stop_reason]}"
    totals = (f"{counts[outcome]} {label.lower()}" for outcome, label in LABELS.items()
              if counts[outcome] or outcome not in ("inconclusive", "interrupted"))
    yield "Summary: " + ", ".join(totals) + "."


def _quoted(value: str) -> str:
    return json.dumps(value, ensure_ascii=True)


def _description(value: str) -> str:
    value = re.sub(r"(?i)https?://[^\s]+", "[URL omitted]", value)
    value = re.sub(
        r"""(?i)\b(?:token|password|secret|api[-_ ]?key|authorization)\b\s*[:=]\s*(?:bearer\s+)?(?:"[^"]*"|'[^']*'|[^\s,;]+)""",
        "[sensitive field omitted]", value,
    )
    if len(value) > 240:
        value = value[:240] + "..."
    return _quoted(value)


def discovery_lines(operations: list[Operation], *, compact: bool):
    if not compact:
        yield f"Discovered operations: {len(operations)}"
        yield "No endpoints were executed."
        if any(operation.parameters for operation in operations):
            yield "Path: in the route. Query: after ?. Header: request metadata. Cookie: sent in a cookie."
            yield "Required: must be supplied. Optional: may be omitted."
    if not operations:
        yield "No OpenAPI operations found."
    for operation in operations:
        yield f"{operation.method} {_quoted(operation.path)}"
        if not compact and operation.description:
            yield f"  Description: {_description(operation.description)}"
        for parameter in operation.parameters:
            required = "required" if parameter.required else "optional"
            location = parameter.location
            if not compact:
                location, required = location.capitalize(), required.capitalize()
            yield f"  {location} {_quoted(parameter.name)} ({required})"

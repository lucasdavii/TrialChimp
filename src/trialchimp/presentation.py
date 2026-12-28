import json
import re
from collections import Counter
from http import HTTPStatus

from trialchimp.openapi import Operation
from trialchimp.smoke import SmokeResult


def http_status(status: int, *, compact: bool) -> str:
    label = f"HTTP {status}"
    if compact:
        return label
    try:
        return f"{label} {HTTPStatus(status).phrase}"
    except ValueError:
        return label


def smoke_lines(result: SmokeResult):
    from trialchimp.contract import MESSAGES, describe

    labels = {
        "passed": "Passed", "failed": "Failed", "communication_error": "Communication failure",
        "not_run": "Not run",
    }
    reasons = {
        "timeout": "Request timed out.", "transport": "HTTP request failed.",
        "proxy": "Response came from the demo proxy.", "unknown": "Response origin is undetermined.",
        "run_deadline": "Execution time budget reached.",
    }
    counts = Counter(case.outcome for case in result.cases)
    if counts["inconclusive"]:
        labels["inconclusive"] = "Inconclusive"
    for case in result.cases:
        label = case.case_id or case.index
        line = f"Case {label} {case.method}: {labels[case.outcome]}. Expected HTTP {case.expected_status}."
        if case.observed_status is not None:
            line += f" Observed {http_status(case.observed_status, compact=False)}."
        if case.reason is not None:
            message = describe(case.reason, case.rule) if case.reason in MESSAGES else reasons[case.reason]
            line += f" {message}"
        if case.expected_kind is not None:
            line += f" Expected {case.expected_kind}. Observed {case.observed_kind}."
        if case.checked_contract or (result.contract_mode and case.case_id is None):
            if case.outcome == "passed":
                line += " Selected response contract matched."
            elif case.reason in reasons:
                advice = "Check connectivity and the time budget."
                if case.reason in ("proxy", "unknown"):
                    advice = "Check demo readiness and the response origin."
                line += f" [{case.reason}] Contract unverified. {advice}"
        yield line
    yield "Summary: " + ", ".join(f"{counts[outcome]} {label.lower()}" for outcome, label in labels.items()) + "."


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

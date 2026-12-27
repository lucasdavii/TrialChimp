import json
import re
from http import HTTPStatus

from trialchimp.openapi import Operation


def http_status(status: int, *, compact: bool) -> str:
    label = f"HTTP {status}"
    if compact:
        return label
    try:
        return f"{label} {HTTPStatus(status).phrase}"
    except ValueError:
        return label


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

import json
import re
from dataclasses import dataclass
from urllib.parse import unquote

MAX_DOCUMENT_BYTES = 2 * 1024 * 1024
MAX_DEPTH = 64
MAX_REFERENCES = 32
MAX_ENTRIES = 20_000
METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")
LOCATIONS = ("query", "header", "path", "cookie")


class OpenAPIError(ValueError):
    pass


@dataclass(frozen=True, order=True)
class Parameter:
    location: str
    name: str
    required: bool


@dataclass(frozen=True)
class Operation:
    path: str
    method: str
    parameters: tuple[Parameter, ...]
    description: str | None = None


def _unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise OpenAPIError("OpenAPI JSON contains duplicate keys.")
        result[key] = value
    return result


def _reject_constant(value):
    raise OpenAPIError("The OpenAPI response is not valid JSON.")


def _load_document(body: bytes, *, parse_float=float, parse_int=int, max_separators=None):
    if len(body) > MAX_DOCUMENT_BYTES:
        raise OpenAPIError("The OpenAPI document exceeds the size limit.")
    depth = 0
    separators = 0
    quoted = escaped = False
    for byte in body:
        if quoted:
            if escaped:
                escaped = False
            elif byte == 92:
                escaped = True
            elif byte == 34:
                quoted = False
        elif byte == 34:
            quoted = True
        elif byte in (91, 123):
            depth += 1
            if depth > MAX_DEPTH:
                raise OpenAPIError("OpenAPI JSON exceeds the nesting limit.")
        elif byte in (93, 125):
            depth -= 1
        elif byte == 44 and max_separators is not None:
            separators += 1
            if separators > max_separators:
                raise OpenAPIError("JSON exceeds the entry limit.")
    try:
        return json.loads(
            body.decode("utf-8-sig"), object_pairs_hook=_unique_keys,
            parse_constant=_reject_constant, parse_float=parse_float, parse_int=parse_int,
        )
    except OpenAPIError:
        raise
    except (ValueError, RecursionError):
        raise OpenAPIError("The OpenAPI response is not valid JSON.") from None


def _resolve_parameter(document, parameter, budget):
    seen = set()
    while isinstance(parameter, dict) and "$ref" in parameter:
        ref = parameter["$ref"]
        budget(1)
        if not isinstance(ref, str) or len(ref) > 4096 or not ref.startswith("#/"):
            raise OpenAPIError("Only local parameter references are supported.")
        try:
            pointer = unquote(ref[1:], errors="strict")
        except UnicodeError:
            raise OpenAPIError("Invalid OpenAPI parameter reference.") from None
        if pointer in seen or len(seen) >= MAX_REFERENCES:
            raise OpenAPIError("OpenAPI parameter reference cycle or limit exceeded.")
        seen.add(pointer)
        parameter = document
        for token in pointer[1:].split("/"):
            if re.search(r"~(?![01])", token):
                raise OpenAPIError("Invalid OpenAPI parameter reference.")
            key = token.replace("~1", "/").replace("~0", "~")
            if isinstance(parameter, dict) and key in parameter:
                parameter = parameter[key]
            elif (
                isinstance(parameter, list) and re.fullmatch(r"0|[1-9][0-9]{0,8}", key)
                and int(key) < len(parameter)
            ):
                parameter = parameter[int(key)]
            else:
                raise OpenAPIError("Unresolved OpenAPI parameter reference.")
    return parameter


def _parameters(document, values, budget):
    if not isinstance(values, list):
        raise OpenAPIError("Invalid OpenAPI parameters list.")
    result = {}
    for value in values:
        budget(1)
        parameter = _resolve_parameter(document, value, budget)
        if not isinstance(parameter, dict):
            raise OpenAPIError("Invalid OpenAPI parameter.")
        name = parameter.get("name")
        location = parameter.get("in")
        required = parameter.get("required", False)
        if (
            not isinstance(name, str) or not name or len(name) > 1024
            or location not in LOCATIONS or not isinstance(required, bool)
            or (location == "path" and not required)
        ):
            raise OpenAPIError("Invalid OpenAPI parameter metadata.")
        key = location, name.lower() if location == "header" else name
        if key in result:
            raise OpenAPIError("Duplicate parameters in an OpenAPI parameter list.")
        result[key] = Parameter(location, name, required)
    return result


def discover(body: bytes) -> list[Operation]:
    document = _load_document(body)
    version = document.get("openapi") if isinstance(document, dict) else None
    if not isinstance(version, str) or not re.fullmatch(r"3\.[01]\.\d+", version):
        raise OpenAPIError("Expected an OpenAPI 3.0 or 3.1 document.")
    paths = document.get("paths")
    if not isinstance(paths, dict):
        raise OpenAPIError("Expected an OpenAPI paths object.")
    remaining = MAX_ENTRIES

    def budget(count):
        nonlocal remaining
        remaining -= count
        if remaining < 0:
            raise OpenAPIError("OpenAPI discovery exceeds the entry limit.")

    operations = []
    for path, item in sorted(paths.items()):
        if path.startswith("x-"):
            continue
        budget(1)
        if not path.startswith("/") or len(path) > 4096 or not isinstance(item, dict):
            raise OpenAPIError("Invalid OpenAPI Path Item.")
        if "$ref" in item:
            raise OpenAPIError("OpenAPI Path Item references are not supported.")
        inherited = _parameters(document, item.get("parameters", []), budget)
        for method in sorted(METHODS):
            if method not in item:
                continue
            operation = item[method]
            if not isinstance(operation, dict):
                raise OpenAPIError("Invalid OpenAPI operation.")
            parameters = inherited | _parameters(document, operation.get("parameters", []), budget)
            budget(1 + len(parameters))
            description = operation.get("summary") or operation.get("description")
            operations.append(Operation(
                path, method.upper(), tuple(sorted(parameters.values())),
                description if isinstance(description, str) else None,
            ))
    return operations

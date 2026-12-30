"""Compile the selected response contracts before the smoke engine opens a connection."""

import re
import time
from contextvars import ContextVar
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from functools import cache

from trialchimp.openapi import MAX_DOCUMENT_BYTES, OpenAPIError, _load_document

PHASE_SECONDS = 2
_VALIDATION_DEADLINE = ContextVar("contract_deadline")
MAX_NODES = 20_000
TYPES = ("object", "array", "string", "integer", "number", "boolean", "null")
ANNOTATIONS = {"title", "description", "example", "examples", "default", "deprecated"}
RULES = {
    "type", "properties", "required", "additionalProperties", "items", "enum",
    "minLength", "maxLength", "minimum", "maximum", "minItems", "maxItems",
    "minProperties", "maxProperties", "exclusiveMinimum", "exclusiveMaximum",
}
KNOWN_UNSUPPORTED = {
    "oneOf", "anyOf", "allOf", "not", "format", "pattern", "discriminator",
    "security", "callbacks", "requestBody", "headers", "links", "$schema",
    "jsonSchemaDialect", "readOnly", "writeOnly", "patternProperties",
}

# Only constant codes and allowlisted rules reach the presentation layer.
MESSAGES = {
    "suite_document": "Expected unambiguous UTF-8 suite JSON. Check the file.",
    "suite_header": "An expected response header is absent. Check the authored expectation.",
    "suite_status": "The observed HTTP status differs from the authored expectation. Review the selected case.",
    "suite_value": "The selected JSON value is missing or differs in type or value. Check the authored expectation.",
    "contract_file": "Expected a readable local JSON file. Check the file type, location and permissions.",
    "contract_dependency": "Contract validation requires jsonschema. Install TrialChimp with the contract extra.",
    "contract_document": "Expected unambiguous OpenAPI 3.0 or 3.1 JSON. Check the document structure.",
    "contract_limit": "A safety or time limit was reached. Validation is incomplete. Reduce the selected input.",
    "contract_feature": "The selected contract uses an unsupported feature. Select a supported operation or schema.",
    "contract_reference": "Expected a bounded, acyclic local component reference. Check its target and type.",
    "contract_operation": "Expected one matching documented operation. Check the selected method and path.",
    "contract_parameter": "The selected request cannot satisfy the documented parameters. Check the input and serialization.",
    "contract_response": "Expected a documented response for the selected status. Check the case and response definitions.",
    "contract_status": "The observed HTTP status differs from the selected expectation. Compare the case with the contract.",
    "contract_content": "Expected a single application/json representation or the specified empty body. Check the response headers and body.",
    "contract_encoding": "Expected identity encoding. Validation is incomplete. Check content negotiation.",
    "contract_media_parameter": "Unsupported JSON media parameters. Validation is incomplete. Check the negotiated representation.",
    "contract_json": "Expected unambiguous UTF-8 JSON. Inspect the response serialization.",
    "contract_schema": "The JSON value violates the indicated schema rule. Compare the response with the selected schema.",
}


class ContractError(Exception):
    def __init__(self, code, rule=None, *, expected=None, observed=None):
        self.code = code
        self.rule = rule
        self.expected = expected
        self.observed = observed
        super().__init__(describe(code, rule))


def describe(code, rule=None):
    label = f" ({rule})" if rule else ""
    return f"[{code}]{label} {MESSAGES[code]}"


def only_keys(obj, allowed):
    if not isinstance(obj, dict):
        raise ContractError("contract_document")
    for key in obj:
        if key not in allowed:
            raise ContractError("contract_feature", key if key in KNOWN_UNSUPPORTED else None)


def check_time(deadline):
    if time.monotonic() >= deadline:
        raise ContractError("contract_limit")


@cache
def validator_class():
    try:
        from jsonschema import Draft202012Validator, validators
    except ImportError:
        raise ContractError("contract_dependency") from None

    def bounded(handler):
        def validate(validator, rule, instance, schema):
            check_time(_VALIDATION_DEADLINE.get())
            yield from handler(validator, rule, instance, schema)
        return validate

    return validators.extend(Draft202012Validator, {
        key: bounded(Draft202012Validator.VALIDATORS[key]) for key in RULES
    })


def number(text):
    if len(text) > 128:
        raise ContractError("contract_limit")
    value = Decimal(text)
    if abs(value.as_tuple().exponent) > 128:
        raise ContractError("contract_limit")
    return int(value) if value == value.to_integral_value() else value


def json_type(value):
    return {type(None): "null", bool: "boolean", str: "string", int: "integer",
            Decimal: "number", list: "array", dict: "object"}[type(value)]


def bounded_json(body, deadline, invalid, *, parse_number=number):
    if len(body) > MAX_DOCUMENT_BYTES:
        raise ContractError("contract_limit")
    try:
        value = _load_document(body, parse_float=parse_number, parse_int=parse_number, max_separators=MAX_NODES)
    except OpenAPIError as error:
        code = "contract_limit" if "limit" in str(error) else invalid
        raise ContractError(code) from None
    except InvalidOperation:
        raise ContractError("contract_limit") from None
    remaining = MAX_NODES

    def visit(node):
        nonlocal remaining
        remaining -= 1
        if remaining < 0:
            raise ContractError("contract_limit")
        check_time(deadline)
        if isinstance(node, (list, dict)):
            for child in node.values() if isinstance(node, dict) else node:
                visit(child)

    visit(value)
    return value


@dataclass(frozen=True)
class ResponseContract:
    validator: object | None


def could_match_segment(template, value):
    # Os literais só descartam candidatos. Um molde composto nunca fornece capturas.
    literals = re.split(r"\{[^{}]+\}", template)
    if any("{" in part or "}" in part for part in literals):
        return True
    first, last = literals[0], literals[-1]
    if not value.startswith(first) or not value.endswith(last):
        return False
    start, end = len(first), len(value) - len(last)
    for part in literals[1:-1]:
        position = value.find(part, start, end)
        if position < 0:
            return False
        start = position + len(part)
    return start <= end


class Compiler:
    def __init__(self, document, deadline, validator):
        self.document = document
        self.deadline = deadline
        self.validator = validator
        self.remaining = 4096
        version = document.get("openapi")
        if not isinstance(version, str) or not re.fullmatch(r"3\.[01]\.[0-9]+", version):
            raise ContractError("contract_document")
        self.legacy = version.startswith("3.0.")
        if "jsonSchemaDialect" in document:
            raise ContractError("contract_feature", "jsonSchemaDialect")

    def spend(self):
        check_time(self.deadline)
        self.remaining -= 1
        if self.remaining < 0:
            raise ContractError("contract_limit")

    def resolve(self, obj, section, seen=()):
        while isinstance(obj, dict) and "$ref" in obj:
            self.spend()
            ref = obj["$ref"]
            prefix = f"#/components/{section}/"
            if (len(obj) != 1 or not isinstance(ref, str) or not ref.startswith(prefix)
                    or not re.fullmatch(r"[A-Za-z0-9._-]{1,128}", ref[len(prefix):])
                    or ref in seen or len(seen) >= 24):
                raise ContractError("contract_reference")
            seen = (*seen, ref)
            try:
                obj = self.document["components"][section][ref[len(prefix):]]
            except (TypeError, KeyError):
                raise ContractError("contract_reference") from None
        if not isinstance(obj, dict):
            raise ContractError("contract_document")
        return obj, seen

    def schema(self, obj, seen=(), depth=0):
        self.spend()
        if depth > 24:
            raise ContractError("contract_limit")
        obj, seen = self.resolve(obj, "schemas", seen)
        only_keys(obj, RULES | ANNOTATIONS | ({"nullable"} if self.legacy else set()))
        result = {key: value for key, value in obj.items() if key in RULES}
        if self.legacy:
            for exclusive, bound in (("exclusiveMinimum", "minimum"), ("exclusiveMaximum", "maximum")):
                if exclusive in result:
                    enabled = result.pop(exclusive)
                    if type(enabled) is not bool or bound not in result:
                        raise ContractError("contract_document")
                    if enabled:
                        result[exclusive] = result.pop(bound)
        kind = result.get("type")
        if isinstance(kind, list):
            if (self.legacy or len(kind) != 2 or "null" not in kind or kind[0] == kind[1]
                    or any(t not in TYPES for t in kind)):
                raise ContractError("contract_feature", "type")
        elif kind not in TYPES or (self.legacy and kind == "null"):
            raise ContractError("contract_feature", "type")
        if "nullable" in obj:
            if type(obj["nullable"]) is not bool:
                raise ContractError("contract_document")
            if obj["nullable"]:
                result["type"] = [kind, "null"]
        if "enum" in result:
            values = result["enum"]
            if not isinstance(values, list) or not 1 <= len(values) <= 32:
                raise ContractError("contract_feature", "enum")
            if any(isinstance(v, (list, dict)) or isinstance(v, str) and len(v) > 256 for v in values):
                raise ContractError("contract_feature", "enum")
        if "properties" in result:
            if not isinstance(result["properties"], dict) or len(result["properties"]) > 128:
                raise ContractError("contract_limit")
            result["properties"] = {
                k: self.schema(v, seen, depth + 1) for k, v in result["properties"].items()
            }
        if "required" in result and (not isinstance(result["required"], list) or len(result["required"]) > 128):
            raise ContractError("contract_limit")
        if any(not isinstance(name, str) for name in result.get("required", [])):
            raise ContractError("contract_document")
        for key in ("items", "additionalProperties"):
            if key in result and not (key == "additionalProperties" and type(result[key]) is bool):
                result[key] = self.schema(result[key], seen, depth + 1)
        if (kind == "array" or isinstance(kind, list) and "array" in kind) and "items" not in result:
            raise ContractError("contract_feature", "items")
        return result

    def make_validator(self, schema):
        from jsonschema.exceptions import SchemaError

        compiled = self.schema(schema)
        try:
            self.validator.check_schema(compiled)
        except SchemaError:
            raise ContractError("contract_document") from None
        check_time(self.deadline)
        return self.validator(compiled)

    def locate(self, path):
        paths = self.document.get("paths")
        if not isinstance(paths, dict):
            raise ContractError("contract_document")
        template = path
        captures = {}
        if template not in paths:
            matches = []
            actual = path.split("/")
            for candidate in paths:
                self.spend()
                segments = candidate.split("/")
                if len(segments) != len(actual):
                    continue
                values = {}
                rejection = None
                for segment, value in zip(segments, actual):
                    if re.fullmatch(r"\{[A-Za-z_][A-Za-z0-9_-]*\}", segment) and value:
                        if segment[1:-1] in values:
                            rejection = ContractError("contract_parameter")
                        values[segment[1:-1]] = value
                    elif segment != value:
                        if ("{" in segment or "}" in segment) and could_match_segment(segment, value):
                            rejection = ContractError("contract_feature", "path template")
                            continue
                        break
                else:
                    if rejection is not None:
                        raise rejection
                    matches.append((candidate, values))
            if len(matches) != 1:
                raise ContractError("contract_operation")
            template, captures = matches[0]
        return template, captures

    def operation(self, template, method):
        item = self.document["paths"][template]
        if not isinstance(item, dict) or "$ref" in item:
            raise ContractError("contract_reference")
        op = item.get(method.lower())
        if not isinstance(op, dict):
            raise ContractError("contract_operation")
        allowed = {"summary", "description", "operationId", "tags", "deprecated", "servers",
                   "externalDocs", "parameters", "responses", "security"}
        only_keys(op, allowed | {"requestBody"} if method == "POST" else allowed)
        if op.get("security", self.document.get("security", [])) != []:
            raise ContractError("contract_feature", "security")
        return item, op

    def responses(self, op):
        responses = op.get("responses")
        if not isinstance(responses, dict):
            raise ContractError("contract_response")
        if any(key != "default" and not key.startswith("x-")
               and not re.fullmatch(r"[1-5](?:[0-9]{2}|XX)", key) for key in responses):
            raise ContractError("contract_response")
        return responses

    def select(self, case):
        template, captures = self.locate(case.path)
        item, op = self.operation(template, case.method)
        if case.method == "POST":
            body, _ = self.resolve(op.get("requestBody"), "requestBodies")
            only_keys(body, {"description", "required", "content"})
            content = body.get("content")
            if body.get("required") is not True or not isinstance(content, dict) or set(content) != {"application/json"}:
                raise ContractError("contract_feature", "requestBody")
            media = content["application/json"]
            only_keys(media, {"schema", "example", "examples"})
            # Valida o esquema, mas permite entradas negativas deliberadas.
            self.make_validator(media.get("schema"))
        self.parameters(item, op, captures, dict(getattr(case, "query", ())), dict(getattr(case, "headers", ())))
        responses = self.responses(op)
        status = str(case.expected_status)
        for key in (status, status[0] + "XX", "default"):
            if key in responses:
                break
        else:
            raise ContractError("contract_response")
        return self.response(responses[key], case.method, case.expected_status)

    def response(self, entry, method, status):
        response, _ = self.resolve(entry, "responses")
        only_keys(response, {"description", "content"})
        content = response.get("content", {})
        if not isinstance(content, dict):
            raise ContractError("contract_document")
        validator = None
        if content:
            if set(content) != {"application/json"}:
                raise ContractError("contract_feature", "content")
            media = content["application/json"]
            only_keys(media, {"schema", "example", "examples"})
            validator = self.make_validator(media.get("schema"))
        if method == "HEAD" or status in (204, 205, 304):
            validator = None
        return ResponseContract(validator)

    def parameters(self, item, op, captures, query, headers, *, inventory=False):
        effective = {}
        for source in (item, op):
            entries = source.get("parameters", [])
            if not isinstance(entries, list):
                raise ContractError("contract_parameter")
            layer = {}
            for entry in entries:
                self.spend()
                p, _ = self.resolve(entry, "parameters")
                name, location = p.get("name"), p.get("in")
                if not isinstance(name, str) or not name or location not in ("path", "query", "header"):
                    raise ContractError("contract_parameter")
                key = (location, name.lower() if location == "header" else name)
                if key in layer:
                    raise ContractError("contract_parameter")
                layer[key] = p
            effective.update(layer)
        if {name for loc, name in effective if loc == "path"} != set(captures):
            raise ContractError("contract_parameter")
        supplied = {"path": captures, "query": query, "header": headers}
        required_inputs = []
        if any((loc, name) not in effective for loc, values in supplied.items() for name in values):
            raise ContractError("contract_parameter")
        for (location, name), p in effective.items():
            only_keys(p, {"in", "name", "schema", "required", "description", "deprecated",
                          "style", "explode", "example", "examples"})
            style = "form" if location == "query" else "simple"
            required = p.get("required", False)
            if location == "header" and name in {
                "accept", "accept-encoding", "host", "connection", "content-length", "transfer-encoding",
                "authorization", "cookie", "proxy-authorization", "x-trialchimp-origin",
            }:
                raise ContractError("contract_parameter")
            if (p.get("style", style) != style or type(p.get("explode", False)) is not bool
                    or type(required) is not bool or (location == "path" and not required)
                    or (required and name not in supplied[location] and not inventory)):
                raise ContractError("contract_parameter")
            validator = self.make_validator(p.get("schema"))
            kind = validator.schema["type"]
            if kind not in ("string", "integer", "number", "boolean"):
                raise ContractError("contract_parameter")
            if required:
                required_inputs.append((location, name, kind))
            if name in supplied[location] and not inventory:
                value = supplied[location][name]
                if kind != "string":
                    value = bounded_json(value.encode(), self.deadline, "contract_parameter")
                if not validator.is_valid(value):
                    raise ContractError("contract_parameter")
        return tuple(sorted(required_inputs))


def validate_case_contract(compiler, case):
    token = _VALIDATION_DEADLINE.set(compiler.deadline)
    try:
        return compiler.select(case)
    finally:
        _VALIDATION_DEADLINE.reset(token)


def compile_contracts(body, cases):
    validator = validator_class()
    deadline = time.monotonic() + PHASE_SECONDS
    document = bounded_json(body, deadline, "contract_document")
    if not isinstance(document, dict):
        raise ContractError("contract_document")
    compiler = Compiler(document, deadline, validator)
    result = []
    token = _VALIDATION_DEADLINE.set(deadline)
    try:
        for index, case in enumerate(cases, 1):
            result.append(compiler.select(case) if getattr(case, "contract", True) else None)
            check_time(deadline)
    except ContractError as error:
        error.add_note(f"Case {index}")
        raise
    finally:
        _VALIDATION_DEADLINE.reset(token)
    return tuple(result)


async def check_response(contract, response, deadline, *, read_json=False):
    needs_json = read_json or (contract is not None and contract.validator is not None)
    if needs_json:
        if response.headers.get("content-encoding", "identity").lower() != "identity":
            raise ContractError("contract_encoding")
        media = response.headers.get_list("content-type")
        if (len(media) != 1 or "," in media[0]
                or media[0].partition(";")[0].strip().lower() != "application/json"):
            observed = "missing" if not media else "ambiguous or non-JSON"
            raise ContractError("contract_content", "Content-Type", expected="application/json", observed=observed)
        media_pattern = r'\s*application/json\s*(?:;\s*charset\s*=\s*(?:"utf-8"|utf-8)\s*)?'
        if not re.fullmatch(media_pattern, media[0], re.IGNORECASE):
            raise ContractError("contract_media_parameter", "Content-Type")
    body = bytearray()
    # O transporte real fornece bytes brutos. Um transporte de teste também pode entregar um corpo já lido.
    chunks = response.aiter_bytes() if response.is_stream_consumed else response.aiter_raw()
    async for chunk in chunks:
        check_time(deadline)
        if not needs_json and chunk:
            raise ContractError("contract_content", "body", expected="empty body", observed="response bytes")
        if len(body) + len(chunk) > MAX_DOCUMENT_BYTES:
            raise ContractError("contract_limit")
        body.extend(chunk)
    check_time(deadline)
    if needs_json:
        deadline = min(deadline, time.monotonic() + PHASE_SECONDS)
        instance = bounded_json(body, deadline, "contract_json")
        if contract is None:
            return instance
        token = _VALIDATION_DEADLINE.set(deadline)
        try:
            error = next(contract.validator.iter_errors(instance), None)
        finally:
            _VALIDATION_DEADLINE.reset(token)
        check_time(deadline)
        if error is not None:
            if error.validator == "type":
                types = error.validator_value
                expected = " or ".join(types) if isinstance(types, list) else types
                raise ContractError("contract_schema", "type", expected=expected, observed=json_type(error.instance))
            raise ContractError("contract_schema", error.validator)
        return instance

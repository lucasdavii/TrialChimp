"""Version 1 authored suites. Parsing and selection perform no HTTP requests."""

import json
import re
import time
from dataclasses import dataclass
from decimal import Decimal

from trialchimp.contract import MAX_NODES, ContractError, bounded_json, check_time
from trialchimp.smoke import MAX_CASES, PlanError, SmokeCase, SmokePlan

MAX_BYTES = 256 * 1024
ID = r"[a-z][a-z0-9-]{0,47}"
NAME = r"[A-Za-z_][A-Za-z0-9_-]{0,63}"
HEADERS = {"accept-language", "x-demo-header", "x-test-label"}
POST_PATH = "/registrations"
MAX_POST_BYTES = 16 * 1024


def require(condition, rule):
    if not condition:
        raise PlanError(f"[suite_invalid] Check {rule}. No cases were sent.")


def fields(obj, required, optional=()):
    require(isinstance(obj, dict) and set(required) <= obj.keys()
            and obj.keys() <= set(required) | set(optional), "required and allowed fields")


def identifier(value):
    require(isinstance(value, str) and re.fullmatch(ID, value), "identifier syntax")
    return value


def array(value, limit, minimum=0):
    require(isinstance(value, list) and minimum <= len(value) <= limit, "list size")
    return value


def pairs(mapping, *, headers=False):
    require(isinstance(mapping, dict) and len(mapping) <= 16, "parameter count")
    result = {}
    for name, value in mapping.items():
        require(re.fullmatch(NAME, name), "parameter name")
        if headers:
            name = name.lower()
            require(name in HEADERS and name not in result, "request header allowlist")
        require(isinstance(value, (str, int, Decimal)), "scalar input")
        value = str(value).lower() if type(value) is bool else str(value)
        require(len(value) <= 256 and all(32 <= ord(c) <= 126 for c in value), "printable input")
        if headers:
            require(value == value.strip(), "header whitespace")
        result[name] = value
    return tuple(result.items())


@dataclass(frozen=True)
class AuthoredCase(SmokeCase):
    case_id: str
    group: str
    contract: bool
    query: tuple
    headers: tuple
    required_headers: tuple
    comparisons: tuple
    route: str | None = None
    body: bytes | None = None

    def validate(self):
        identifier(self.case_id)
        identifier(self.group)
        require(type(self.contract) is bool, "contract flag")
        if self.method == "POST":
            require(self.path == POST_PATH, "POST demo registration route")
            require(type(self.body) is bytes and len(self.body) <= MAX_POST_BYTES, "POST JSON body (16 KiB)")
            try:
                value = bounded_json(self.body, time.monotonic() + 2, "suite_document")
            except ContractError:
                raise PlanError("[suite_invalid] Invalid or excessive POST JSON body. No cases were sent.") from None
            validate_json_value(value, nodes=1024, levels=16, size=MAX_POST_BYTES)
        else:
            require(self.body is None, "POST-only request body")
        if self.route is not None:
            validate_route(self.route)
            parts = self.route.split("/")
            actual = self.path.split("/")
            require(len(parts) == len(actual)
                    and all(part == value or (part.startswith("{") and value)
                            for part, value in zip(parts, actual)), "route template and request path")
        for entries, is_header in ((self.query, False), (self.headers, True)):
            require(isinstance(entries, tuple) and len(entries) <= 16, "request inputs")
            require(all(isinstance(entry, tuple) and len(entry) == 2
                        and all(isinstance(part, str) for part in entry) for entry in entries), "request inputs")
            require(pairs(dict(entries), headers=is_header) == entries, "canonical request inputs")
        require(type(self.required_headers) is tuple and type(self.comparisons) is tuple
                and len(self.required_headers) + len(self.comparisons) <= 16, "check count and structure")
        for name in self.required_headers:
            response_header(name)
        require(not self.comparisons or self.method != "HEAD" and self.expected_status not in (204, 205, 304),
                "body expectation")
        for item in self.comparisons:
            require(type(item) is tuple and len(item) == 2, "JSON comparison structure")
            tokens, value = item
            require(type(tokens) is tuple and len(tokens) <= 512
                    and all(type(t) is str and len(t) <= 512 for t in tokens)
                    and len(pointer_for(tokens)) <= 512, "JSON pointer")
            validate_json_value(value)


def response_header(name):
    require(type(name) is str and re.fullmatch(NAME, name)
            and name.lower() != "x-trialchimp-origin", "response header name")


def pointer_for(tokens):
    return "".join("/" + token.replace("~", "~0").replace("/", "~1") for token in tokens)


def validate_json_value(value, *, nodes=MAX_NODES, levels=64, size=MAX_BYTES):
    remaining = nodes

    def visit(node, depth):
        nonlocal remaining, size
        remaining -= 1
        require(remaining >= 0 and depth <= levels, "JSON value complexity")
        kind = type(node)
        if kind in (list, dict):
            if kind is dict:
                for key, child in node.items():
                    require(type(key) is str, "JSON object key")
                    visit(key, depth + 1)
                    visit(child, depth + 1)
            else:
                for child in node:
                    visit(child, depth + 1)
        elif kind is str:
            size -= len(node)
            require(size >= 0, "JSON value size")
        elif kind is Decimal:
            require(node.is_finite() and abs(node.adjusted()) <= 256
                    and len(node.as_tuple().digits) <= 256, "JSON number")
        else:
            require(node is None or kind is bool or (kind is int and node.bit_length() <= 856), "JSON value")

    visit(value, 0)


def encode_post_body(value):
    validate_json_value(value, nodes=1024, levels=16, size=MAX_POST_BYTES)

    def encode(node):
        if isinstance(node, dict):
            return "{" + ",".join(json.dumps(key) + ":" + encode(child) for key, child in node.items()) + "}"
        if isinstance(node, list):
            return "[" + ",".join(map(encode, node)) + "]"
        return str(node) if isinstance(node, Decimal) else json.dumps(node)

    body = encode(value).encode("ascii")
    require(len(body) <= MAX_POST_BYTES, "POST JSON body (16 KiB)")
    return body


def bind_path(path, bindings):
    validate_route(path)
    params = dict(pairs(bindings))
    segments = path.split("/")
    used = set()
    for index, segment in enumerate(segments):
        if match := re.fullmatch(r"\{(" + NAME + r")\}", segment):
            key = match[1]
            require(key in params and re.fullmatch(r"[A-Za-z0-9._~-]+", params[key]), "path parameter")
            segments[index] = params[key]
            used.add(key)
    require(used == params.keys(), "path parameter bindings")
    return "/".join(segments)


def validate_route(path):
    require(type(path) is str and len(path) <= 1024 and path.startswith("/") and "//" not in path
            and all(part not in (".", "..") and re.fullmatch(r"[A-Za-z0-9._~-]*|\{" + NAME + r"\}", part)
                    for part in path.split("/")), "absolute path or whole-segment placeholders")
    return path


def parse_checks(checks):
    headers, comparisons = [], []
    for check in array(checks, 16):
        require(isinstance(check, dict), "check object")
        if check.get("op") == "header_present":
            fields(check, ("op", "name"))
            name = check["name"]
            response_header(name)
            headers.append(name.lower())
        else:
            fields(check, ("op", "pointer", "value"))
            pointer = check["pointer"]
            require(check["op"] == "json_equals" and isinstance(pointer, str) and len(pointer) <= 512
                    and (not pointer or pointer.startswith("/")) and not re.search(r"~(?![01])", pointer),
                    "JSON comparison")
            tokens = tuple(s.replace("~1", "/").replace("~0", "~") for s in pointer.split("/")[1:])
            comparisons.append((tokens, check["value"]))
    return tuple(headers), tuple(comparisons)


def parse_case(raw, group):
    fields(raw, ("id", "request", "expect"))
    request, expect = raw["request"], raw["expect"]
    fields(request, ("method", "path"), ("path_params", "query", "headers", "body"))
    fields(expect, ("status",), ("contract", "checks"))
    path = bind_path(request["path"], request.get("path_params", {}))
    headers, comparisons = parse_checks(expect.get("checks", []))
    return AuthoredCase(request["method"], path, expect["status"], raw["id"], group, expect.get("contract", False),
                        pairs(request.get("query", {})), pairs(request.get("headers", {}), headers=True),
                        headers, comparisons, request["path"],
                        encode_post_body(request["body"]) if "body" in request else None)


def suite_plan(body, timeout, document, groups, ids):
    require(len(body) <= MAX_BYTES, "256 KiB file limit")
    obj = bounded_json(body, time.monotonic() + 2, "suite_document")
    fields(obj, ("schema_version", "suite_id", "groups"), ("_examples", "_instructions"))
    require(type(obj["schema_version"]) is int and obj["schema_version"] == 1, "schema version")
    identifier(obj["suite_id"])
    cases, seen_groups, seen_ids = [], set(), set()
    for group in array(obj["groups"], MAX_CASES, 1):
        fields(group, ("id", "cases"))
        name = identifier(group["id"])
        require(name not in seen_groups, "unique group IDs")
        seen_groups.add(name)
        for raw in array(group["cases"], MAX_CASES, 1):
            require(len(cases) < MAX_CASES, "total case count")
            case = parse_case(raw, name)
            identifier(case.case_id)
            require(case.case_id not in seen_ids, "suite-wide unique case IDs")
            seen_ids.add(case.case_id)
            cases.append(case)
    needs_contract = any(c.contract for c in cases)
    require(needs_contract == (document is not None), "contract flag and --openapi")
    plan = SmokePlan(tuple(cases), timeout, document)
    require((groups or ids) and set(groups) <= seen_groups and set(ids) <= seen_ids, "explicit group or case selection")
    selected = tuple(i for i, case in enumerate(cases) if case.group in groups or case.case_id in ids)
    return obj["suite_id"], plan, selected


def equal(left, right):
    if type(left) is not type(right):
        return False
    if isinstance(left, list):
        return len(left) == len(right) and all(equal(a, b) for a, b in zip(left, right))
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(equal(left[k], right[k]) for k in left)
    return left == right


def verify_values(instance, comparisons, deadline):
    for tokens, expected in comparisons:
        value = instance
        for key in tokens:
            if isinstance(value, dict) and key in value:
                value = value[key]
            elif isinstance(value, list) and re.fullmatch(r"0|[1-9][0-9]*", key) and int(key) < len(value):
                value = value[int(key)]
            else:
                raise ContractError("suite_value")
        matches = equal(value, expected)
        check_time(deadline)
        if not matches:
            raise ContractError("suite_value")

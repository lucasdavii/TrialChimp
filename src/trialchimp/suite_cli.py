import json
import re
import sys
import time
from decimal import Decimal, InvalidOperation
from pathlib import Path

from trialchimp.contract import ContractError, bounded_json, number
from trialchimp.openapi import OpenAPIError, _load_document
from trialchimp.smoke import MAX_CASES, PlanError, SmokePlan
from trialchimp.suite import (
    MAX_BYTES,
    NAME,
    bind_path,
    identifier,
    parse_case,
    pointer_for,
    require,
    suite_plan,
    validate_route,
)


def template():
    case = {"id": "health-is-ok", "request": {"method": "GET", "path": "/health"},
            "expect": {"status": 200, "checks": [{"op": "json_equals", "pointer": "/status", "value": "ok"}]}}
    return {"schema_version": 1, "suite_id": "demo-api",
            "_instructions": ["Use synthetic values. Select a group or case explicitly before running.",
                              "Edit request.path_params, query and headers to supply scalar inputs.",
                              "Set expect.contract to true and supply --openapi for response contract checks."],
            "_examples": [{"request": {"method": "GET", "path": "/items/{id}", "path_params": {"id": 1},
                                       "query": {"include_details": True}, "headers": {"x-test-label": "demo"}},
                           "expect": {"status": 200, "checks": [{"op": "header_present", "name": "content-type"}]}}],
            "groups": [{"id": "smoke", "cases": [case]}]}


def editable_number(text):
    exact = number(text)
    value = float(text)
    require(Decimal(str(value)) == exact, "exact numeric input; edit the JSON file for higher precision")
    return value


def prompt(label, validate):
    while True:
        text = input(label)
        try:
            return validate(text)
        except (OpenAPIError, UnicodeError, InvalidOperation):
            print("[suite_invalid] Enter valid JSON or leave the field blank.", file=sys.stderr)
        except (PlanError, ContractError) as error:
            print(str(error).replace(" No cases were sent.", ""), file=sys.stderr)


def chosen(text, choices, fallback, rule):
    value = text.lower() or fallback
    require(value in choices, rule)
    return value


def http_status(text):
    require(re.fullmatch(r"[2-5][0-9]{2}", text), "HTTP status 200–599")
    return int(text)


def guided_case(data, group, used):
    def unique(text):
        key = identifier(text)
        require(key not in used, "suite-wide unique case ID")
        return key

    case_id = prompt("Case ID (unique in the suite; e.g. item-details): ", unique)
    method = prompt("Method (GET or HEAD; e.g. GET) [GET]: ",
                    lambda text: chosen(text, ("get", "head"), "get", "GET or HEAD").upper())
    path = prompt("Endpoint path (e.g. /health or /items/{id}; braces mark a parameter): ", validate_route)
    status = prompt("Expected HTTP status (200–599; e.g. 200): ", http_status)
    request = {"method": method, "path": path}
    expect = {"status": status}
    case = {"id": case_id, "request": request, "expect": expect}

    def field(text, name, target, empty):
        require(len(text) <= MAX_BYTES, "field size")
        value = _load_document(text.encode(), parse_float=editable_number) if text else empty
        target[name] = value
        if name == "path_params":
            validate_route(bind_path(path, value))
        normalized = bounded_json(json.dumps(case).encode(), time.monotonic() + 2, "suite_document")
        SmokePlan((parse_case(normalized, group),), 30)
        require(len(json.dumps(data, indent=2)) + len(json.dumps(case, indent=12)) + 256 <= MAX_BYTES, "suite file size")
        return value

    if "{" in path:
        example = json.dumps(dict.fromkeys(re.findall(r"\{(" + NAME + r")\}", path), 7))
        prompt(f'Path parameters (values replace placeholders; e.g. {example}): ',
               lambda text: field(text, "path_params", request, {}))
    if prompt("Customize query, headers or checks? (e.g. y) [y/N]: ",
              lambda text: chosen(text, ("y", "n"), "n", "y or n")) == "y":
        prompt('Query parameters (added after ?; e.g. {"include_details":true}; Enter to omit): ',
               lambda text: field(text, "query", request, {}))
        prompt('Request headers (allowed names only; e.g. {"X-Test-Label":"demo"}; Enter to omit): ',
               lambda text: field(text, "headers", request, {}))
        prompt('Checks (JSON Pointer selects a value; e.g. [{"op":"json_equals","pointer":"/status","value":"ok"}]; '
               'or [{"op":"header_present","name":"Content-Type"}]; Enter to omit): ',
               lambda text: field(text, "checks", expect, []))
    return case


def create_suite(args):
    data = template()
    try:
        if args.guided:
            data["suite_id"] = prompt("Suite ID (lowercase letters, digits or hyphens; e.g. demo-api): ", identifier)
            groups = {}
            used = set()
            while len(used) < MAX_CASES:
                group = prompt("Group ID (reuse an ID to add to that group; e.g. smoke): ", identifier)
                case = guided_case(data, group, used)
                groups.setdefault(group, []).append(case)
                used.add(case["id"])
                data["groups"] = [{"id": key, "cases": cases} for key, cases in groups.items()]
                if len(used) == MAX_CASES:
                    print("Suite limit reached (20 cases).")
                    break
                if prompt("Add another case? (e.g. y) [y/N]: ",
                          lambda text: chosen(text, ("y", "n"), "n", "y or n")) == "n":
                    break
        payload = json.dumps(data, indent=2) + "\n"
        suite_plan(payload.encode(), 30, None, [data["groups"][0]["id"]], [])
        require(not str(args.output).startswith(("//", "\\\\")), "local output path")
        with args.output.open("x", encoding="utf-8") as file:
            file.write(payload)
    except (EOFError, KeyboardInterrupt):
        print("Suite creation cancelled.", file=sys.stderr)
        return 130
    except (OpenAPIError, UnicodeError, InvalidOperation):
        print("[suite_invalid] Expected unambiguous JSON input.", file=sys.stderr)
        return 2
    except (PlanError, ContractError) as error:
        print(error, file=sys.stderr)
        return 2
    except OSError:
        print("Cannot create suite. Choose a new writable local file.", file=sys.stderr)
        return 2
    print("Suite created. Review the JSON before execution.")
    return 0


def add_authoring(subparsers):
    from trialchimp.suggestions import add_suggest

    suite = subparsers.add_parser("suite", help="Create editable test suites")
    commands = suite.add_subparsers(dest="suite_command", required=True)
    init = commands.add_parser("init")
    init.add_argument("--output", required=True, type=Path)
    init.add_argument("--guided", action="store_true", help="Create cases through terminal prompts")
    init.set_defaults(func=create_suite)
    add_suggest(commands)


def preview_key(key):
    if (not re.fullmatch(r"[A-Za-z0-9._~-]{0,64}", key)
            or re.search(r"(?i)token|secret|password|api[-_]?key|authorization|cookie", key)):
        return "[redacted]"
    return key


def preview_route(route):
    visible = []
    hide_next = False
    for part in route.split("/"):
        key = part if part.startswith("{") else preview_key(part)
        visible.append("[redacted]" if hide_next and not part.startswith("{") else key)
        hide_next = key == "[redacted]"
    return "/".join(visible)


def prepare_suite(args, document):
    require(not str(args.suite).startswith(("//", "\\\\")) and args.suite.is_file(), "local suite file")
    try:
        with args.suite.open("rb") as stream:
            body = stream.read(MAX_BYTES + 1)
    except OSError:
        raise PlanError("Cannot read the local suite file.") from None
    name, args.plan, args.selected = suite_plan(body, args.timeout, document, args.group, args.case_id)
    writes = any(args.plan.cases[i].method == "POST" for i in args.selected)
    require(not writes or args.project is not None, "POST requires the trusted Docker demo via --project")
    require(not writes or args.on_failure == "interactive", "POST requires the interactive failure policy and RUN")
    if args.on_failure != "interactive":
        return True
    if not sys.stdin.isatty():
        raise PlanError("[suite_confirmation] An interactive terminal is required. No cases were sent.")
    print(f"Suite {name}. Target: {'trusted Docker demo' if args.project else 'origin supplied via --url'}.")
    for i in args.selected:
        case = args.plan.cases[i]
        route = preview_route(case.route)
        print(f"  {case.group}/{case.case_id}  {case.method} {route}  expected HTTP {case.expected_status}.")
        if case.method == "POST":
            print("    May modify demo data. JSON request body hidden.")
        for label, items in (("Query inputs", case.query), ("Request headers", case.headers)):
            if items:
                print(f"    {label}: {', '.join(preview_key(key) for key, _ in items)} (values hidden)")
        for header in case.required_headers:
            print(f"    Check header present: {preview_key(header)}")
        for tokens, _ in case.comparisons:
            pointer = pointer_for(tuple(preview_key(token) for token in tokens)) or "(entire document)"
            print(f"    Check JSON equals at {pointer} (expected value hidden)")
        if case.contract:
            print("    Check OpenAPI response contract.")
    try:
        confirmed = input("Run these cases? Type RUN to confirm: ") == "RUN"
    except (EOFError, KeyboardInterrupt):
        confirmed = False
    if not confirmed:
        print("[suite_cancelled] Execution cancelled. No cases were sent.", file=sys.stderr)
    else:
        args.confirmation = "RUN"
    return confirmed

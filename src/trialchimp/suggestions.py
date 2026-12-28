"""Offline, deterministic candidate generation for GET and HEAD."""

import json
import re
import time
from dataclasses import dataclass, replace
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

from trialchimp.contract import (
    PHASE_SECONDS,
    Compiler,
    ContractError,
    bounded_json,
    number,
    validate_case_contract,
    validator_class,
)
from trialchimp.openapi import MAX_DOCUMENT_BYTES, METHODS
from trialchimp.smoke import MAX_CASES, PlanError, SmokePlan
from trialchimp.suite import (
    HEADERS,
    MAX_BYTES,
    NAME,
    fields,
    pairs,
    parse_case,
    require,
    suite_plan,
    validate_route,
)


@dataclass(frozen=True)
class Suggestion:
    id: str
    method: str
    path: str
    state: str
    status: int | None = None
    required: tuple = ()
    reason: str | None = None
    document_sha256: str = ""


def open_compiler(body):
    validator = validator_class()
    deadline = time.monotonic() + PHASE_SECONDS
    doc = bounded_json(body, deadline, "contract_document")
    if not isinstance(doc, dict) or not isinstance(doc.get("paths"), dict):
        raise ContractError("contract_document")
    return Compiler(doc, deadline, validator)


def generate(body):
    compiler = open_compiler(body)
    result = []
    for path, item in sorted(compiler.document["paths"].items()):
        compiler.spend()
        if path.startswith("x-"):
            continue
        if not isinstance(item, dict) or "$ref" in item:
            result.append(Suggestion(f"case-{len(result) + 1}", "-", path, "incompatible",
                                     reason="Path Item cannot be inspected without a supported local definition."))
            continue
        for method in sorted(item.keys() & set(METHODS)):
            compiler.spend()
            key = f"case-{len(result) + 1}"
            result.append(classify(compiler, key, method.upper(), path))
    fingerprint = sha256(body).hexdigest()
    return tuple(replace(item, document_sha256=fingerprint) for item in result)


def classify(compiler, key, method, path):
    if method not in ("GET", "HEAD"):
        return Suggestion(key, method, path, "incompatible", reason="Only GET and HEAD are eligible.")
    try:
        validate_route(path)
        names = re.findall(r"\{(" + NAME + r")\}", path)
        require(len(set(names)) == len(names), "unique path placeholders")
        item, op = compiler.operation(path, method)
        required = compiler.parameters(item, op, dict.fromkeys(names), {}, {}, inventory=True)
        require(all(re.fullmatch(NAME, name) and (loc != "header" or name in HEADERS)
                    for loc, name, _ in required), "supported required parameter names and headers")
        responses = compiler.responses(op)
        successes = [int(code) for code in responses if re.fullmatch(r"2[0-9]{2}", code)]
        if len(successes) != 1 or "2XX" in responses:
            return Suggestion(key, method, path, "needs-input", required=required,
                              reason="The contract has no single exact success status. Author a case with a documented expectation.")
        status = successes[0]
        compiler.response(responses[str(status)], method, status)
        return Suggestion(key, method, path, "needs-input" if required else "ready", status, required,
                          "Supply the required parameters before export." if required else None)
    except ContractError as error:
        if error.code == "contract_limit":
            raise
        reason = str(error)
    except PlanError as error:
        reason = str(error).replace(" No cases were sent.", "")
    return Suggestion(key, method, path, "incompatible", reason=reason)


def read_local(path, limit):
    require(not str(path).startswith(("//", "\\\\")) and path.is_file(), "readable local JSON file")
    with path.open("rb") as stream:
        return stream.read(limit + 1)


def input_number(text):
    number(text)
    return Decimal(text)


def export_suite(body, suggestions, ids, inputs, *, contract):
    require(0 < len(ids) <= MAX_CASES and len(set(ids)) == len(ids), "unique explicit case selections")
    available = {item.id: item for item in suggestions}
    require(len(available) == len(suggestions) and set(ids) <= available.keys()
            and isinstance(inputs, dict) and inputs.keys() <= set(ids), "known selected case IDs")
    current = generate(body)
    canonical = {item.id: item for item in current}
    require(all(canonical.get(key) == available[key] for key in ids), "suggestions matching the current OpenAPI document")
    compiler = open_compiler(body)
    selected = set(ids)
    cases, provenance = [], []
    for item in current:
        if item.id not in selected:
            continue
        require(item.status is not None and item.state != "incompatible", "exportable suggestions with a documented status")
        params = inputs.get(item.id, {})
        fields(params, (), ("path_params", "query", "headers"))
        request = {"method": item.method, "path": item.path}
        for section, mapping in params.items():
            require(isinstance(mapping, dict), "parameter mappings")
            for value in mapping.values():
                if type(value) is int:
                    require(value.bit_length() <= 856, "numeric input bounds")
                if isinstance(value, Decimal):
                    require(value.is_finite() and len(value.as_tuple().digits) <= 128, "finite numeric input bounds")
                if isinstance(value, Decimal) or type(value) is int:
                    number(str(value))
            # Os parâmetros do subconjunto são escalares de texto no transporte HTTP.
            request[section] = dict(pairs(mapping, headers=section == "headers"))
        raw = {"id": item.id, "request": request, "expect": {"status": item.status}}
        case = parse_case(raw, "suggested")
        SmokePlan((case,), 30)
        actual, _ = compiler.locate(case.path)
        require(actual == item.path, "path bindings that select the suggested operation")
        validate_case_contract(compiler, case)
        raw["expect"]["contract"] = contract
        cases.append(raw)
        provenance.append({"id": item.id, "rule": "exact OpenAPI success response", "status": item.status,
                           "method": item.method, "path": item.path, "openapi_sha256": item.document_sha256})
    suite = {"schema_version": 1, "suite_id": "openapi-suggestions",
            "_instructions": ["Review these selected cases and use test --suite with a group or case ID.",
                              "Confirm the execution preview with RUN. Examples from OpenAPI were not used as inputs."],
            "_examples": provenance, "groups": [{"id": "suggested", "cases": cases}]}
    suite_plan(serialize(suite), 30, body if contract else None, ["suggested"], [])
    return suite


def serialize(suite):
    return (json.dumps(suite, indent=2, allow_nan=False) + "\n").encode("utf-8")


def suggestion_lines(items):
    from trialchimp.suite_cli import preview_key, preview_route

    yield "OpenAPI suggestions (offline). No requests were sent."
    if not items:
        yield "No operations found in the paths object."
    for item in items:
        path = preview_route(item.path) if re.fullmatch(r"[A-Za-z0-9._~/{}-]{1,1024}", item.path) else "[route omitted]"
        yield f"{item.id} {item.method} {path} [{item.state}]"
        if item.status is not None:
            yield f"  Expected HTTP {item.status} from the exact OpenAPI response entry. Check status and optionally the response contract."
        for location, name, kind in item.required:
            yield f"  Required {location} parameter {preview_key(name)} ({kind})."
        if item.reason:
            yield f"  {item.reason}"


def suggest_command(args):
    import sys

    try:
        require(bool(args.output) == bool(args.case_id) and (not args.inputs or args.output),
                "--output with explicit --case-id selections")
        body = read_local(args.openapi, MAX_DOCUMENT_BYTES)
        suggestions = generate(body)
        for line in suggestion_lines(suggestions):
            print(line)
        if args.output:
            supplied = read_local(args.inputs, MAX_BYTES) if args.inputs else b"{}"
            require(len(supplied) <= MAX_BYTES, "input file size")
            inputs = bounded_json(supplied, time.monotonic() + PHASE_SECONDS, "suite_document",
                                  parse_number=input_number)
            require(isinstance(inputs, dict), "input mappings by case ID")
            suite = export_suite(body, suggestions, args.case_id, inputs, contract=not args.smoke)
            require(not str(args.output).startswith(("//", "\\\\")), "local output path")
            with args.output.open("xb") as stream:
                stream.write(serialize(suite))
            print("Suite exported. Review it before running test --suite.")
    except (ContractError, PlanError) as error:
        print(error, file=sys.stderr)
        return 2
    except (OSError, ValueError):
        print("[suggest_file] Check the local JSON inputs and choose a new writable output file.", file=sys.stderr)
        return 2
    return 0


def add_suggest(commands):
    parser = commands.add_parser("suggest", help="List or export offline OpenAPI suggestions")
    parser.add_argument("--openapi", type=Path, required=True)
    parser.add_argument("--case-id", action="append", default=[])
    parser.add_argument("--output", type=Path)
    parser.add_argument("--inputs", type=Path, help="Local JSON mappings of parameters by case ID")
    parser.add_argument("--smoke", action="store_true", help="Export status-only checks")
    parser.set_defaults(func=suggest_command)

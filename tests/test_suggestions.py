import json
import sys
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from trialchimp import cli, suggestions
from trialchimp.contract import ContractError
from trialchimp.smoke import PlanError
from trialchimp.suggestions import export_suite, generate, suggestion_lines
from trialchimp.suite import suite_plan


def encode(paths):
    return json.dumps({"openapi": "3.1.0", "paths": paths}).encode()


def operation(*parameters, responses=None):
    return {"parameters": list(parameters), "responses": responses or {"200": {"description": "OK"}}}


def parameter(name, location, required=True):
    return {"name": name, "in": location, "required": required,
            "schema": {"type": "integer", "default": 77}, "example": 88}


def test_deterministic_states_and_expectations():
    paths = {
        "/contacts": {"post": operation(), "get": operation(parameter("limit", "query"))},
        "/api": {"head": operation(responses={"204": {"description": "No content"}})},
        "/ambiguous": {"get": operation(responses={"200": {}, "201": {}})},
        "/default": {"get": operation(responses={"default": {"description": "Fallback"}})},
        "/range": {"get": operation(responses={"2XX": {}, "200": {}})},
        "/incompatible": {"get": operation(responses={"200": {"$ref": "https://private.example/response"}})},
    }
    candidates = generate(encode(paths))
    reordered = generate(encode(dict(reversed(tuple(paths.items())))))
    assert candidates == generate(encode(paths))
    assert [replace(item, document_sha256="") for item in candidates] == [
        replace(item, document_sha256="") for item in reordered
    ]
    assert candidates[0].document_sha256 != reordered[0].document_sha256
    assert [(c.path, c.method, c.state, c.status) for c in candidates] == [
        ("/ambiguous", "GET", "needs-input", None), ("/api", "HEAD", "ready", 204),
        ("/contacts", "GET", "needs-input", 200), ("/contacts", "POST", "incompatible", None),
        ("/default", "GET", "needs-input", None), ("/incompatible", "GET", "incompatible", None),
        ("/range", "GET", "needs-input", None),
    ]
    assert candidates[2].required == (("query", "limit", "integer"),)
    assert "private.example" not in "\n".join(suggestion_lines(candidates))


@pytest.mark.parametrize("entry", [
    {"$ref": "file:///private-marker"},
    {"content": {"text/plain": {"schema": {"type": "string"}}}},
    {"content": {"application/json": {"schema": {"anyOf": []}}}},
])
def test_invalid_response_contract_never_ready(entry):
    candidate, = generate(encode({"/health": {"get": operation(responses={"200": entry})}}))
    assert candidate.state == "incompatible" and candidate.status is None


@pytest.mark.parametrize("contract", [False, True])
def test_required_bindings_export_and_reuse(contract):
    path = "/items/{id}"
    body = encode({path: {
        "parameters": [parameter("id", "path"), parameter("page", "query")],
        "get": operation(parameter("page", "query", required=False)),
    }})
    candidate, = generate(body)
    assert candidate.state == "needs-input" and candidate.required == (("path", "id", "integer"),)
    with pytest.raises(PlanError):
        export_suite(body, [candidate], [candidate.id], {}, contract=contract)
    with pytest.raises(ContractError):
        export_suite(body, [candidate], [candidate.id], {candidate.id: {"path_params": {"id": "no"}}},
                     contract=contract)
    data = export_suite(body, [candidate], [candidate.id], {candidate.id: {"path_params": {"id": 7}}},
                        contract=contract)
    _, plan, selected = suite_plan(json.dumps(data).encode(), 3, body if contract else None, ["suggested"], [])
    assert selected == (0,) and plan.cases[0].path == "/items/7"
    assert plan.cases[0].contract == contract
    assert plan.cases[0].query == ()
    assert data["_examples"][0]["status"] == 200


def test_bindings_cannot_export_a_shadowed_route():
    body = encode({"/items/{id}": {"get": operation(parameter("id", "path"))}, "/items/7": {"get": operation()}})
    candidates = generate(body)
    candidate = next(c for c in candidates if c.state == "needs-input")
    with pytest.raises(PlanError, match="suggested operation"):
        export_suite(body, candidates, [candidate.id], {candidate.id: {"path_params": {"id": 7}}}, contract=False)


def test_cli_offline_and_export_exclusive(tmp_path, monkeypatch, capsys):
    spec = Path("examples/contracts/health.json")
    file = tmp_path / "suite.json"
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda *_: pytest.fail("Network used"))
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", lambda *_: pytest.fail("Network used"))
    monkeypatch.setattr(sys, "argv", ["trialchimp", "suite", "suggest", "--openapi", str(spec)])
    assert cli.main() == 0
    assert "case-1 GET /health [ready]" in capsys.readouterr().out
    monkeypatch.setattr(sys, "argv", [*sys.argv, "--case-id", "case-1", "--output", str(file)])
    assert cli.main() == 0
    original = file.read_bytes()
    assert cli.main() == 2 and file.read_bytes() == original


@pytest.mark.parametrize("smoke", [False, True])
def test_decimal_inputs_export_and_reload_without_rounding(tmp_path, monkeypatch, smoke):
    value = "0.123456789012345678901234567890123456789"
    spec = tmp_path / "contract.json"
    inputs = tmp_path / "inputs.json"
    output = tmp_path / "suite.json"
    op = operation({"name": "amount", "in": "query", "required": True, "schema": {"type": "number"}})
    body = encode({"/items": {"get": op}}).replace(
        b'"type": "number"', b'"type": "number", "enum": [' + value.encode() + b']',
    )
    spec.write_bytes(body)
    inputs.write_text('{"case-1":{"query":{"amount":' + value + '}}}')
    argv = ["trialchimp", "suite", "suggest", "--openapi", str(spec), "--inputs", str(inputs),
            "--case-id", "case-1", "--output", str(output)]
    monkeypatch.setattr(sys, "argv", [*argv, "--smoke"] if smoke else argv)
    assert cli.main() == 0
    _, plan, _ = suite_plan(output.read_bytes(), 30, None if smoke else body, ["suggested"], [])
    wire_value = dict(plan.cases[0].query)["amount"]
    assert Decimal(wire_value) == Decimal(value)
    inputs.write_text('{"case-1":{"query":{"amount":1e129}}}')
    invalid_output = tmp_path / "invalid.json"
    argv[-1] = str(invalid_output)
    monkeypatch.setattr(sys, "argv", argv)
    assert cli.main() == 2
    assert not invalid_output.exists()


def test_serialized_suite_is_validated_before_file_creation(tmp_path, monkeypatch):
    original = suggestions.serialize
    output = tmp_path / "suite.json"
    monkeypatch.setattr(suggestions, "serialize", lambda value: original({**value, "unexpected": True}))
    monkeypatch.setattr(sys, "argv", ["trialchimp", "suite", "suggest", "--openapi",
                                      "examples/contracts/health.json", "--case-id", "case-1", "--output", str(output)])
    assert cli.main() == 2
    assert not output.exists()


@pytest.mark.parametrize("responses", [
    {"2XX": {"description": "Range"}},
    {"default": {"description": "Default"}},
    {"201": {"description": "Different status"}},
    {"200": {"description": "Changed document"}},
])
def test_direct_export_rejects_stale_suggestions(responses):
    first = encode({"/items": {"get": operation()}})
    changed = encode({"/items": {"get": operation(responses=responses)}})
    stale, = generate(first)
    with pytest.raises(PlanError, match="current OpenAPI"):
        export_suite(changed, [stale], [stale.id], {}, contract=True)


@pytest.mark.parametrize("response_key", ["2XX", "default"])
def test_direct_export_cannot_relabel_range_or_default_as_exact(response_key):
    body = encode({"/items": {"get": operation(responses={response_key: {"description": "Fallback"}})}})
    candidate, = generate(body)
    forged = replace(candidate, state="ready", status=200)
    with pytest.raises(PlanError, match="current OpenAPI"):
        export_suite(body, [forged], [forged.id], {}, contract=False)

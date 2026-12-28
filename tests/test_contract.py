import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest

from trialchimp import contract
from trialchimp.presentation import smoke_lines
from trialchimp.smoke import SmokeCase, SmokePlan, run_smoke

CASE = SmokeCase("GET", "/health", 200)


def document(schema, version="3.1.0"):
    response = {"description": "ok", "content": {"application/json": {"schema": schema}}}
    return {"openapi": version, "paths": {"/health": {"get": {"responses": {"200": response}}}}}


def plan(doc, *cases):
    return SmokePlan(cases or (CASE,), 5, json.dumps(doc).encode())


def execute(prepared, response, *, proxied=False):
    def serve(request):
        assert request.headers["accept-encoding"] == "identity"
        return response

    return asyncio.run(run_smoke(prepared, httpx.URL("http://127.0.0.1:8000"), proxied=proxied,
                                 transport=httpx.MockTransport(serve)))


@pytest.mark.parametrize(("version", "schema"), [
    ("3.0.3", {"type": "string", "nullable": True, "enum": [None, "ok"]}),
    ("3.1.0", {"type": ["string", "null"], "enum": [None, "ok"]}),
])
def test_local_ref_and_nullable_rules(version, schema):
    doc = document({"$ref": "#/components/schemas/Value"}, version)
    doc["components"] = {"schemas": {"Value": schema}}
    prepared = plan(doc)
    for value, outcome in [(b"null", "passed"), (b'"ok"', "passed"), (b'"other"', "failed")]:
        result = execute(prepared, httpx.Response(200, content=value, headers={"Content-Type": "application/json"}))
        assert result.cases[0].outcome == outcome


@pytest.mark.parametrize(("status", "media", "body", "reason", "rule"), [
    (201, "text/plain", b"x", "contract_status", None),
    (200, "text/plain", b"x", "contract_content", "Content-Type"),
    (200, "application/json; charset=utf-8, text/html", b'{"x":2}', "contract_content", "Content-Type"),
    (200, "application/json", b"private-invalid", "contract_json", None),
    (200, "application/json", b'{"x":1,"x":2}', "contract_json", None),
    (200, "application/json", b'{"private-marker":1}', "contract_schema", "required"),
    (200, "application/json", b'{"x":"private-marker"}', "contract_schema", "type"),
    (200, "application/json", b'{"x":2}', None, None),
    (200, 'application/json; charset="UTF-8"', b'{"x":2}', None, None),
])
def test_response_classification_and_safe_output(status, media, body, reason, rule):
    prepared = plan(document({"type": "object", "required": ["x"], "properties": {"x": {"type": "integer"}}}))
    result = execute(prepared, httpx.Response(status, content=body, headers={"content-type": media}))
    case = result.cases[0]
    assert (case.outcome, case.reason, case.rule) == ("failed" if reason else "passed", reason, rule)
    assert "private" not in " ".join(smoke_lines(result))


@pytest.mark.parametrize(("schema", "code"), [
    ({"anyOf": []}, "contract_feature"),
    ({"type": "string", "pattern": "private-marker"}, "contract_feature"),
    ({"$ref": "https://private-marker"}, "contract_reference"),
    ({"$ref": "file:///private-marker"}, "contract_reference"),
    ({"$ref": "#/components/schemas/Cycle"}, "contract_reference"),
    ({"type": "object", "required": [42]}, "contract_document"),
])
def test_preflight_rejects_whole_plan(schema, code):
    doc = document({"type": "integer"})
    doc["paths"]["/other"] = document(schema)["paths"]["/health"]
    doc["components"] = {"schemas": {"Cycle": schema}}
    with pytest.raises(contract.ContractError) as exc:
        plan(doc, CASE, SmokeCase("GET", "/other", 200))
    assert exc.value.code == code
    assert exc.value.__notes__ == ["Case 2"]
    assert "private-marker" not in str(exc.value)


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize(("supported", "other", "path", "code"), [
    ("/items/{id}", "/items/{name}.json", "/items/123", None),
    ("/items/{id}", "/items/{name}.json", "/items/123.json", "contract_feature"),
    ("/items/{id}", "/items/v{major}-{minor}.json", "/items/v12.json", None),
    ("/items/{id}", "/items/v{major}-{minor}.json", "/items/v1-2.json", "contract_feature"),
    ("/items/{id}/details", "/items/{name}.json/archive", "/items/123.json/details", None),
    ("/items/{id}", "/items/{other}", "/items/123", "contract_operation"),
    ("/items/123.json", "/items/{name}.json", "/items/123.json", None),
    ("/elsewhere/{id}", "/items/{name}.json", "/items/123.json", "contract_feature"),
])
def test_template_selection(supported, other, path, code, reverse):
    doc = document({"type": "integer"})
    item = doc["paths"].pop("/health")
    if "{id}" in supported:
        item["parameters"] = [{"name": "id", "in": "path", "required": True, "schema": {"type": "string"}}]
    entries = [(supported, item), (other, {})]
    doc["paths"] = dict(reversed(entries) if reverse else entries)
    case = SmokeCase("GET", path, 200)
    if code:
        with pytest.raises(contract.ContractError) as exc:
            plan(doc, case)
        assert exc.value.code == code
    else:
        assert execute(plan(doc, case), httpx.Response(200, json=42)).cases[0].outcome == "passed"


def test_path_values_inheritance_and_response_priority():
    doc = document({"type": "integer"})
    item = doc["paths"]["/items/{id}"] = doc["paths"].pop("/health")
    item["parameters"] = [{"name": "id", "in": "path", "required": True, "schema": {"type": "string"}}]
    item["get"]["parameters"] = [
        {"name": "id", "in": "path", "required": True, "schema": {"type": "integer", "minimum": 1}},
        {"name": "limit", "in": "query", "schema": {"type": "integer"}},
    ]
    responses = item["get"]["responses"]
    responses.update({"2XX": {"description": "empty"}, "default": {"description": "empty"}})
    prepared = plan(doc, SmokeCase("GET", "/items/1", 200))
    assert execute(prepared, httpx.Response(200, json=42)).cases[0].outcome == "passed"
    for status in (201, 404):
        prepared = plan(doc, SmokeCase("GET", "/items/1", status))
        assert execute(prepared, httpx.Response(status)).cases[0].outcome == "passed"
    for path in ("/items/0", "/items/text"):
        with pytest.raises(contract.ContractError, match="contract_parameter"):
            plan(doc, SmokeCase("GET", path, 200))
    item["get"]["parameters"][-1]["required"] = True
    with pytest.raises(contract.ContractError, match="contract_parameter"):
        plan(doc, SmokeCase("GET", "/items/1", 200))


@pytest.mark.parametrize(("method", "status"), [("HEAD", 200), ("GET", 204), ("GET", 304)])
def test_empty_representation(method, status):
    doc = document({"type": "string"})
    item = doc["paths"]["/health"]
    item[method.lower()] = {"responses": {str(status): item["get"]["responses"]["200"]}}
    prepared = plan(doc, SmokeCase(method, "/health", status))
    assert execute(prepared, httpx.Response(status)).cases[0].outcome == "passed"
    assert execute(prepared, httpx.Response(status, content=b"x")).cases[0].reason == "contract_content"


@pytest.mark.parametrize("origin", ["proxy", "unknown"])
def test_proxy_response_is_never_contract_evidence(origin):
    response = httpx.Response(200, json=42, headers={"X-TrialChimp-Origin": origin})
    case = execute(plan(document({"type": "integer"})), response, proxied=True).cases[0]
    assert (case.outcome, case.reason) == ("communication_error", origin)


def test_complexity_and_time_limits(monkeypatch):
    prepared = plan(document({"type": "array", "items": {"type": "integer"}}))
    case = execute(prepared, httpx.Response(200, json=[0] * contract.MAX_NODES)).cases[0]
    assert (case.outcome, case.reason) == ("inconclusive", "contract_limit")
    clock = iter(range(100))
    monkeypatch.setattr(contract, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    with pytest.raises(contract.ContractError, match="contract_limit"):
        plan(document({"type": "integer"}))
    case = execute(prepared, httpx.Response(200, json=[1, 2, 3])).cases[0]
    assert (case.outcome, case.reason) == ("inconclusive", "contract_limit")


@pytest.mark.parametrize(("key", "value", "code"), [
    ("security", [{"auth": []}], "contract_feature"),
    ("callbacks", {}, "contract_feature"),
    ("requestBody", {"required": True}, "contract_feature"),
    ("responses", {"200": {"description": "ok", "headers": {}}}, "contract_feature"),
    ("responses", {"201": {"description": "created"}}, "contract_response"),
])
def test_unsupported_selected_operation(key, value, code):
    doc = document({"type": "string"})
    doc["paths"]["/health"]["get"][key] = value
    with pytest.raises(contract.ContractError, match=code):
        plan(doc)


@pytest.mark.parametrize("version", ["3.0.3", "3.1.0"])
def test_exact_numeric_boundary(version):
    bounds = {"exclusiveMinimum": 1} if version == "3.1.0" else {"minimum": 1, "exclusiveMinimum": True}
    prepared = plan(document({"type": "number", **bounds}, version))
    for value, outcome in [(b"1", "failed"), (b"1.000000000000000000001", "passed")]:
        case = execute(prepared, httpx.Response(200, content=value, headers={"content-type": "application/json"}))
        assert case.cases[0].outcome == outcome


class BodyStream(httpx.AsyncByteStream):
    def __init__(self, chunks):
        self.chunks = chunks
        self.closed = False

    async def __aiter__(self):
        for chunk in self.chunks:
            if isinstance(chunk, Exception):
                raise chunk
            yield chunk

    async def aclose(self):
        self.closed = True


def test_unsupported_charset_is_inconclusive_before_reading():
    stream = BodyStream([AssertionError("Unsupported representation read")])
    response = httpx.Response(200, stream=stream, headers={"content-type": "application/json; charset=utf-16"})
    case = execute(plan(document({"type": "integer"})), response).cases[0]
    assert (case.outcome, case.reason) == ("inconclusive", "contract_media_parameter")
    assert stream.closed


@pytest.mark.parametrize(("encoding", "chunks", "reason", "outcome"), [
    ("gzip", [AssertionError("Compressed stream read")], "contract_encoding", "inconclusive"),
    ("identity", [b" " * contract.MAX_DOCUMENT_BYTES, b"x"], "contract_limit", "inconclusive"),
    ("identity", [b"{", httpx.ReadTimeout("private-marker")], "timeout", "communication_error"),
    ("identity", [httpx.ReadError("private-marker")], "transport", "communication_error"),
])
def test_stream_limits_and_cleanup(encoding, chunks, reason, outcome):
    stream = BodyStream(chunks)
    response = httpx.Response(200, stream=stream, headers={"content-type": "application/json",
                                                         "content-encoding": encoding})
    result = execute(plan(document({"type": "integer"})), response)
    case = result.cases[0]
    assert (case.reason, case.outcome, case.observed_status) == (reason, outcome, 200)
    assert stream.closed
    assert "private-marker" not in " ".join(smoke_lines(result))


def test_invalid_later_contract_prevents_docker_or_http_dispatch(monkeypatch, tmp_path, capsys):
    import sys

    from trialchimp import cli

    doc = document({"type": "integer"})
    doc["paths"]["/other"] = {"$ref": "https://private-marker"}
    file = tmp_path / "private-marker.json"
    file.write_text(json.dumps(doc), encoding="utf-8")
    monkeypatch.setattr(cli, "run_docker_command", lambda *_: pytest.fail("Docker started"))
    monkeypatch.setattr(cli, "execute_smoke", lambda *_: pytest.fail("HTTP started"))
    for option, target in [("--url", "http://localhost"), ("--project", "examples/demo_api")]:
        monkeypatch.setattr(sys, "argv", ["trialchimp", "test", option, target, "--case", "GET", "/health", "200",
                                          "--case", "GET", "/other", "200", "--openapi", str(file)])
        assert cli.main() == 2
        text = capsys.readouterr().err
        assert "Case 2 [contract_reference]" in text and "private-marker" not in text

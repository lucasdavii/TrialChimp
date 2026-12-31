import asyncio
import copy
import json
import sys
from dataclasses import replace

import httpx
import pytest

from trialchimp import cli
from trialchimp.contract import ContractError
from trialchimp.smoke import PlanError, SmokePlan, run_smoke
from trialchimp.suite import suite_plan
from trialchimp.suite_cli import template


def prepare(data, ids=("health-is-ok",), document=None):
    return suite_plan(json.dumps(data).encode(), 3, document, [], ids)


@pytest.mark.parametrize(("field", "value"), [
    ("method", "POST"), ("path", "/../private"), ("path", "//host"),
    ("headers", {"Host": "private"}), ("headers", {"x-test-label": "private\r\n"}),
    ("query", {"q": [1]}), ("body", "private"),
])
def test_bad_unselected_case_blocks_entire_plan(field, value):
    data = template()
    case = copy.deepcopy(data["groups"][0]["cases"][0])
    case["id"] = "second"
    case["request"][field] = value
    data["groups"][0]["cases"].append(case)
    with pytest.raises(PlanError) as exc:
        prepare(data)
    assert "private" not in str(exc.value)


@pytest.mark.parametrize("case_id", ["INVALID", "a\n", "a" * 49, "health-is-ok"])
def test_case_id_unique_across_groups(case_id):
    data = template()
    second = copy.deepcopy(data["groups"][0])
    second["id"] = "second"
    second["cases"][0]["id"] = case_id
    data["groups"].append(second)
    with pytest.raises(PlanError):
        prepare(data)


@pytest.mark.parametrize(("status", "headers", "body", "reason"), [
    (200, {"x-check": "present"}, {"a/b": [True]}, None),
    (200, {}, {"a/b": [True]}, "suite_header"),
    (200, {"x-check": "present"}, {"a/b": [1]}, "suite_value"),
    (200, {"x-check": "present"}, {}, "suite_value"),
])
def test_authored_request_checks_and_selection(status, headers, body, reason):
    data = template()
    case = data["groups"][0]["cases"][0]
    extra = copy.deepcopy(case)
    extra["id"] = "skip-me"
    data["groups"][0]["cases"].insert(0, extra)
    case["request"].update(path="/items/{id}", path_params={"id": 7}, query={"q": "one & two"},
                           headers={"X-Test-Label": "example"})
    case["expect"]["checks"] = [{"op": "header_present", "name": "X-Check"},
                                {"op": "json_equals", "pointer": "/a~1b/0", "value": True}]
    _, plan, selected = prepare(data)

    def handler(request):
        assert request.url.path == "/items/7"
        assert dict(request.url.params) == {"q": "one & two"}
        assert request.headers["x-test-label"] == "example"
        return httpx.Response(status, json=body, headers=headers)

    run = asyncio.run(run_smoke(plan, httpx.URL("http://localhost"), selected=selected,
                                transport=httpx.MockTransport(handler)))
    assert [(c.case_id, c.reason, c.outcome) for c in run.cases] == [
        ("health-is-ok", reason, "failed" if reason else "passed")]


def test_contract_and_authored_expectations_share_body():
    data = template()
    case = data["groups"][0]["cases"][0]
    case["expect"]["contract"] = True
    case["request"]["query"] = {"q": 1}
    case["request"]["headers"] = {"x-test-label": "demo"}
    operation = {"parameters": [
        {"name": "q", "in": "query", "required": True, "schema": {"type": "integer"}},
        {"name": "X-Test-Label", "in": "header", "required": True, "schema": {"type": "string"}}],
        "responses": {"200": {"description": "OK", "content": {"application/json": {"schema": {"type": "object"}}}}}}
    document = json.dumps({"openapi": "3.1.0", "paths": {"/health": {"get": operation}}}).encode()
    _, plan, selected = prepare(data, document=document)
    result = asyncio.run(run_smoke(plan, httpx.URL("http://localhost"), selected=selected,
                                   transport=httpx.MockTransport(lambda _: httpx.Response(200, json={"status": "ok"}))))
    assert result.cases[0].checked_contract and result.cases[0].outcome == "passed"
    case["request"]["query"]["q"] = "bad"
    with pytest.raises(ContractError, match="contract_parameter"):
        prepare(data, document=document)


@pytest.mark.parametrize(("interactive", "answer", "code"), [(False, "RUN", 2), (True, "no", 130)])
def test_confirmation_precedes_docker(tmp_path, monkeypatch, interactive, answer, code):
    path = tmp_path / "suite.json"
    path.write_text(json.dumps(template()))
    monkeypatch.setattr(sys, "argv", ["trialchimp", "test", "--project", "examples/demo_api",
                                      "--suite", str(path), "--group", "smoke"])
    monkeypatch.setattr(sys.stdin, "isatty", lambda: interactive)
    monkeypatch.setattr("builtins.input", lambda _: answer)
    monkeypatch.setattr(cli, "run_docker_command", lambda _: pytest.fail("Unexpected Docker startup"))
    assert cli.main() == code


def test_selection_is_explicit_ordered_and_deduplicated():
    data = template()
    second = copy.deepcopy(data["groups"][0])
    second["id"] = "other"
    second["cases"][0]["id"] = "second"
    data["groups"].append(second)
    body = json.dumps(data).encode()
    for groups, ids in [([], []), (["missing"], []), ([], ["unknown"])]:
        with pytest.raises(PlanError):
            suite_plan(body, 3, None, groups, ids)
    assert suite_plan(body, 3, None, ["other"], ["second", "health-is-ok"])[2] == (0, 1)


def test_reserved_examples_inert_and_duplicate_keys_rejected():
    data = template()
    data["_examples"] = [{"approved": True, "request": {"method": "POST"}}]
    assert len(prepare(data)[1].cases) == 1
    data["approved"] = True
    with pytest.raises(PlanError):
        prepare(data)
    with pytest.raises(ContractError):
        suite_plan(b'{"schema_version":1,"schema_version":1}', 1, None, [], [])
    with pytest.raises(PlanError):
        suite_plan(b" " * (256 * 1024 + 1), 1, None, [], [])


def test_guided_authoring_and_exclusive_creation(tmp_path, monkeypatch):
    path = tmp_path / "suite.json"
    monkeypatch.setattr(sys, "argv", ["trialchimp", "suite", "init", "--guided", "--output", str(path)])
    inputs = iter(["Bad", "demo", "checks", "ping", "POST", "", "//unsafe", "/health", "101", "200", "y",
                   '{"q":[]}', "", '{"Host":"private"}', '{"x-test-label":"demo"}',
                   '[{"op":"json_equals","pointer":"invalid","value":"private"}]',
                   '[{"op":"json_equals","pointer":"/status","value":"ok"}]', "n"])
    monkeypatch.setattr("builtins.input", lambda _: next(inputs))
    assert cli.main() == 0
    initial = path.read_bytes()
    case = suite_plan(initial, 3, None, ["checks"], [])[1].cases[0]
    assert case.case_id == "ping" and case.headers == (("x-test-label", "demo"),)
    assert case.comparisons == ((("status",), "ok"),)
    monkeypatch.setattr(sys, "argv", ["trialchimp", "suite", "init", "--output", str(path)])
    assert cli.main() == 2 and path.read_bytes() == initial


@pytest.mark.parametrize("changes", [
    {"comparisons": ("invalid",)},
    {"comparisons": (((1,), True),)},
    {"comparisons": ((("data",), object()),)},
    {"comparisons": ((("data",), float("nan")),)},
    {"method": "HEAD"}, {"expected_status": 204},
    {"headers": (("host", "private"),)},
    {"required_headers": ("X-TrialChimp-Origin",)},
    {"contract": "true"},
])
def test_engine_rejects_directly_constructed_invalid_authored_cases(changes):
    case = prepare(template())[1].cases[0]
    with pytest.raises(PlanError) as error:
        SmokePlan((replace(case, **changes),), 3)
    assert "private" not in str(error.value)


def test_engine_rejects_mutated_json_before_transport():
    case = prepare(template())[1].cases[0]
    value = [1]
    plan = SmokePlan((replace(case, comparisons=(((), value),)),), 3)
    value.append(value)
    with pytest.raises(PlanError, match="JSON value complexity"):
        asyncio.run(run_smoke(plan, httpx.URL("http://localhost"), selected=(0,),
                              transport=httpx.MockTransport(lambda _: pytest.fail("Unexpected request"))))


@pytest.mark.parametrize(("url", "proxied"), [
    ("https://example.test", False), ("http://127.0.0.1:8080", False), ("http://127.0.0.1:8080", True),
])
def test_engine_refuses_post_outside_verified_demo(url, proxied, monkeypatch):
    case = prepare(template())[1].cases[0]
    plan = SmokePlan((replace(case, method="POST", path="/registrations", route=None, body=b"{}"),), 3)
    monkeypatch.setattr(httpx, "AsyncHTTPTransport", lambda **_: pytest.fail("Transport opened"))
    with pytest.raises(PlanError, match="trusted Docker demo session"):
        asyncio.run(run_smoke(plan, httpx.URL(url), proxied=proxied, selected=(0,), confirmation="RUN"))


@pytest.mark.parametrize("changes", [
    {"body": None},
    {"body": b'{"x":1,"x":2}'},
    {"body": b'{"x":NaN}'},
    {"body": b"[" * 17 + b"0" + b"]" * 17},
    {"body": b"[" + b"0," * 1024 + b"0]"},
    {"body": b'"' + b"x" * (16 * 1024) + b'"'},
    {"path": "/echo/1"},
    {"method": "GET"},
])
def test_engine_rejects_unsafe_post_case(changes):
    base = prepare(template())[1].cases[0]
    case = replace(base, method="POST", path="/registrations", route=None, body=b"{}")
    with pytest.raises(PlanError):
        SmokePlan((replace(case, **changes),), 3)


def test_post_cli_blocks_manual_loopback_and_hides_confirmed_body(tmp_path, monkeypatch, capsys):
    case = {"id": "create", "request": {"method": "POST", "path": "/registrations",
                                        "body": {"username": "private-demo"}},
            "expect": {"status": 201}}
    data = template()
    data["groups"][0]["cases"] = [case]
    path = tmp_path / "suite.json"
    path.write_text(json.dumps(data))
    selection = ["--suite", str(path), "--group", "smoke"]
    monkeypatch.setattr(sys, "argv", ["trialchimp", "test", "--url", "http://127.0.0.1:8888", *selection])
    monkeypatch.setattr("builtins.input", lambda _: pytest.fail("Prompt opened for manual loopback"))
    assert cli.main() == 2
    assert "POST requires the trusted Docker demo" in capsys.readouterr().err
    monkeypatch.setattr(sys, "argv", ["trialchimp", "test", "--project", "examples/demo_api", *selection,
                                      "--on-failure", "continue"])
    monkeypatch.setattr(cli, "run_docker_command", lambda _: pytest.fail("Docker started in automated POST mode"))
    assert cli.main() == 2
    assert "POST requires the interactive failure policy" in capsys.readouterr().err
    monkeypatch.setattr(sys, "argv", ["trialchimp", "test", "--project", "examples/demo_api", *selection])
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _: "no")
    monkeypatch.setattr(cli, "run_docker_command", lambda _: pytest.fail("Docker started before RUN"))
    assert cli.main() == 130
    captured = capsys.readouterr()
    assert "May modify demo data" in captured.out
    assert "private-demo" not in captured.out + captured.err


def test_preview_shows_routes_and_checks_without_values(tmp_path, monkeypatch, capsys):
    data = template()
    case = data["groups"][0]["cases"][0]
    case["request"].update(path="/items/{id}", path_params={"id": "private-binding"},
                           query={"q": "private-query"}, headers={"x-test-label": "private-header"})
    case["expect"]["checks"] += [{"op": "header_present", "name": "content-type"},
                                 {"op": "json_equals", "pointer": "/token", "value": "private-expected"}]
    path = tmp_path / "suite.json"
    path.write_text(json.dumps(data))
    monkeypatch.setattr(sys, "argv", ["trialchimp", "test", "--project", "examples/demo_api",
                                     "--suite", str(path), "--group", "smoke"])
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _: "no")
    assert cli.main() == 130
    output = capsys.readouterr().out
    assert all(fragment in output for fragment in ("GET /items/{id}", "expected HTTP 200", "Query inputs: q",
                                                   "content-type", "/status", "/[redacted]"))
    assert "private-" not in output

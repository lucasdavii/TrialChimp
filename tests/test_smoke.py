import asyncio
from types import SimpleNamespace

import httpx
import pytest

from trialchimp import smoke
from trialchimp.smoke import PlanError, SmokeCase, SmokePlan, run_smoke


@pytest.mark.parametrize("case", [
    SmokeCase("POST", "/health", 200),
    SmokeCase("GET", "//example.test/health", 200),
    SmokeCase("GET", "/../health", 200),
    SmokeCase("GET", "/%2Fhealth", 200),
    SmokeCase("GET", "/health?token=secret-marker", 200),
    SmokeCase("HEAD", "/health", 101),
])
def test_smoke_rejects_invalid_cases_without_echoing_input(case):
    with pytest.raises(PlanError, match="Invalid case 2") as error:
        SmokePlan((SmokeCase("GET", "/health", 200), case), 5)
    assert case.path not in str(error.value)


@pytest.mark.parametrize("case", [
    pytest.param(None, id="null-case"),
    pytest.param({"method": "GET", "path": "/private-marker", "expected_status": 200}, id="mapping-case"),
    pytest.param(SmokeCase("GET", None, 200), id="null-path"),
    pytest.param(SmokeCase("GET", 123, 200), id="numeric-path"),
    pytest.param(SmokeCase("GET", b"/private-marker", 200), id="bytes-path"),
    pytest.param(SmokeCase("GET", ["/private-marker"], 200), id="list-path"),
    pytest.param(SmokeCase(["private-marker"], "/health", 200), id="list-method"),
])
def test_smoke_rejects_malformed_case_types_with_a_sanitized_plan_error(case):
    with pytest.raises(PlanError) as error:
        SmokePlan((SmokeCase("GET", "/health", 200), case), 5)
    assert str(error.value) == "Invalid case 2. Use GET or HEAD, a plain absolute path and status 200 to 599."


@pytest.mark.parametrize("url", [
    "ftp://example.test", "http://user:password@example.test", "http://example.test/base",
    "http://example.test/?q=value", "http://example.test/#fragment",
])
def test_smoke_rejects_non_origin_target_before_transport(url):
    def unexpected_request(request):
        pytest.fail("Invalid origin reached the transport")

    plan = SmokePlan((SmokeCase("GET", "/health", 200),), 5)
    with pytest.raises(PlanError):
        asyncio.run(run_smoke(plan, httpx.URL(url), transport=httpx.MockTransport(unexpected_request)))


def test_smoke_executes_only_selected_cases_and_does_not_follow_redirects():
    requests = []

    def handler(request):
        requests.append((request.method, str(request.url)))
        if request.method == "HEAD":
            return httpx.Response(302, headers={"Location": "https://example.test/elsewhere"})
        return httpx.Response(200, headers={"X-TrialChimp-Origin": "proxy"})

    plan = SmokePlan((SmokeCase("GET", "/health", 200), SmokeCase("HEAD", "/redirect", 200)), 5)
    result = asyncio.run(run_smoke(plan, httpx.URL("http://localhost:8000"), transport=httpx.MockTransport(handler)))
    assert requests == [("GET", "http://localhost:8000/health"), ("HEAD", "http://localhost:8000/redirect")]
    assert [(case.outcome, case.observed_status, case.origin) for case in result.cases] == [
        ("passed", 200, "direct"), ("failed", 302, "direct"),
    ]


@pytest.mark.parametrize(("headers", "outcome", "reason"), [
    ([("X-TrialChimp-Origin", "api")], "passed", None),
    ([("X-TrialChimp-Origin", "proxy")], "communication_error", "proxy"),
    ([], "communication_error", "unknown"),
    ([("X-TrialChimp-Origin", "api"), ("X-TrialChimp-Origin", "proxy")], "communication_error", "unknown"),
])
def test_smoke_proxy_requires_unambiguous_api_origin(headers, outcome, reason):
    transport = httpx.MockTransport(lambda request: httpx.Response(200, headers=headers))
    plan = SmokePlan((SmokeCase("GET", "/health", 200),), 5)
    result = asyncio.run(run_smoke(plan, httpx.URL("http://127.0.0.1:8000"), proxied=True, transport=transport))
    assert (result.cases[0].outcome, result.cases[0].reason) == (outcome, reason)


def test_smoke_preserves_timeout_and_marks_later_cases_not_run(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(smoke, "time", SimpleNamespace(monotonic=lambda: clock[0]))

    def handler(request):
        assert request.url.path == "/slow"
        clock[0] = smoke.RUN_SECONDS
        raise httpx.ReadTimeout("sensitive transport details")

    plan = SmokePlan((SmokeCase("GET", "/slow", 200), SmokeCase("HEAD", "/health", 200)), 30)
    result = asyncio.run(run_smoke(plan, httpx.URL("http://localhost"), transport=httpx.MockTransport(handler)))
    assert [(case.outcome, case.reason) for case in result.cases] == [
        ("communication_error", "timeout"), ("not_run", "run_deadline"),
    ]
    assert "sensitive" not in repr(result)

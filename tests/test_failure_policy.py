import asyncio
import os
import signal
import sys
import time
from types import SimpleNamespace

import httpx
import pytest

from trialchimp import cli, interaction, smoke
from trialchimp.docker_environment import _post_session
from trialchimp.smoke import SmokeCase, SmokePlan, run_smoke

URL = httpx.URL("http://127.0.0.1:8080/")
PLAN = SmokePlan(tuple(SmokeCase("GET", f"/{i}", 200) for i in range(3)), 3)


@pytest.mark.parametrize(("policy", "outcomes", "reason"), [
    ("continue", ["failed", "passed", "passed"], None),
    ("fail-fast", ["failed", "not_run", "not_run"], "fail_fast"),
])
def test_automated_failure_policies(policy, outcomes, reason):
    paths = []

    def request(req):
        paths.append(req.url.path)
        return httpx.Response(500 if req.url.path == "/0" else 200)

    result = asyncio.run(run_smoke(PLAN, URL, transport=httpx.MockTransport(request), policy=policy))
    assert [case.outcome for case in result.cases] == outcomes
    assert len(paths) == outcomes.count("passed") + 1
    assert result.stop_reason == reason
    assert all(case.reason == reason for case in result.cases if case.outcome == "not_run")


def test_menu_details_do_not_repeat_requests(monkeypatch, capsys):
    answers = iter(("1", "1", "2", "3"))
    paths = []

    async def read(_):
        return next(answers)

    def request(req):
        paths.append(req.url.path)
        return httpx.Response(500)

    monkeypatch.setattr(interaction, "read_choice", read)
    result = asyncio.run(run_smoke(PLAN, URL, transport=httpx.MockTransport(request),
                                   policy="interactive", decide=interaction.failure_decision))
    assert paths == ["/0", "/1", "/2"]
    assert capsys.readouterr().out.count("Observed HTTP 500") == 2
    assert len(result.cases) == 3


def test_interactive_stop_and_eof_preserve_partials(monkeypatch):
    async def stop(_):
        return "4"

    async def eof(_):
        raise EOFError

    for reader, reason in ((stop, "user_stopped"), (eof, "cancelled")):
        monkeypatch.setattr(interaction, "read_choice", reader)
        run = asyncio.run(run_smoke(PLAN, URL, transport=httpx.MockTransport(lambda _: httpx.Response(500)),
                                    policy="interactive", decide=interaction.failure_decision))
        assert run.stop_reason == reason
        assert [c.outcome for c in run.cases] == ["failed", "not_run", "not_run"]


@pytest.mark.parametrize(("times", "session", "reason"), [
    ((38, 20, 3), None, None),
    ((38, 22, 1), None, "investigation_deadline"),
    ((22,), 20, "session_expired"),
])
def test_investigation_budget_is_separate_and_bounded(monkeypatch, times, session, reason):
    now = 100
    calls = []
    delays = iter(times)
    monkeypatch.setattr(smoke, "time", SimpleNamespace(monotonic=lambda: now))

    def request(req):
        calls.append(req.url.path)
        return httpx.Response(500, headers={"X-TrialChimp-Origin": "api"})

    async def decide(_result, deadline):
        nonlocal now
        assert deadline <= 100 + (session or 60)
        now += next(delays)
        return "next"

    with _post_session(URL, 100 + session if session is not None else float("inf")):
        result = asyncio.run(run_smoke(PLAN, URL, proxied=True, transport=httpx.MockTransport(request),
                                       policy="interactive", decide=decide))
    assert result.stop_reason == reason
    assert len(calls) == (1 if session else 2 if reason else 3)


@pytest.mark.parametrize("during_prompt", [False, True])
def test_task_cancellation_preserves_interrupted_and_completed_cases(during_prompt):
    async def run():
        active = asyncio.Event()

        async def request(req):
            if req.url.path == "/0":
                return httpx.Response(500 if during_prompt else 200)
            active.set()
            await asyncio.Future()

        async def decide(*_):
            active.set()
            await asyncio.Future()

        mode = {"policy": "interactive", "decide": decide} if during_prompt else {}
        task = asyncio.create_task(run_smoke(PLAN, URL, transport=httpx.MockTransport(request), **mode))
        await active.wait()
        task.cancel()
        return await task

    result = asyncio.run(run())
    assert result.stop_reason == "cancelled"
    assert [c.outcome for c in result.cases] == (
        ["failed", "not_run", "not_run"] if during_prompt else ["passed", "interrupted", "not_run"]
    )


def test_transport_timeout_is_a_failure_without_repeating_request():
    def request(req):
        if req.url.path != "/0":
            pytest.fail("Unexpected request after timeout")
        raise httpx.ReadTimeout("private detail")

    result = asyncio.run(run_smoke(PLAN, URL, transport=httpx.MockTransport(request), policy="fail-fast"))
    assert result.cases[0].outcome == "communication_error"
    assert result.cases[0].reason == "timeout"
    assert result.cases[1].reason == "fail_fast"


@pytest.mark.parametrize("name", ["SIGTERM", "SIGBREAK"])
def test_signal_in_event_loop_preserves_partial_run(name, monkeypatch, capsys):
    if not hasattr(signal, name):
        pytest.skip(f"{name} is unavailable")
    delivered = getattr(signal, name)
    original = signal.getsignal(delivered)
    paths = []

    async def request(req):
        paths.append(req.url.path)
        if req.url.path == "/0":
            return httpx.Response(200, headers={"X-TrialChimp-Origin": "api"})
        asyncio.get_running_loop().call_soon(signal.raise_signal, delivered)
        await asyncio.Future()

    monkeypatch.setattr(httpx, "AsyncHTTPTransport", lambda **_: httpx.MockTransport(request))
    with cli.termination_signals():
        assert cli.execute_smoke(PLAN, URL, proxied=True) == 130
    assert signal.getsignal(delivered) == original
    output = capsys.readouterr().out
    assert paths == ["/0", "/1"]
    assert "Case 1 GET: Passed" in output
    assert "Case 2 GET: Interrupted" in output and "Request outcome is unknown" in output
    assert "Case 3 GET: Not run" in output


@pytest.mark.parametrize("policy", ["interactive", "fail-fast", "continue"])
def test_exhausted_execution_budget_does_not_open_investigation(policy, monkeypatch):
    clock = [0]
    monkeypatch.setattr(smoke, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    paths = []

    def request(req):
        paths.append(req.url.path)
        clock[0] = smoke.RUN_SECONDS
        return httpx.Response(500)

    async def investigate(*_):
        pytest.fail("Investigation opened after execution deadline")

    mode = {"decide": investigate} if policy == "interactive" else {}
    result = asyncio.run(run_smoke(PLAN, URL, transport=httpx.MockTransport(request), policy=policy, **mode))
    assert paths == ["/0"]
    assert result.stop_reason == "run_deadline"
    assert [(case.outcome, case.reason) for case in result.cases] == [
        ("failed", None), ("not_run", "run_deadline"), ("not_run", "run_deadline"),
    ]


@pytest.mark.skipif(os.name == "nt", reason="POSIX pseudo-terminal")
def test_posix_terminal_choice_and_deadline(monkeypatch):
    master, slave = os.openpty()
    try:
        with os.fdopen(slave, "r") as terminal:
            monkeypatch.setattr(sys, "stdin", terminal)
            os.write(master, b"2\n")
            assert asyncio.run(interaction.read_choice(time.monotonic() + 1)) == "2"
            with pytest.raises(TimeoutError):
                asyncio.run(interaction.read_choice(time.monotonic() + 0.02))
    finally:
        os.close(master)


@pytest.mark.skipif(os.name != "nt", reason="Windows console")
def test_windows_console_choice_and_deadline(monkeypatch):
    import msvcrt

    keys = ["1", "\b", "2", "\r"]
    monkeypatch.setattr(msvcrt, "kbhit", lambda: bool(keys))
    monkeypatch.setattr(msvcrt, "getwch", lambda: keys.pop(0))
    assert asyncio.run(interaction.read_choice(time.monotonic() + 1)) == "2"
    with pytest.raises(TimeoutError):
        asyncio.run(interaction.read_choice(time.monotonic() + 0.02))


@pytest.mark.skipif(os.name != "nt", reason="Windows console")
@pytest.mark.parametrize("invalid", ["abc3xyz", "133", "3" + "x" * 130])
def test_windows_menu_rejects_full_invalid_entry_before_stop(invalid, monkeypatch, capsys):
    import msvcrt

    keys = iter(invalid + "\r4\r")
    monkeypatch.setattr(msvcrt, "kbhit", lambda: True)
    monkeypatch.setattr(msvcrt, "getwch", lambda: next(keys))
    result = smoke.CaseResult(1, "GET", 200, "failed", 500)
    assert asyncio.run(interaction.failure_decision(result, time.monotonic() + 2)) == "stop"
    output = capsys.readouterr().out
    assert "Choose 1, 2, 3 or 4." in output
    if not invalid.isdigit():
        assert invalid not in output

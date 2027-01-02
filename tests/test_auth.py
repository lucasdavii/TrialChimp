import asyncio
import getpass
import logging
import subprocess
import sys
import warnings
from types import SimpleNamespace

import httpx
import pytest

from trialchimp import auth, cli
from trialchimp.http_client import AuthTransportError, get_status
from trialchimp.smoke import SmokeCase, SmokePlan, run_smoke

ORIGIN = httpx.URL("https://qa.example.invalid")
SECRET = "synthetic-marker-42"


def interactive(monkeypatch):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)


@pytest.mark.parametrize(("scheme", "header", "expected"), [
    ("bearer", "Authorization", f"Bearer {SECRET}"),
    ("api-key", "X-API-Key", SECRET),
])
@pytest.mark.parametrize(("status", "code"), [(200, 0), (401, 1), (403, 1), (302, 1)])
def test_authenticated_check_cli_does_not_follow_redirect_or_show_reflections(
    monkeypatch, capsys, caplog, scheme, header, expected, status, code,
):
    interactive(monkeypatch)
    monkeypatch.setattr(getpass, "getpass", lambda _: SECRET)
    requests = []

    def reply(request):
        assert request.url == ORIGIN.copy_with(path="/health")
        assert request.headers[header] == expected
        requests.append(request)
        logging.getLogger("httpcore.http11").debug("reflected %s", SECRET)
        return httpx.Response(status, headers={"Location": "https://other.example.invalid/",
                                              "X-Reflect": SECRET}, text=SECRET)

    monkeypatch.setattr(cli, "get_status", lambda url, timeout, **kwargs: get_status(
        url, timeout, transport=httpx.MockTransport(reply), **kwargs,
    ))
    caplog.set_level(logging.DEBUG, logger="httpcore.http11")
    monkeypatch.setattr(sys, "argv", ["trialchimp", "check", "--url", f"{ORIGIN}/health", "--auth", scheme])
    assert cli.main() == code
    assert len(requests) == 1 and header not in requests[0].headers
    out, err = capsys.readouterr()
    assert f"HTTP {status}" in out
    assert SECRET not in out + err + caplog.text


@pytest.mark.parametrize("target", ["http://qa.example.invalid", "https://qa.example.invalid:444",
                                    "https://qa.example.invalid.evil.invalid", "https://other.example.invalid"])
def test_transport_rejects_mismatched_origins_before_sending(target):
    credentials = auth.RequestAuth(ORIGIN, "bearer", SECRET)
    transport = httpx.MockTransport(lambda _: pytest.fail("Unauthorized request was sent"))
    with pytest.raises(auth.AuthError, match="auth_origin"):
        get_status(httpx.URL(target), 1, transport=transport, auth=credentials)
    plan = SmokePlan((SmokeCase("GET", "/health", 200),), 1)
    with pytest.raises(auth.AuthError, match="auth_origin"):
        asyncio.run(run_smoke(plan, httpx.URL(target), transport=transport, auth=credentials))


def test_effective_https_port_and_host_must_match():
    credentials = auth.RequestAuth(ORIGIN, "api-key", SECRET)
    request = httpx.Request("GET", "https://QA.example.invalid:443/", headers={"Host": "other.example.invalid"})
    with pytest.raises(auth.AuthError, match="auth_request"), credentials.apply(request):
        pytest.fail("Overridden Host accepted")
    assert "X-API-Key" not in request.headers
    request = httpx.Request("GET", "https://QA.example.invalid:443/")
    with credentials.apply(request):
        assert request.headers["X-API-Key"] == SECRET
    assert "X-API-Key" not in request.headers
    credentials.clear()
    with pytest.raises(auth.AuthError, match="auth_credential"), credentials.apply(request):
        pytest.fail("Cleared credential reused")


@pytest.mark.parametrize("error", [httpx.ReadTimeout, httpx.ConnectError, RuntimeError])
def test_check_transport_exception_does_not_retain_credential(error):
    credentials = auth.RequestAuth(ORIGIN, "api-key", SECRET)

    def reply(_):
        raise error(SECRET)

    with pytest.raises(httpx.RequestError) as recorded:
        get_status(ORIGIN, 1, transport=httpx.MockTransport(reply), auth=credentials)
    assert SECRET not in str(recorded.value)
    assert recorded.value.__context__ is None and recorded.value.__cause__ is None


def test_terminal_without_hidden_input_aborts_before_reading(monkeypatch):
    interactive(monkeypatch)

    def fallback(_):
        warnings.warn("Fallback", getpass.GetPassWarning, stacklevel=2)
        pytest.fail("Re-read with echo")

    monkeypatch.setattr(getpass, "getpass", fallback)
    with pytest.raises(auth.AuthError, match="auth_terminal"):
        auth.prompt_auth(ORIGIN, "bearer")


@pytest.mark.parametrize("args", [
    ("check", "--url", str(ORIGIN), "--auth", "bearer"),
    ("test", "--url", str(ORIGIN), "--case", "GET", "/", "200", "--auth", "api-key"),
    ("check", "--url", "http://127.0.0.1", "--auth", "bearer"),
    ("test", "--project", "examples/demo_api", "--case", "GET", "/", "200", "--auth", "bearer"),
    ("scan", "--url", str(ORIGIN), "--auth", "bearer"),
    ("check", "--url", str(ORIGIN), "--auth", SECRET),
])
def test_unsupported_cli_invocations_never_prompt_or_send(args):
    run = subprocess.run([sys.executable, "-m", "trialchimp", *args],
                         check=False, capture_output=True, text=True, timeout=8)
    assert run.returncode == 2
    assert SECRET not in run.stdout + run.stderr
    assert "(hidden)" not in run.stdout + run.stderr


@pytest.mark.parametrize("ext", ["json", "html", "csv", "pdf"])
def test_authenticated_smoke_keeps_partial_result_without_secret(tmp_path, monkeypatch, capsys, ext):
    interactive(monkeypatch)
    credentials = auth.RequestAuth(ORIGIN, "api-key", SECRET)
    monkeypatch.setattr(cli, "prompt_auth", lambda *_: credentials)
    requests = []

    async def handler(request):
        assert request.headers["X-API-Key"] == SECRET
        requests.append(request)
        if request.url.path == "/interrupt":
            raise asyncio.CancelledError(SECRET)
        return httpx.Response(200, headers={"X-Reflect": SECRET}, json={"echo": SECRET})

    async def engine(*args, **kwargs):
        return await run_smoke(*args, **kwargs, transport=httpx.MockTransport(handler))

    monkeypatch.setattr(cli, "run_smoke", engine)
    destination = tmp_path / f"partial.{ext}"
    args = SimpleNamespace(project=None, url=ORIGIN, auth="api-key", timeout=2, suite=None,
                           group=None, case_id=None, openapi=None, on_failure="continue",
                           case=[("GET", "/health", "200"), ("HEAD", "/interrupt", "200"), ("GET", "/later", "200")],
                           report=destination, report_detail="technical")
    assert cli.smoke_target(args) == 130
    assert [case.outcome for case in args.results[0].cases] == ["passed", "interrupted", "not_run"]
    assert len(requests) == 2 and all("X-API-Key" not in request.headers for request in requests)
    out, err = capsys.readouterr()
    assert SECRET not in repr(args) + out + err
    raw = destination.read_bytes()
    assert SECRET.encode() not in raw
    if ext == "pdf":
        from pypdf import PdfReader

        assert SECRET not in "".join(page.extract_text() for page in PdfReader(destination).pages)
    with pytest.raises(auth.AuthError, match="auth_credential"), credentials.apply(httpx.Request("GET", ORIGIN)):
        pytest.fail("Credential survived the CLI run")


def test_smoke_distinguishes_timeout_and_status_refusal():
    credentials = auth.RequestAuth(ORIGIN, "bearer", SECRET)
    plan = SmokePlan(tuple(SmokeCase("GET", path, 200) for path in ("/slow", "/denied", "/redirect")), 1)

    def reply(request):
        assert request.headers["Authorization"] == f"Bearer {SECRET}"
        if request.url.path == "/slow":
            raise httpx.ReadTimeout(SECRET)
        if request.url.path == "/denied":
            return httpx.Response(401, text=SECRET)
        assert request.url.path == "/redirect"
        return httpx.Response(302, headers={"Location": "https://other.example.invalid/"})

    result = asyncio.run(run_smoke(plan, ORIGIN, transport=httpx.MockTransport(reply), auth=credentials))
    assert [(x.outcome, x.reason, x.observed_status) for x in result.cases] == [
        ("communication_error", "timeout", None), ("failed", None, 401), ("failed", None, 302),
    ]
    assert SECRET not in repr(result)


@pytest.mark.parametrize("command", ["check", "test"])
def test_interruption_at_credential_prompt_never_sends(command, monkeypatch, capsys):
    interactive(monkeypatch)

    def interrupt(_):
        raise KeyboardInterrupt(SECRET)

    monkeypatch.setattr(getpass, "getpass", interrupt)
    monkeypatch.setattr(cli, "get_status", lambda *_: pytest.fail("Check sent"))
    monkeypatch.setattr(cli, "execute_smoke", lambda *_: pytest.fail("Test sent"))
    args = ["trialchimp", command, "--url", str(ORIGIN), "--auth", "bearer"]
    if command == "test":
        args.extend(["--case", "GET", "/health", "200"])
    monkeypatch.setattr(sys, "argv", args)
    assert cli.main() == 130
    out, err = capsys.readouterr()
    assert SECRET not in out + err
    if command == "test":
        assert "Not run" in out


@pytest.mark.parametrize(("stage", "exit_code", "outcomes"), [
    ("open", 1, ("not_run", "not_run", "not_run")),
    ("close", 1, ("passed", "passed", "passed")),
    ("cancel_and_close", 130, ("passed", "interrupted", "not_run")),
])
def test_authenticated_transport_lifecycle(stage, exit_code, outcomes, caplog, capsys):
    logger = logging.getLogger("httpcore.connection")
    caplog.set_level(logging.DEBUG, logger=logger.name)

    class Transport(httpx.AsyncBaseTransport):
        async def __aenter__(self):
            logger.debug("opening %s", SECRET)
            if stage == "open":
                raise RuntimeError(SECRET)
            return self

        async def handle_async_request(self, request):
            assert request.headers["X-API-Key"] == SECRET
            if stage == "cancel_and_close" and request.url.path == "/interrupt":
                raise asyncio.CancelledError(SECRET)
            return httpx.Response(200)

        async def aclose(self):
            logger.error("closing %s", SECRET)
            raise RuntimeError(SECRET)

    plan = SmokePlan(tuple(SmokeCase("GET", path, 200) for path in ("/first", "/interrupt", "/later")), 2)
    result = asyncio.run(run_smoke(plan, ORIGIN, transport=Transport(),
                                   auth=auth.RequestAuth(ORIGIN, "api-key", SECRET)))
    assert tuple(case.outcome for case in result.cases) == outcomes
    reason = "auth_transport_open" if stage == "open" else "auth_transport_close"
    assert result.stop_reason == ("cancelled" if exit_code == 130 else reason)
    assert cli.show_smoke(result) == exit_code
    out, err = capsys.readouterr()
    assert f"[{reason}]" in err
    assert SECRET not in repr(result) + out + err + caplog.text


@pytest.mark.parametrize("stage", ["open", "close"])
def test_authenticated_check_transport_lifecycle(stage, monkeypatch, caplog, capsys):
    logger = logging.getLogger("httpcore.connection")
    caplog.set_level(logging.DEBUG, logger=logger.name)

    class Transport(httpx.BaseTransport):
        def __enter__(self):
            logger.warning("opening %s", SECRET)
            if stage == "open":
                raise RuntimeError(SECRET)
            return self

        def handle_request(self, request):
            assert request.headers["X-API-Key"] == SECRET
            return httpx.Response(200)

        def close(self):
            logger.warning("closing %s", SECRET)
            raise RuntimeError(SECRET)

    monkeypatch.setattr(cli, "get_status", lambda url, timeout, **kwargs: get_status(
        url, timeout, transport=Transport(), **kwargs,
    ))
    credentials = auth.RequestAuth(ORIGIN, "api-key", SECRET)
    with pytest.raises(AuthTransportError) as recorded:
        get_status(ORIGIN, 1, transport=Transport(), auth=credentials)
    error = recorded.value
    assert error.__context__ is None and error.__cause__ is None
    assert cli.check(SimpleNamespace(url=ORIGIN, timeout=1), auth=credentials) == 1
    out, err = capsys.readouterr()
    assert (out.strip() == "HTTP 200 OK") == (stage == "close")
    assert f"[auth_transport_{stage}]" in err
    assert SECRET not in str(error) + out + err + caplog.text


def test_auth_log_scopes_overlap_and_close_out_of_order(caplog):
    transport_log = logging.getLogger("httpcore.http11")
    other_log = logging.getLogger("trialchimp.test")
    caplog.set_level(logging.DEBUG)
    original_disable = logging.root.manager.disable
    first = httpx.Request("GET", ORIGIN)
    second = httpx.Request("GET", ORIGIN)
    credentials = auth.RequestAuth(ORIGIN, "bearer", SECRET)
    first_scope = credentials.apply(first)
    second_scope = credentials.apply(second)
    first_scope.__enter__()
    second_scope.__enter__()
    try:
        other_log.debug("unrelated event")
        first_scope.__exit__(None, None, None)
        transport_log.error("reflected %s", SECRET)
        second_scope.__exit__(None, None, None)
        assert logging.root.manager.disable == original_disable
        transport_log.debug("after both scopes")
    finally:
        second_scope.__exit__(None, None, None)
        if logging.root.manager.disable != original_disable:
            logging.disable(original_disable)
    assert "unrelated event" in caplog.text and "after both scopes" in caplog.text
    assert SECRET not in caplog.text
    assert all("Authorization" not in request.headers for request in (first, second))


def test_cancelled_auth_scope_does_not_suppress_other_tasks(caplog):
    logger = logging.getLogger("httpcore.http11")
    caplog.set_level(logging.DEBUG, logger=logger.name)
    request = httpx.Request("GET", ORIGIN)
    credentials = auth.RequestAuth(ORIGIN, "bearer", SECRET)

    async def exercise():
        started = asyncio.Event()
        release_child = asyncio.Event()
        children = []

        async def inherited_context():
            await release_child.wait()
            logger.debug("after parent cancellation")

        async def authenticated():
            with credentials.apply(request):
                children.append(asyncio.create_task(inherited_context()))
                started.set()
                try:
                    await asyncio.Future()
                finally:
                    logger.warning("cancelled with %s", SECRET)

        task = asyncio.create_task(authenticated())
        await started.wait()
        logger.debug("independent task")
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        release_child.set()
        await children[0]

    asyncio.run(exercise())
    assert "independent task" in caplog.text and "after parent cancellation" in caplog.text
    assert SECRET not in caplog.text
    assert "Authorization" not in request.headers

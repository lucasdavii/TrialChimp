import asyncio
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tarfile
import time
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest

try:
    from docker.credentials.errors import StoreError
    from docker.errors import BuildError, DockerException, NotFound
    from requests.exceptions import ConnectionError as DockerConnectionError

    from trialchimp import cli
    from trialchimp import docker_environment as environment
    from trialchimp.http_client import get_status_and_origin
except ModuleNotFoundError as error:
    if error.name != "docker":
        raise
    pytest.fail('Install the "docker" extra to collect the Docker tests.', pytrace=False)

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "examples" / "demo_api"
DOCKER_E2E = pytest.mark.skipif(
    os.getenv("TRIALCHIMP_DOCKER_E2E") != "1",
    reason="requires an explicit opt-in, a local Linux Docker Engine and the built demo image",
)


@pytest.fixture(scope="module")
def docker_e2e_prerequisites():
    try:
        with closing(environment.local_client(timeout=5)) as client:
            environment.verify_engine_version(client)
            context, proxy_digest = environment.build_context(environment.PROXY_DIR, environment.PROXY_FILES)
            context.close()
            api = environment.local_image(client, environment.IMAGE_TAG, environment.DEMO_DIGEST)
            proxy = environment.local_image(client, "trialchimp-proxy:" + proxy_digest[:16], proxy_digest)
            print(f"Acceptance images: API {api.id}, HAProxy {proxy.id}")
    except environment.DockerEnvironmentError as error:
        pytest.fail(f"Docker E2E prerequisite failed: {error}", pytrace=False)
    except (DockerException, DockerConnectionError):
        pytest.fail("Docker E2E requires access to the local Linux Docker Engine.", pytrace=False)


@pytest.mark.parametrize("version", ["28.0.0", "29.10.2", "28.0.0+vendor.1"])
def test_engine_accepts_stable_supported_versions(version):
    client = Mock()
    client.version.return_value = {"Version": version}
    environment.verify_engine_version(client)


@pytest.mark.parametrize("version", [None, "", 29, "29", "29.0.0-rc.1", "27.5.9", "28.0.0+"])
def test_engine_rejects_old_or_inconclusive_versions_before_creating_resources(monkeypatch, version):
    client = Mock()
    client.version.return_value = {} if version is None else {"Version": version}
    monkeypatch.setattr(environment, "local_client", lambda **options: client)

    expected = "newer is required" if version == "27.5.9" else "Could not verify"
    with pytest.raises(environment.DockerEnvironmentError, match=expected), environment.run_demo(DEMO):
        pytest.fail("An unsupported Engine started a session")
    with pytest.raises(environment.DockerEnvironmentError, match=expected):
        environment.build_demo(DEMO)
    client.info.assert_not_called()
    client.networks.create.assert_not_called()
    client.containers.create.assert_not_called()
    client.images.build.assert_not_called()


@pytest.mark.parametrize(
    ("remaining", "elapsed", "expected_calls", "ready"),
    [(0, 0, 0, False), (0.75, 0.1, 1, True), (0.75, 0.75, 1, True), (0.75, 0.8, 1, False)],
)
def test_readiness_respects_monotonic_deadline(monkeypatch, remaining, elapsed, expected_calls, ready):
    clock = 0.0

    async def probe(client, url, budget):
        nonlocal clock
        assert budget == remaining
        clock += elapsed
        return 200, "api"

    request = AsyncMock(side_effect=probe)
    monkeypatch.setattr(environment, "time", SimpleNamespace(monotonic=lambda: clock))
    monkeypatch.setattr(environment, "readiness_status", request)
    url = httpx.URL("http://127.0.0.1/health")
    if ready:
        asyncio.run(environment.wait_until_ready(url, remaining))
    else:
        with pytest.raises(environment.DockerEnvironmentError, match="within 15 seconds"):
            asyncio.run(environment.wait_until_ready(url, remaining))
    assert request.await_count == expected_calls


def test_readiness_cancels_a_probe_at_its_total_deadline(monkeypatch):
    cancelled = False

    async def stalled_probe(client, url, budget):
        nonlocal cancelled
        try:
            await asyncio.Event().wait()
        finally:
            cancelled = True

    monkeypatch.setattr(environment, "readiness_status", stalled_probe)
    monkeypatch.setattr(environment.httpx, "AsyncClient", Mock(return_value=AsyncMock()))
    url = httpx.URL("http://127.0.0.1/health")
    with pytest.raises(environment.DockerEnvironmentError, match="within 15 seconds"):
        asyncio.run(environment.wait_until_ready(url, time.monotonic() + 0.1))
    assert cancelled


@pytest.mark.parametrize("primary_failure", [False, True])
def test_session_preserves_primary_and_cleanup_diagnostics(monkeypatch, capsys, primary_failure):
    client = Mock()
    cleanup = Mock(side_effect=environment.DockerEnvironmentError("Could not clean up proxy: demo."))
    monkeypatch.setattr(environment, "cleanup", cleanup)

    def run_demo(project):
        with environment.session_lifetime(client, "demo"):
            if primary_failure:
                raise environment.DockerEnvironmentError("Demo startup failed.")
            yield httpx.URL("http://127.0.0.1/health")

    monkeypatch.setattr(environment, "run_demo", contextmanager(run_demo))
    monkeypatch.setattr(cli, "get_status_and_origin", lambda url, timeout: (200, "api"))
    args = SimpleNamespace(command="check", project=DEMO, timeout=30)

    assert cli.run_docker_command(args) == 1
    cleanup.assert_called_once_with(client, "demo")
    expected = "Demo startup failed.\n" if primary_failure else ""
    assert capsys.readouterr().err == expected + "Could not clean up proxy: demo.\n"


@pytest.mark.parametrize(
    "install_root,install_path",
    [
        ("LOCALAPPDATA", "Programs/DockerDesktop/resources/bin"),
        ("ProgramFiles", "Docker/Docker/resources/bin"),
    ],
)
def test_desktop_helper_temporarily_adds_install_directory(
    monkeypatch, tmp_path, install_root, install_path
):
    directory = tmp_path / install_path
    directory.mkdir(parents=True)
    (directory / "docker-credential-desktop.exe").touch()
    monkeypatch.setattr(environment.sys, "platform", "win32")
    monkeypatch.setattr(environment.shutil, "which", lambda name: None)
    monkeypatch.setenv(install_root, str(tmp_path))
    other_root = "ProgramFiles" if install_root == "LOCALAPPDATA" else "LOCALAPPDATA"
    monkeypatch.delenv(other_root, raising=False)
    monkeypatch.setenv("PATH", "existing-path")

    with pytest.raises(StoreError), environment.desktop_helper_path():
        assert os.environ["PATH"].split(os.pathsep) == [str(directory), "existing-path"]
        raise StoreError("synthetic failure")
    assert os.environ["PATH"] == "existing-path"


def test_desktop_helper_preserves_an_existing_helper(monkeypatch):
    monkeypatch.setattr(environment.sys, "platform", "win32")
    monkeypatch.setattr(environment.shutil, "which", lambda name: "configured-helper")
    monkeypatch.setenv("PATH", "existing-path")
    with environment.desktop_helper_path():
        assert os.environ["PATH"] == "existing-path"


@pytest.mark.parametrize(
    ("failure", "message"),
    [
        ("credential", "Docker could not access its configured credential helper."),
        ("nested credential", "Docker could not access its configured credential helper."),
        ("build", "Docker image build failed."),
        ("engine", "Docker operation failed."),
    ],
)
def test_cli_reports_docker_errors_without_traceback_or_raw_details(
    monkeypatch, capsys, failure, message
):
    def build(project):
        if failure == "credential":
            raise StoreError("sensitive credential helper output")
        if failure == "nested credential":
            raise DockerException("sensitive detail") from StoreError("sensitive detail")
        if failure == "build":
            raise BuildError("sensitive build output", build_log=[])
        raise DockerConnectionError("sensitive address")

    monkeypatch.setattr(environment, "build_demo", build)
    monkeypatch.setattr(sys, "argv", ["trialchimp", "build-demo", "--project", str(DEMO)])

    assert cli.main() == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith(message)
    assert "Traceback" not in captured.err
    assert "sensitive" not in captured.err


def test_trusted_context_contains_only_demo_files(tmp_path):
    for name in environment.DEMO_FILES:
        shutil.copyfile(DEMO / name, tmp_path / name)
    (tmp_path / "unrelated.txt").write_text("not in the build context")

    with environment.trusted_context(tmp_path) as context, tarfile.open(fileobj=context) as archive:
        assert archive.getnames() == list(environment.DEMO_FILES)

    (tmp_path / "app.py").write_text("unexpected source")
    with pytest.raises(environment.DockerEnvironmentError, match="trusted demo"):
        environment.trusted_context(tmp_path)


@pytest.mark.parametrize("bindings", [None, [], [{"HostIp": "0.0.0.0", "HostPort": "54321"}]])
def test_rejects_missing_or_non_loopback_port(bindings):
    network = SimpleNamespace(name="demo", id="net-id")
    container = SimpleNamespace(attrs={
        "NetworkSettings": {
            "Networks": {"demo": {"NetworkID": "net-id"}},
            "Ports": {environment.PORT: bindings},
        }
    })
    with pytest.raises(environment.DockerEnvironmentError, match="loopback port"):
        environment.loopback_url(container, network)


def test_cleanup_removes_only_owned_resources():
    client = Mock()
    client.containers.get.return_value.attrs = {"Config": {"Labels": {environment.RUN_LABEL: "demo"}}}
    client.networks.get.return_value.attrs = {"Labels": {environment.RUN_LABEL: "other"}}

    with pytest.raises(environment.DockerEnvironmentError, match="front, back: demo"):
        environment.cleanup(client, "demo")

    assert client.containers.get.return_value.remove.call_count == 2
    client.networks.get.return_value.remove.assert_not_called()


def test_cleanup_removes_container_before_its_network():
    client = Mock()
    container = client.containers.get.return_value
    network = client.networks.get.return_value
    container.attrs = {"Config": {"Labels": {environment.RUN_LABEL: "demo"}}}
    network.attrs = {"Labels": {environment.RUN_LABEL: "demo"}}

    environment.cleanup(client, "demo")

    operations = [call[0] for call in client.mock_calls]
    assert operations == [
        "containers.get", "containers.get().remove",
        "containers.get", "containers.get().remove",
        "networks.get", "networks.get().remove",
        "networks.get", "networks.get().remove",
    ]


def test_cleanup_attempts_later_resources_after_docker_transport_failure():
    client = Mock()
    client.containers.get.side_effect = [DockerConnectionError("unavailable"), NotFound("missing")]
    client.networks.get.side_effect = [NotFound("missing"), NotFound("missing")]
    with pytest.raises(environment.DockerEnvironmentError, match="proxy: demo"):
        environment.cleanup(client, "demo")
    assert client.networks.get.call_count == 2


@pytest.mark.parametrize(
    ("origin", "message"),
    [
        ("proxy", "Demo proxy returned HTTP 504 Gateway Timeout."),
        (None, "HTTP 504 Gateway Timeout from an undetermined origin."),
    ],
)
def test_cli_docker_check_distinguishes_proxy_and_undetermined_errors(monkeypatch, capsys, origin, message):
    monkeypatch.setattr(cli, "get_status_and_origin", lambda url, timeout: (504, origin))
    args = SimpleNamespace(url=httpx.URL("http://127.0.0.1:8000/health"), timeout=30)
    assert cli.check(args, proxied=True) == 1
    assert capsys.readouterr() == ("", message + "\n")


@pytest.mark.parametrize(("command", "message"), [
    ("check", "Connection to the demo proxy failed."),
    ("scan", "OpenAPI request failed."),
])
@pytest.mark.parametrize("compact", [False, True])
def test_cli_docker_proxy_connection_failure_is_sanitized(monkeypatch, capsys, command, message, compact):
    def fail_connection(url, timeout):
        assert timeout == 5
        raise httpx.ConnectError(f"Failed to contact {url}")

    async def fail_fetch(url, timeout, *, proxied):
        assert proxied is True
        fail_connection(url, timeout)

    monkeypatch.setattr(cli, "get_status_and_origin", fail_connection)
    monkeypatch.setattr(cli, "fetch_openapi", fail_fetch)
    args = SimpleNamespace(
        url=httpx.URL("http://127.0.0.1:8000/?token=private-value"), timeout=5, compact=compact,
    )
    assert getattr(cli, command)(args, proxied=True) == 1
    hint = "" if compact else " Verify that the demo proxy is running and reachable."
    assert capsys.readouterr() == ("", f"{message}{hint}\n")


def resources(client):
    label = {"label": environment.RUN_LABEL}
    return (
        {container.id for container in client.containers.list(all=True, filters=label)},
        {network.id for network in client.networks.list(filters=label)},
    )


def test_post_session_is_bound_single_use_and_revoked():
    url = httpx.URL("http://127.0.0.1:8080/health")
    origin = url.copy_with(path="/")
    assert environment.claim_post_session(origin) is None
    with environment._post_session(url):
        assert environment.claim_post_session(origin.copy_with(port=8081)) is None
        lease = environment.claim_post_session(origin)
        assert lease.active
        assert environment.claim_post_session(origin) is None
    assert not lease.active
    assert environment.claim_post_session(origin) is None


def test_post_session_cannot_bypass_confirmation_or_swap_transport():
    from trialchimp.smoke import PlanError, run_smoke
    from trialchimp.suite import suite_plan

    root = ROOT / "examples"
    _, plan, selected = suite_plan((root / "suites/registrations.json").read_bytes(), 5,
                                   (root / "contracts/registrations.json").read_bytes(), [], ["create"])
    origin = httpx.URL("http://127.0.0.1:8080/")

    def unexpected(_):
        pytest.fail("POST reached a caller-supplied transport")

    with environment._post_session(origin):
        for kwargs in ({}, {"confirmation": "RUN", "transport": httpx.MockTransport(unexpected)}):
            with pytest.raises(PlanError, match="requires RUN"):
                asyncio.run(run_smoke(plan, origin, proxied=True, selected=selected, **kwargs))
        assert environment.claim_post_session(origin) is not None


@pytest.mark.docker_e2e
@DOCKER_E2E
@pytest.mark.usefixtures("docker_e2e_prerequisites")
def test_registration_suite_is_ordered_and_disposable(monkeypatch, capsys, tmp_path):
    contract = ROOT / "examples/contracts/registrations.json"
    suite = ROOT / "examples/suites/registrations.json"
    args = ["trialchimp", "test", "--project", str(DEMO), "--openapi", str(contract)]
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _: "RUN")
    with closing(environment.local_client(timeout=5)) as client:
        before = resources(client)
        for _ in range(2):
            monkeypatch.setattr(sys, "argv", [*args, "--suite", str(suite), "--group", "registration"])
            assert cli.main() == 0
            output = capsys.readouterr().out
            assert "May modify demo data" in output and "demo-user" not in output
            assert [line.split()[1] for line in output.splitlines() if line.startswith("Case ")] == [
                "create", "duplicate", "missing", "invalid",
            ]
            assert resources(client) == before
        incorrect = json.loads(suite.read_text(encoding="utf-8"))
        incorrect["groups"][0]["cases"][0]["expect"]["status"] = 409
        edited = tmp_path / "failed.json"
        edited.write_text(json.dumps(incorrect), encoding="utf-8")
        monkeypatch.setattr(sys, "argv", [*args, "--suite", str(edited), "--case-id", "create"])
        assert cli.main() == 1
        assert "Observed HTTP 201" in capsys.readouterr().out
        assert resources(client) == before


@pytest.mark.docker_e2e
@DOCKER_E2E
@pytest.mark.usefixtures("docker_e2e_prerequisites")
def test_docker_interrupt_at_failure_menu_keeps_partials_and_cleans_up(monkeypatch, capsys, tmp_path):
    contract = ROOT / "examples/contracts/registrations.json"
    cases = json.loads((ROOT / "examples/suites/registrations.json").read_bytes())
    cases["groups"][0]["cases"][1]["expect"]["status"] = 201
    suite = tmp_path / "interrupt.json"
    suite.write_text(json.dumps(cases))
    report_path = tmp_path / "partial.json"
    args = ["trialchimp", "test", "--project", str(DEMO), "--openapi", str(contract),
            "--suite", str(suite), "--group", "registration", "--report", str(report_path)]
    monkeypatch.setattr(sys, "argv", args)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _: "RUN")

    async def interrupt(*_):
        signal.raise_signal(signal.SIGINT)
        await asyncio.sleep(0)

    monkeypatch.setattr(cli, "failure_decision", interrupt)
    with closing(environment.local_client(timeout=5)) as client:
        before = resources(client)
        assert cli.main() == 130
        assert resources(client) == before
    output = capsys.readouterr().out
    assert "Case create POST: Passed" in output and "Case duplicate POST: Failed" in output
    assert "Case missing POST: Not run" in output and "Execution interrupted" in output
    report = json.loads(report_path.read_bytes())
    assert report["run"]["exit_code"] == 130 and report["run"]["stop_reason"] == "cancelled"
    assert report["counts"]["passed"] == report["counts"]["failed"] == 1
    assert report["counts"]["not_run"] == 2
    assert "demo-user" not in report_path.read_text(encoding="utf-8")


def session_containers(client, url):
    candidates = client.containers.list(filters={"label": environment.RUN_LABEL})
    proxy = next(
        item for item in candidates
        if any(
            binding["HostPort"] == str(url.port)
            for binding in item.attrs["NetworkSettings"]["Ports"].get(environment.PORT, [])
        )
    )
    return client.containers.get(proxy.labels[environment.RUN_LABEL] + "-api"), proxy


def raw_request(url, request):
    with socket.create_connection((url.host, url.port), timeout=2) as connection:
        connection.settimeout(2)
        connection.sendall(request)
        with connection.makefile("rb") as response:
            return response.readline()


@pytest.mark.docker_e2e
@DOCKER_E2E
@pytest.mark.usefixtures("docker_e2e_prerequisites")
@pytest.mark.parametrize(("command", "expected"), [("check", "HTTP 200"), ("scan", 'GET "/health"')])
def test_docker_cli_check_and_cleanup(command, expected):
    with closing(environment.local_client(timeout=5)) as client:
        before = resources(client)
        result = subprocess.run(
            [sys.executable, "-m", "trialchimp", command, "--compact", "--project", str(DEMO)],
            check=False, capture_output=True, text=True, cwd=ROOT, timeout=45,
        )
        assert resources(client) == before
    assert result.returncode == 0, result.stderr
    if command == "check":
        assert result.stdout == expected + "\n"
    else:
        assert expected in result.stdout.splitlines()
        assert '  path "item_id" (required)' in result.stdout.splitlines()
    assert result.stderr == ""


@pytest.mark.docker_e2e
@DOCKER_E2E
@pytest.mark.usefixtures("docker_e2e_prerequisites")
def test_docker_smoke_checks_api_origin_and_cleans_up():
    with closing(environment.local_client(timeout=5)) as client:
        before = resources(client)
        result = subprocess.run(
            [sys.executable, "-m", "trialchimp", "test", "--project", str(DEMO),
             "--case", "GET", "/health", "200", "--case", "HEAD", "/openapi.json", "200"],
            cwd=ROOT, capture_output=True, text=True, timeout=60, check=False,
        )
        assert result.returncode == 0, result.stderr
        assert "Case 1 GET: Passed. Expected HTTP 200. Observed HTTP 200 OK." in result.stdout
        assert "Case 2 HEAD: Passed. Expected HTTP 200. Observed HTTP 200 OK." in result.stdout
        assert resources(client) == before


@pytest.mark.docker_e2e
@DOCKER_E2E
@pytest.mark.usefixtures("docker_e2e_prerequisites")
def test_docker_health_contract_and_cleanup():
    with closing(environment.local_client(timeout=5)) as client:
        before = resources(client)
        result = subprocess.run(
            [sys.executable, "-m", "trialchimp", "test", "--project", str(DEMO),
             "--openapi", "examples/contracts/health.json", "--case", "GET", "/health", "200"],
            cwd=ROOT, capture_output=True, text=True, timeout=60, check=False,
        )
        assert resources(client) == before
        assert result.returncode == 0, result.stderr
        assert "Case 1 GET: Passed." in result.stdout


@pytest.mark.docker_e2e
@DOCKER_E2E
@pytest.mark.usefixtures("docker_e2e_prerequisites")
def test_docker_scan_cleans_up_after_document_error(monkeypatch, capsys):
    fetch = cli.fetch_openapi

    async def fetch_missing_document(url, timeout, *, proxied):
        assert proxied and url.path == "/openapi.json"
        return await fetch(url.copy_with(path="/missing"), timeout, proxied=proxied)

    monkeypatch.setattr(cli, "fetch_openapi", fetch_missing_document)
    args = SimpleNamespace(command="scan", project=DEMO, timeout=30)
    with closing(environment.local_client(timeout=5)) as client:
        before = resources(client)
        assert cli.run_docker_command(args) == 1
        assert resources(client) == before
    assert capsys.readouterr() == ("", "OpenAPI request returned HTTP 404 Not Found.\n")


@pytest.mark.docker_e2e
@DOCKER_E2E
@pytest.mark.usefixtures("docker_e2e_prerequisites")
def test_docker_http_fidelity_timeout_and_unavailable_services():
    with (
        closing(environment.local_client(timeout=5)) as docker_client,
        httpx.Client(trust_env=False, timeout=10) as client,
    ):
        before = resources(docker_client)
        with environment.run_demo(DEMO) as url:
            api, proxy = session_containers(docker_client, url)
            assert api.attrs["NetworkSettings"]["Ports"].get("8000/tcp") in ([], None)
            assert len(api.attrs["NetworkSettings"]["Networks"]) == 1
            assert len(proxy.attrs["NetworkSettings"]["Networks"]) == 2
            assert proxy.attrs["NetworkSettings"]["Ports"] == {
                environment.PORT: [{"HostIp": "127.0.0.1", "HostPort": str(url.port)}]
            }
            addresses = {
                info[4][0] for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
                if not info[4][0].startswith("127.")
            }
            assert addresses, "A non-loopback host address is required to test port exposure"
            with socket.create_connection((url.host, url.port), timeout=2):
                pass
            for address in addresses:
                with pytest.raises(OSError), socket.create_connection((address, url.port), timeout=1):
                    pytest.fail(f"The proxy TCP port accepted a connection via {address}")
            front = next(
                data["IPAddress"]
                for name, data in proxy.attrs["NetworkSettings"]["Networks"].items()
                if name.endswith("-front")
            )
            proxy_metrics = environment.verify_proxy_runtime(proxy, front)
            version = proxy.exec_run(["haproxy", "-v"], user=environment.USER)
            assert version.exit_code == 0
            version_line = version.output.decode().splitlines()[0]
            product, label, build, *_ = version_line.split()
            assert (product, label, build.split("-", 1)[0]) == ("HAProxy", "version", "3.2.31")
            print(
                f"{version_line}\n"
                f"Host loopback confirmed; {len(addresses)} non-loopback address(es) refused; "
                f"proxy CPU={proxy_metrics['cpu.max']}, memory={proxy_metrics['memory.max']}, "
                f"PIDs={proxy_metrics['pids.max']}, forwarding={proxy_metrics['forwarding']}."
            )
            response = client.get(url)
            assert response.status_code == 200 and response.headers.get_list("X-TrialChimp-Origin") == ["api"]
            for path, status in (("/health/", 307), ("/missing", 404), ("/errors/500", 500)):
                response = client.get(url.copy_with(path=path), follow_redirects=False)
                assert response.status_code == status
                assert response.headers.get_list("X-TrialChimp-Origin") == ["api"]
            response = client.post(
                url.copy_with(path="/echo/42"), params={"details": "a & b"},
                json={"message": "controlled payload"}, headers={"X-Demo-Header": "sample"},
            )
            assert response.status_code == 200
            assert response.headers["X-Demo-Reply"] == "echo"
            assert response.headers.get_list("X-TrialChimp-Origin") == ["api"]
            assert response.json() == {
                "id": 42, "details": "a & b", "body": {"message": "controlled payload"},
                "header": "sample",
            }
            for request in (
                b"CONNECT localhost:9 HTTP/1.1\r\nHost: localhost:9\r\n\r\n",
                b"GET http://localhost:9/ HTTP/1.1\r\nHost: localhost:9\r\n\r\n",
                (
                    b"GET /health HTTP/1.1\r\nHost: localhost\r\n"
                    b"Connection: Upgrade\r\nUpgrade: websocket\r\n\r\n"
                ),
            ):
                assert b" 400 " in raw_request(url, request)
            response = client.get(url.copy_with(path="/slow"))
            assert response.status_code == 504
            assert response.headers["X-TrialChimp-Origin"] == "proxy"
            api.stop(timeout=0)
            response = client.get(url)
            assert response.status_code == 503
            assert response.headers["X-TrialChimp-Origin"] == "proxy"
            proxy.stop(timeout=0)
            with pytest.raises(httpx.RequestError):
                client.get(url)
        assert resources(docker_client) == before


@pytest.mark.docker_e2e
@DOCKER_E2E
@pytest.mark.usefixtures("docker_e2e_prerequisites")
def test_docker_isolates_concurrent_sessions_and_cleans_up_on_interrupt():
    with closing(environment.local_client(timeout=5)) as client:
        before = resources(client)
        with environment.run_demo(DEMO) as first:
            api, proxy = session_containers(client, first)
            proxy.reload()
            back = next(iter(api.attrs["NetworkSettings"]["Networks"]))
            backend_ip = proxy.attrs["NetworkSettings"]["Networks"][back]["IPAddress"]
            with socket.socket() as host_canary:
                host_canary.bind(("127.0.0.1", 0))
                host_canary.listen()
                host_canary.settimeout(2)
                canary_port = str(host_canary.getsockname()[1])
                control = proxy.exec_run(
                    ["sh", "-ec", """
address=$(getent ahostsv4 host.docker.internal | awk 'NR == 1 { print $1 }')
test -n "$address" || exit 2
timeout 2 bash -c 'exec 3<>"/dev/tcp/$1/$2"' -- "$address" "$1" || exit 3
printf '%s\n' "$address"
""", "host-canary", canary_port],
                    user=environment.USER,
                    environment={"RES_OPTIONS": "attempts:1 timeout:1"},
                )
                assert control.exit_code == 0, (
                    "Positive host control failed to resolve DNS" if control.exit_code == 2
                    else "Positive host control failed to connect over TCP"
                )
                canary_address = control.output.decode().strip()
                connection, _ = host_canary.accept()
                connection.close()
                result = api.exec_run(
                    ["python", "-c", """
import errno
import socket
import sys

for target, port, allowed in (
    (sys.argv[1], 8080, {errno.ECONNREFUSED, errno.ETIMEDOUT}),
    ("192.0.2.1", 9, {errno.ENETUNREACH}),
    (sys.argv[2], int(sys.argv[3]), {errno.ENETUNREACH, errno.EHOSTUNREACH, errno.ETIMEDOUT}),
):
    with socket.socket() as connection:
        connection.settimeout(1)
        assert connection.connect_ex((target, port)) in allowed
""", backend_ip, canary_address, canary_port],
                    user=environment.USER,
                )
            assert result.exit_code == 0, result.output
            with (
                pytest.raises(KeyboardInterrupt),
                cli.termination_signals(),
                environment.run_demo(DEMO) as second,
            ):
                other_api, other_proxy = session_containers(client, second)
                assert first.port != second.port
                assert set(api.attrs["NetworkSettings"]["Networks"]).isdisjoint(
                    other_api.attrs["NetworkSettings"]["Networks"]
                )
                assert get_status_and_origin(second, 2) == (200, "api")
                signal.raise_signal(signal.SIGTERM)
            for resource in (other_api, other_proxy):
                with pytest.raises(NotFound):
                    client.containers.get(resource.id)
            assert get_status_and_origin(first, 2) == (200, "api")
        assert resources(client) == before


@pytest.mark.docker_e2e
@DOCKER_E2E
@pytest.mark.usefixtures("docker_e2e_prerequisites")
def test_docker_watchdogs_expire_and_cleanup():
    with closing(environment.local_client(timeout=5)) as client:
        before = resources(client)
        with environment.run_demo(DEMO) as url:
            api, proxy = session_containers(client, url)
            deadline = time.monotonic() + environment.RUN_SECONDS + 10
            while True:
                for item in (api, proxy):
                    item.reload()
                if all(not item.attrs["State"]["Running"] for item in (api, proxy)):
                    break
                assert time.monotonic() < deadline, "Watchdog did not stop both containers"
                time.sleep(1)
            for item in (api, proxy):
                state = item.attrs["State"]
                elapsed = (
                    datetime.fromisoformat(state["FinishedAt"]) - datetime.fromisoformat(state["StartedAt"])
                ).total_seconds()
                print(f"{item.name.rsplit('-', 1)[-1]} watchdog: {elapsed:.3f}s, exit {state['ExitCode']}")
                assert environment.RUN_SECONDS - 1 <= elapsed <= environment.RUN_SECONDS + 2
                assert state["ExitCode"] == 137 and not state["OOMKilled"]
        assert resources(client) == before


@pytest.mark.docker_e2e
@DOCKER_E2E
@pytest.mark.usefixtures("docker_e2e_prerequisites")
def test_docker_startup_timeout_cleans_up_both_services(monkeypatch):
    get_status = environment.readiness_status

    async def probe_slow_endpoint(client, url, budget):
        return await get_status(client, url.copy_with(path="/slow"), budget)

    monkeypatch.setattr(environment, "readiness_status", probe_slow_endpoint)
    with closing(environment.local_client(timeout=5)) as client:
        before = resources(client)
        started = time.monotonic()
        with (
            pytest.raises(environment.DockerEnvironmentError, match="within 15 seconds"),
            environment.run_demo(DEMO),
        ):
            pytest.fail("The environment must remain unavailable during startup timeout")
        assert 14 <= time.monotonic() - started < 40
        assert resources(client) == before


@pytest.mark.docker_e2e
@DOCKER_E2E
@pytest.mark.usefixtures("docker_e2e_prerequisites")
def test_docker_runtime_protections_and_cleanup_on_failure(monkeypatch):
    verify_runtime = environment.verify_runtime

    def fail_after_runtime_verification(container):
        measured = verify_runtime(container)
        print(f"Container runtime protections: {measured}")
        container.reload()
        print(f"Container port bindings: {container.attrs['NetworkSettings']['Ports']}")
        result = container.exec_run(
            ["python", "-c", """
import time
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener

opener = build_opener(ProxyHandler({}))
deadline = time.monotonic() + 3
while True:
    try:
        with opener.open("http://127.0.0.1:8000/health", timeout=1) as response:
            print(response.status, response.read().decode())
        break
    except URLError:
        if time.monotonic() >= deadline:
            raise
        time.sleep(0.1)
"""],
            user=environment.USER,
        )
        assert result.exit_code == 0, result.output
        assert result.output.strip() == b'200 {"status":"ok"}'
        print(f"Health from inside container: {result.output.decode().strip()}")
        locked = [
            line.split(" ", 1)[0] for line in (DEMO / "requirements.lock").read_text().splitlines()
            if line and not line.startswith(("#", " "))
        ]
        result = container.exec_run(
            ["python", "-c", """
import json
import sys
from importlib.metadata import version
print(json.dumps({name: version(name) for name in sys.argv[1:] + ["pip"]}))
""", *(pin.split("==")[0] for pin in locked)],
            user=environment.USER,
        )
        assert result.exit_code == 0, result.output
        installed = json.loads(result.output)
        assert all(installed[name] == expected for name, expected in (pin.split("==") for pin in locked))
        print(f"Acceptance API versions: {installed}")
        raise environment.DockerEnvironmentError("Injected failure after runtime verification.")

    monkeypatch.setattr(environment, "verify_runtime", fail_after_runtime_verification)
    with closing(environment.local_client(timeout=5)) as client:
        before = resources(client)
        try:
            with (
                pytest.raises(environment.DockerEnvironmentError, match="Injected failure"),
                environment.run_demo(DEMO),
            ):
                pytest.fail("An environment must not be returned after a failed protection check")
        finally:
            assert resources(client) == before

import re
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def demo_url(tmp_path_factory):
    output_path = tmp_path_factory.mktemp("demo-api") / "uvicorn.log"
    with output_path.open("w", encoding="utf-8") as output:
        server = subprocess.Popen(
            [
                sys.executable, "-m", "uvicorn", "--app-dir", "examples/demo_api",
                "app:app", "--host", "127.0.0.1", "--port", "0", "--no-access-log",
            ],
            cwd=ROOT,
            stdout=output,
            stderr=subprocess.STDOUT,
        )
        try:
            deadline = time.monotonic() + 15
            while server.poll() is None and time.monotonic() < deadline:
                log = output_path.read_text(encoding="utf-8")
                match = re.search(r"Uvicorn running on http://127\.0\.0\.1:(\d+)", log)
                if match:
                    yield f"http://127.0.0.1:{match[1]}"
                    return
                time.sleep(0.05)
            pytest.fail(f"Demo API did not start:\n{output_path.read_text(encoding='utf-8')}")
        finally:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=5)


def run_cli(*args):
    return subprocess.run(
        [sys.executable, "-m", "trialchimp", *args],
        check=False,
        capture_output=True,
        text=True,
        timeout=10,
        cwd=ROOT,
    )


def test_cli_version():
    result = run_cli("--version")
    assert result.returncode == 0
    assert "TrialChimp" in result.stdout
    assert result.stderr == ""


@pytest.mark.parametrize(
    ("path", "status", "exit_code"),
    [
        ("/health?token=private-value", 200, 0),
        ("/health/", 307, 1),
        ("/missing", 404, 1),
        ("/items/invalid", 422, 1),
    ],
)
def test_check_against_demo_api(demo_url, path, status, exit_code):
    result = run_cli("check", "--url", f"{demo_url}{path}")
    assert result.returncode == exit_code
    assert result.stdout == f"HTTP {status}\n"
    assert result.stderr == ""


def test_demo_item_endpoint(demo_url):
    response = httpx.get(
        f"{demo_url}/items/42?include_details=true", trust_env=False, timeout=5
    )
    assert response.json() == {"id": 42, "details": "Demo item"}


def test_check_connection_failure():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        result = run_cli("check", "--url", f"http://127.0.0.1:{port}", "--timeout", "5")
    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr == "Connection failed.\n"


def test_check_timeout():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        result = run_cli("check", "--url", f"http://127.0.0.1:{port}", "--timeout", "1")
    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr == "Request timed out.\n"


@pytest.mark.parametrize("command", ["check", "scan"])
@pytest.mark.parametrize("timeout", ["0", "-1", "1.5", "abc"])
def test_cli_invalid_timeout(command, timeout):
    result = run_cli(command, "--url", "http://localhost", "--timeout", timeout)
    assert result.returncode == 2
    assert result.stdout == ""
    assert "timeout must be a positive integer" in result.stderr


@pytest.mark.parametrize("command", ["check", "scan"])
def test_cli_invalid_url_does_not_echo_credentials(command):
    result = run_cli(command, "--url", "http://user:private-value@localhost/health")
    assert result.returncode == 2
    assert result.stdout == ""
    assert "expected a valid HTTP or HTTPS URL" in result.stderr
    assert "private-value" not in result.stderr


@pytest.mark.parametrize(
    ("args", "diagnostic"),
    [
        (["check", "--url", "http://localhost", "--unknown=TOKEN"], "unrecognized or extra arguments"),
        (["check", "--url", "http://localhost", "https://example.test/?token=TOKEN"], "unrecognized or extra arguments"),
        (["check", "--url", "http://user:TOKEN@localhost"], "expected a valid HTTP or HTTPS URL"),
        (["check", "--url", "http://localhost", "--timeout", "TOKEN"], "timeout must be a positive integer"),
        (["https://example.test/?token=TOKEN"], "invalid command"),
    ],
)
def test_cli_does_not_echo_sensitive_values_in_argument_errors(args, diagnostic):
    result = run_cli(*args)
    assert result.returncode == 2
    assert not result.stdout
    assert diagnostic in result.stderr
    assert "TOKEN" not in result.stderr


def test_cli_missing_url():
    result = run_cli("check")
    assert result.returncode == 2
    assert "one of the arguments --url --project is required" in result.stderr
    assert result.stdout == ""


def test_scan_still_simulates_discovery_without_exposing_url():
    result = run_cli("scan", "--url", "http://localhost/?token=private-value")
    assert result.returncode == 0
    assert "Endpoint discovery is simulated." in result.stdout
    assert "Timeout: 30s" in result.stdout
    assert "private-value" not in result.stdout
    assert result.stderr == ""

import csv
import re
import socket
import subprocess
import sys
import time
from importlib.metadata import version
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.http_integration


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
    assert result.stdout == f"TrialChimp {version('trialchimp')}\n"
    assert result.stderr == ""


def test_registration_contract_matches_live_demo(demo_url):
    import json

    contract = json.loads((ROOT / "examples/contracts/registrations.json").read_bytes())
    with httpx.Client(trust_env=False) as client:
        document = client.get(demo_url + "/openapi.json").raise_for_status().json()
    assert document["paths"]["/registrations"] == contract["paths"]["/registrations"]


def test_reports_follow_real_fail_fast_results(demo_url, tmp_path):
    import json

    cases = ("--case", "GET", "/health", "201", "--case", "GET", "/health", "200")
    args = ("test", "--url", demo_url, "--on-failure", "fail-fast", *cases)
    no_report = run_cli(*args)
    assert no_report.returncode == 1 and not list(tmp_path.iterdir())
    path = tmp_path / "result.json"
    first = run_cli(*args, "--report", str(path), "--report-detail", "technical")
    assert first.returncode == 1 and "Report saved." in first.stdout
    data = json.loads(path.read_bytes())
    assert data["counts"]["failed"] == data["counts"]["not_run"] == 1
    assert data["cases"][0]["observed_http"] == 200 and data["cases"][1]["reason"] == "fail_fast"
    assert data["cases"][0]["reason"] == "status_mismatch"
    html = tmp_path / "result.html"
    second = run_cli(*args, "--report", str(html))
    assert second.returncode == 1 and "Report saved." in second.stdout
    assert "Stopped by fail-fast." in html.read_text(encoding="utf-8")
    assert demo_url not in path.read_text(encoding="utf-8") + html.read_text(encoding="utf-8")


@pytest.mark.parametrize("detail", ["summary", "technical"])
def test_csv_export_preserves_real_partial_results_and_existing_file(demo_url, tmp_path, detail):
    path = tmp_path / "partial.csv"
    args = ("test", "--url", demo_url, "--on-failure", "fail-fast", "--case", "GET", "/health", "200",
            "--case", "GET", "/health", "201", "--case", "GET", "/health", "200",
            "--report", str(path), "--report-detail", detail)
    result = run_cli(*args)
    assert result.returncode == 1 and result.stderr == "" and "Report saved." in result.stdout
    first = path.read_bytes()
    with path.open(encoding="utf-8-sig", newline="") as stream:
        run, passed, failed, pending = csv.DictReader(stream)
    assert (run["planned"], run["executed"], run["stop_reason"]) == ("3", "2", "fail_fast")
    assert (passed["outcome"], passed["observed_http"]) == ("passed", "200")
    assert (failed["outcome"], failed["expected_http"], failed["observed_http"]) == ("failed", "201", "200")
    assert (pending["outcome"], pending["observed_http"], pending["reason"]) == ("not_run", "", "fail_fast")
    assert demo_url.encode() not in first and b"/health" not in first
    collision = run_cli("test", "--url", demo_url, "--case", "GET", "/health", "200", "--report", str(path))
    assert collision.returncode == 0 and "[report_exists]" in collision.stderr
    assert path.read_bytes() == first and list(tmp_path.iterdir()) == [path]


def test_pdf_export_preserves_live_fail_fast_results(demo_url, tmp_path):
    from pypdf import PdfReader

    path = tmp_path / "partial.pdf"
    result = run_cli("test", "--url", demo_url, "--on-failure", "fail-fast",
                     "--case", "GET", "/health", "201", "--case", "GET", "/health", "200",
                     "--report", str(path), "--report-detail", "technical")
    assert result.returncode == 1 and result.stderr == "" and "Report saved." in result.stdout
    text = " ".join(" ".join(page.extract_text().split()) for page in PdfReader(path, strict=True).pages)
    assert "Planned: 2" in text and "Executed: 1" in text and "Exit code: 1" in text
    assert "GET Failed 201 Created 200 OK" in text and "GET Not run 200 OK Not sent" in text
    assert "Compare 200 OK with 201 Created" in text
    assert demo_url not in text and "/health" not in text


@pytest.mark.parametrize(("mode", "second"), [("continue", "Passed"), ("fail-fast", "Not run")])
def test_read_only_suite_automation_without_input(demo_url, tmp_path, mode, second):
    import json

    path = tmp_path / "automation.json"
    cases = [{"id": name, "request": {"method": "GET", "path": "/health"}, "expect": {"status": status}}
             for name, status in (("first", 201), ("second", 200))]
    path.write_text(json.dumps({"schema_version": 1, "suite_id": "test-suite",
                                "groups": [{"id": "all", "cases": cases}]}))
    result = run_cli("test", "--url", demo_url, "--suite", str(path), "--group", "all", "--on-failure", mode)
    assert result.returncode == 1
    assert f"Case second GET: {second}" in result.stdout
    assert "confirm" not in result.stdout and "Details" not in result.stdout


def test_suite_template_confirmed_against_demo(demo_url, tmp_path, monkeypatch, capsys):
    from trialchimp import cli

    path = tmp_path / "suite.json"
    assert run_cli("suite", "init", "--output", str(path)).returncode == 0
    monkeypatch.setattr(sys, "argv", ["trialchimp", "test", "--url", demo_url, "--suite", str(path),
                                      "--group", "smoke"])
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)

    def confirm(prompt):
        assert "health-is-ok" in capsys.readouterr().out
        path.write_text("{}")
        return "RUN"

    monkeypatch.setattr("builtins.input", confirm)
    assert cli.main() == 0
    assert "Case health-is-ok GET: Passed." in capsys.readouterr().out


def test_suggestion_export_reused_with_confirmation(demo_url, tmp_path, monkeypatch, capsys):
    from trialchimp import cli

    suite = tmp_path / "suggested.json"
    spec = "examples/contracts/health.json"
    result = run_cli("suite", "suggest", "--openapi", spec, "--case-id", "case-1", "--output", str(suite))
    assert result.returncode == 0 and "No requests were sent" in result.stdout
    args = ["trialchimp", "test", "--url", demo_url, "--suite", str(suite),
            "--group", "suggested", "--openapi", spec]
    monkeypatch.setattr(sys, "argv", args)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _: "no")
    assert cli.main() == 130
    monkeypatch.setattr("builtins.input", lambda _: "RUN")
    assert cli.main() == 0
    assert "Case case-1 GET: Passed." in capsys.readouterr().out


def test_cli_contract_against_local_demo(demo_url, tmp_path):
    document = tmp_path / "openapi.json"
    with httpx.Client(trust_env=False) as client:
        document.write_bytes(client.get(demo_url + "/openapi.json").content)
    args = ("test", "--url", demo_url, "--openapi", str(document), "--case", "GET", "/health", "200")
    result = run_cli(*args)
    assert result.returncode == 0, result.stderr
    assert "Case 1 GET: Passed." in result.stdout
    result = run_cli(*args, "--case", "GET", "/items/1", "200")
    assert result.returncode == 2
    assert "Case 2 [contract_feature] (anyOf)" in result.stderr
    assert "No cases were sent." in result.stderr
    assert result.stdout == ""


def test_cli_without_arguments_shows_onboarding_with_existing_exit_code():
    result = run_cli()
    assert result.returncode == 2
    assert result.stdout == ""
    assert result.stderr == (
        f"TrialChimp v{version('trialchimp')}\n"
        "API Testing & Reliability Toolkit\n\n"
        "New to TrialChimp?\n"
        "Read the README or use --help to get started.\n\n"
        "Documentation:\nhttps://github.com/lucasdavii/TrialChimp\n"
    )


def test_cli_help_links_to_documentation():
    result = run_cli("--help")
    assert result.returncode == 0
    assert "Documentation: https://github.com/lucasdavii/TrialChimp" in result.stdout
    assert "New to TrialChimp?" not in result.stdout
    assert result.stderr == ""


def test_smoke_cli_reports_expected_and_observed_status(demo_url):
    result = run_cli(
        "test", "--url", demo_url, "--case", "GET", "/health", "200",
        "--case", "HEAD", "/openapi.json", "404",
    )
    assert result.returncode == 1
    assert "Case 1 GET: Passed. Expected HTTP 200. Observed HTTP 200 OK." in result.stdout
    assert "Case 2 HEAD: Failed. Expected HTTP 404. Observed HTTP 200 OK." in result.stdout
    assert "Summary: 1 passed, 1 failed, 0 communication failure, 0 not run." in result.stdout
    assert demo_url not in result.stdout
    assert result.stderr == ""


def test_smoke_cli_rejects_entire_plan_before_docker():
    result = run_cli(
        "test", "--project", "private-path", "--case", "GET", "/health", "200",
        "--case", "POST", "/private-path", "200",
    )
    assert result.returncode == 2
    assert result.stdout == ""
    assert "Invalid case 2" in result.stderr
    assert "private-path" not in result.stderr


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
    result = run_cli("check", "--compact", "--url", f"{demo_url}{path}")
    assert result.returncode == exit_code
    assert result.stdout == f"HTTP {status}\n"
    assert result.stderr == ""


def test_demo_item_endpoint(demo_url):
    response = httpx.get(
        f"{demo_url}/items/42?include_details=true", trust_env=False, timeout=5
    )
    assert response.json() == {"id": 42, "details": "Demo item"}


@pytest.mark.parametrize(("command", "message"), [
    ("check", "Connection failed."),
    ("scan", "OpenAPI request failed."),
])
@pytest.mark.parametrize("compact", [False, True])
def test_connection_failure(command, message, compact):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        options = ["--compact"] if compact else []
        result = run_cli(
            command, "--url", f"http://127.0.0.1:{port}/?token=private-value", "--timeout", "5", *options,
        )
    assert result.returncode == 1
    assert result.stdout == ""
    hint = "" if compact else " Verify that the server is running and reachable."
    assert result.stderr == f"{message}{hint}\n"


@pytest.mark.parametrize(("command", "message"), [
    ("check", "Request timed out."),
    ("scan", "OpenAPI request timed out."),
])
@pytest.mark.parametrize("compact", [False, True])
def test_timeout(command, message, compact):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        options = ["--compact"] if compact else []
        result = run_cli(command, "--url", f"http://127.0.0.1:{port}/?token=private-value", "--timeout", "1", *options)
    assert result.returncode == 1
    assert result.stdout == ""
    hint = "" if compact else " Check server responsiveness or increase --timeout."
    assert result.stderr == f"{message}{hint}\n"


@pytest.mark.parametrize("command", ["check", "scan"])
@pytest.mark.parametrize("timeout", ["0", "-1", "1.5", "abc"])
def test_cli_invalid_timeout(command, timeout):
    result = run_cli(command, "--url", "http://localhost", "--timeout", timeout)
    assert result.returncode == 2
    assert result.stdout == ""
    assert "timeout must be a positive integer" in result.stderr


@pytest.mark.parametrize("command", ["check", "scan"])
@pytest.mark.parametrize("compact", [False, True])
def test_cli_invalid_url_does_not_echo_credentials(command, compact):
    options = ["--compact"] if compact else []
    result = run_cli(command, "--url", "http://user:private-value@localhost/health", *options)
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


def test_scan_fetches_openapi_without_exposing_url(demo_url):
    result = run_cli("scan", "--url", f"{demo_url}/openapi.json?token=private-value")
    assert result.returncode == 0
    assert 'GET "/health"' in result.stdout
    assert 'Path "item_id" (Required)' in result.stdout
    assert 'POST "/registrations"' in result.stdout
    assert "Discovered operations: 6" in result.stdout
    assert "No endpoints were executed." in result.stdout
    assert "Description:" in result.stdout
    assert "New to TrialChimp?" not in result.stdout
    assert "private-value" not in result.stdout
    assert result.stderr == ""


def test_scan_http_failure_is_sanitized(demo_url):
    result = run_cli("scan", "--url", f"{demo_url}/missing?token=private-value")
    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr == "OpenAPI request returned HTTP 404 Not Found.\n"


@pytest.mark.parametrize(("path", "diagnostic"), [
    ("/health/", "OpenAPI request returned HTTP 307 Temporary Redirect."),
    ("/docs", "The OpenAPI response is not valid JSON."),
    ("/health", "Expected an OpenAPI 3.0 or 3.1 document."),
    ("/slow", "OpenAPI request timed out. Check server responsiveness or increase --timeout."),
])
def test_scan_distinguishes_discovery_failures(demo_url, path, diagnostic):
    result = run_cli("scan", "--url", f"{demo_url}{path}", "--timeout", "1")
    assert result.returncode == 1
    assert not result.stdout
    assert result.stderr == diagnostic + "\n"


def test_check_explains_http_status_by_default(demo_url):
    result = run_cli("check", "--url", f"{demo_url}/missing")
    assert result.returncode == 1
    assert result.stdout == "HTTP 404 Not Found\n"

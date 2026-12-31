import asyncio
import base64
import errno
import json
import os
from datetime import UTC, datetime
from html.parser import HTMLParser
from importlib.resources import files
from types import SimpleNamespace

import httpx
import pytest

from trialchimp import cli, report
from trialchimp.smoke import CaseResult, SmokeCase, SmokePlan, SmokeResult, run_smoke

PARTIAL = SmokeResult("docker", 1.2345, (
    CaseResult(1, "POST", 201, "passed", 201, "api", case_id="private-identifier", checked_contract=True),
    CaseResult(2, "POST", 409, "interrupted", reason="cancelled"),
    CaseResult(3, "GET", 200, "not_run", reason="cancelled"),
), True, "cancelled")


def model(detail, result=PARTIAL):
    return report.project(result, detail=detail, started_at=datetime(2026, 12, 31, tzinfo=UTC),
                          exit_code=130, policy="interactive", contract_bytes=b"private-document")


def test_profiles_preserve_counts_and_partial_evidence():
    summary, technical = (model(detail) for detail in ("summary", "technical"))
    assert summary["counts"] == technical["counts"]
    assert sum(summary["counts"].values()) == 3
    assert all(summary["counts"][key] == 1 for key in ("passed", "interrupted", "not_run"))
    assert technical["run"]["exit_code"] == 130 and technical["run"]["stop_reason"] == "cancelled"
    assert technical["cases"][0]["evidence"]["response_origin"] == "api"
    assert technical["cases"][1]["observed_http"] is None
    assert "recommendation" not in summary["cases"][0]
    assert summary["totals"] == technical["totals"] == {"planned": 3, "executed": 2}
    assert "POST outcome is unknown" in technical["cases"][1]["recommendation"]
    assert "private" not in json.dumps(technical)


class Document(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))


def test_html_uses_official_png_and_no_external_resources():
    document = Document()
    document.feed(report.render_html(model("technical")))
    images = [attrs["src"] for tag, attrs in document.tags if tag == "img"]
    official = files("trialchimp").joinpath("assets", "trialchimp-128.png").read_bytes()
    assert images == ["data:image/png;base64," + base64.b64encode(official).decode("ascii")]
    assert not any(tag in ("script", "iframe", "link", "object", "form") for tag, _ in document.tags)
    assert not any("href" in attrs or ("src" in attrs and tag != "img") for tag, attrs in document.tags)
    assert any(attrs.get("content") == report.CSP for tag, attrs in document.tags if tag == "meta")


def test_projection_drops_untrusted_values_and_html_escapes_text():
    attack = '<img src="https://private.invalid/tracker" onerror="alert(1)">'
    case = CaseResult(1, attack, 200, "failed", reason="contract_schema", rule=attack,
                      expected_kind=attack, observed_kind="string", case_id=attack)
    value = model("technical", SmokeResult("url", 1, (case,)))
    assert "private.invalid" not in json.dumps(value)
    value["limitations"] = (attack,)
    html = report.render_html(value)
    assert attack not in html and "&lt;img src=&quot;" in html


@pytest.mark.parametrize("ext", ["json", "html"])
def test_exclusive_output(tmp_path, ext):
    path = tmp_path / f"result.{ext}"
    report.export_report(path, model("summary"))
    first = path.read_bytes()
    with pytest.raises(FileExistsError):
        report.export_report(path, model("technical"))
    assert path.read_bytes() == first


def test_html_displays_http_labels_time_totals_and_distinct_absence():
    html = report.render_html(model("technical"))
    assert '<time datetime="2026-12-31T00:00:00+00:00">31 Dec 2026, 00:00:00 UTC</time>' in html
    assert 'Planned</span><strong>3</strong>' in html and 'Executed</span><strong>2</strong>' in html
    assert "201 Created" in html and "409 Conflict" in html and "200 OK" in html
    assert "Outcome unknown" in html and "Not sent" in html and "Not available" not in html
    assert 'class="badge not_run">Not run' in html
    assert 'tabindex="0" role="region" aria-labelledby="cases" aria-describedby="cases-scroll"' in html


def test_technical_status_recommendation_uses_observed_values_without_inventing_cause():
    result = SmokeResult("url", 1, (CaseResult(1, "GET", 201, "failed", 200),))
    case = model("technical", result)["cases"][0]
    assert case["reason"] == "status_mismatch"
    assert case["recommendation"] == "Compare 200 OK with 201 Created in the configured expectation for this method."


def test_configured_status_is_distinct_from_openapi_range():
    document = b'{"openapi":"3.1.0","paths":{"/health":{"get":{"responses":{"2XX":{"description":"Success"}}}}}}'
    plan = SmokePlan((SmokeCase("GET", "/health", 201),), 5, document)
    result = asyncio.run(run_smoke(plan, httpx.URL("http://localhost/"),
                                   transport=httpx.MockTransport(lambda _: httpx.Response(200))))
    case = model("technical", result)["cases"][0]
    assert case["reason"] == "contract_status"
    assert case["status_expectation_source"] == "configured"
    assert case["recommendation"] == "Compare 200 OK with 201 Created in the configured expectation for this method."


def test_openapi_union_preserved_in_json_and_html():
    document = json.dumps({"openapi": "3.1.0", "paths": {"/health": {"get": {
        "responses": {"200": {"description": "OK", "content": {"application/json": {
            "schema": {"type": ["string", "null"]},
        }}}},
    }}}}).encode()
    plan = SmokePlan((SmokeCase("GET", "/health", 200),), 5, document)
    result = asyncio.run(run_smoke(plan, httpx.URL("http://localhost/"),
                                   transport=httpx.MockTransport(lambda _: httpx.Response(200, json=False))))
    data = model("technical", result)
    assert json.loads(json.dumps(data))["cases"][0]["evidence"]["expected_kind"] == "string or null"
    assert "string or null" in report.render_html(data)
    assert report.expected_kind("string or <script>") is None


def test_time_scopes_and_accessible_scroll_hint():
    data = model("summary")
    assert data["run"]["started_at_scope"] == "command" and data["run"]["duration_scope"] == "engine"
    html = report.render_html(data)
    assert "Command started" in html and "Engine duration" in html
    assert 'aria-describedby="cases-scroll"' in html and 'id="cases-scroll"' in html


def test_unsupported_hard_link_is_classified_and_does_not_publish(tmp_path, monkeypatch):
    def unsupported(*_):
        raise OSError(errno.EOPNOTSUPP, "sensitive detail")

    monkeypatch.setattr(report.os, "link", unsupported)
    with pytest.raises(report.ReportFilesystemError, match="hard-link publication"):
        report.export_report(tmp_path / "summary.json", model("summary"))
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(("error", "tag"), [
    (PermissionError("secret"), "[report_permission]"),
    (report.ReportFilesystemError("secret"), "[report_filesystem]"),
    (report.ReportDestinationError("secret"), "[report_destination]"),
    (OSError(errno.ENOSPC, "secret"), "[report_failed]"),
])
def test_export_diagnostics_stay_sanitized_and_keep_test_success(error, tag, monkeypatch, capsys, tmp_path):
    def run(*_, on_result, **__):
        on_result(SmokeResult("url", 1, (CaseResult(1, "GET", 200, "passed", 200),)))
        return 0

    def export(*_):
        raise error

    monkeypatch.setattr(cli, "execute_smoke", run)
    monkeypatch.setattr(cli, "export_report", export)
    destination = tmp_path / "report.json"
    args = SimpleNamespace(case=[["GET", "/health", "200"]], suite=None, openapi=None, url=None, project=None,
                           timeout=5, group=None, case_id=None, on_failure="continue", report=destination,
                           report_detail="summary")
    assert cli.smoke_target(args) == 0 and not destination.exists()
    stderr = capsys.readouterr().err
    assert tag in stderr and "secret" not in stderr


def test_write_failure_does_not_publish_incomplete_report(tmp_path, monkeypatch):
    path = tmp_path / "result.json"
    write = type(path).write_bytes

    def fail_after_partial_write(staged, payload):
        write(staged, payload[:8])
        raise OSError("synthetic write failure")

    monkeypatch.setattr(type(path), "write_bytes", fail_after_partial_write)
    with pytest.raises(OSError, match="synthetic write failure"):
        report.export_report(path, model("summary"))
    assert list(tmp_path.iterdir()) == []


def test_publish_conflict_preserves_file_created_by_another_writer(tmp_path, monkeypatch):
    path = tmp_path / "result.html"
    link = os.link

    def conflict(source, target):
        target.write_bytes(b"from another writer")
        link(source, target)

    monkeypatch.setattr(report.os, "link", conflict)
    with pytest.raises(FileExistsError):
        report.export_report(path, model("summary"))
    assert list(tmp_path.iterdir()) == [path]
    assert path.read_bytes() == b"from another writer"


@pytest.mark.parametrize("code", [0, 1, 130])
def test_report_failure_does_not_replace_execution_exit(monkeypatch, tmp_path, capsys, code):
    destination = tmp_path / "existing.json"
    destination.write_bytes(b"preserved")

    def run(*_, on_result, **__):
        on_result(PARTIAL)
        return code

    monkeypatch.setattr(cli, "execute_smoke", run)
    args = SimpleNamespace(case=[["GET", "/health", "200"]], suite=None, openapi=None, url=None, project=None,
                           timeout=5, group=None, case_id=None, on_failure="continue", report=destination,
                           report_detail="summary")
    assert cli.smoke_target(args) == code
    assert destination.read_bytes() == b"preserved"
    assert "[report_exists]" in capsys.readouterr().err


def test_interactive_offer_allows_declining_without_export(monkeypatch, capsys):
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(cli.sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: "" if "Save a report?" in prompt else pytest.fail(prompt))
    monkeypatch.setattr(cli, "export_report", lambda *_: pytest.fail("Report was not requested"))
    args = SimpleNamespace(report=None, on_failure="interactive")
    cli.maybe_report(args, PARTIAL, started_at=report.utc_now(), exit_code=130, document=None, offer=True)
    assert capsys.readouterr().out == ""


def test_interactive_offer_exports_only_on_explicit_destination(monkeypatch, tmp_path, capsys):
    path = tmp_path / "accepted.html"
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(cli.sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _: str(path))
    args = SimpleNamespace(report=None, on_failure="interactive", report_detail="technical")
    cli.maybe_report(args, PARTIAL, started_at=report.utc_now(), exit_code=130, document=None, offer=True)
    html = path.read_text(encoding="utf-8")
    assert "Technical evidence" in html and "Interrupted" in html
    assert "Report saved." in capsys.readouterr().out

import csv
import json
import socket
import sys
import tomllib
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from packaging.requirements import Requirement
from pypdf import PdfReader

from trialchimp import cli, report
from trialchimp.smoke import MAX_CASES, CaseResult, SmokeResult

PARTIAL = SmokeResult("docker", 1.234, (
    CaseResult(1, "GET", 200, "passed", 200, "api", case_id="private-case"),
    CaseResult(2, "GET", 201, "failed", 200, "api"),
    CaseResult(3, "GET", 200, "failed", 200, "api", reason="contract_schema", rule="type",
               expected_kind="string or null", observed_kind="boolean", checked_contract=True),
    CaseResult(4, "POST", 201, "interrupted", reason="cancelled"),
    CaseResult(5, "GET", 200, "not_run", reason="cancelled"),
), True, "cancelled")


def project(detail, result=PARTIAL):
    return report.project(result, detail=detail, started_at=datetime(2027, 1, 1, tzinfo=UTC),
                          exit_code=130, policy="interactive", contract_bytes=b"private-contract")


def pdf_text(reader):
    return " ".join(" ".join(page.extract_text().split()) for page in reader.pages)


def test_pypdf_dev_requirement_rejects_affected_versions():
    pyproject = Path(__file__).resolve().parents[1] / "pyproject.toml"
    with pyproject.open("rb") as stream:
        dependencies = tomllib.load(stream)["project"]["optional-dependencies"]["dev"]
    pypdf = next(req for req in map(Requirement, dependencies) if req.name == "pypdf")
    assert "6.21.3" not in pypdf.specifier
    assert "6.21.4" in pypdf.specifier
    assert "7.0" not in pypdf.specifier


@pytest.mark.parametrize("detail", ["summary", "technical"])
def test_four_formats_preserve_partial_results(tmp_path, detail):
    data = project(detail)
    for ext in ("json", "html", "csv", "pdf"):
        report.export_report(tmp_path / f"partial.{ext}", data)
    parsed_json = json.loads((tmp_path / "partial.json").read_bytes())
    html = (tmp_path / "partial.html").read_text(encoding="utf-8")
    with (tmp_path / "partial.csv").open(encoding="utf-8-sig", newline="") as stream:
        run, *rows = csv.DictReader(stream, strict=True)
    pdf = pdf_text(PdfReader(tmp_path / "partial.pdf", strict=True))
    assert parsed_json["totals"] == {"planned": 5, "executed": 4}
    assert (run["planned"], run["executed"], run["exit_code"], run["stop_reason"]) == ("5", "4", "130", "cancelled")
    assert "Planned: 5" in pdf and "Executed: 4" in pdf and "Exit code: 130" in pdf
    assert "Stop reason: cancelled" in pdf and "Engine duration: 1.234 s" in pdf
    assert 'Planned</span><strong>5' in html and 'Executed</span><strong>4' in html
    assert "Passed: 1" in pdf and "Failed: 2" in pdf and "Interrupted: 1" in pdf and "Not run: 1" in pdf
    assert [case["outcome"] for case in parsed_json["cases"]] == [row["outcome"] for row in rows]
    assert [row["observed_http"] for row in rows] == ["200", "200", "200", "", ""]
    assert "GET Failed 201 Created 200 OK" in pdf
    assert "POST Interrupted 201 Created Outcome unknown" in pdf
    assert "GET Not run 200 OK Not sent" in pdf and "Not sent" in html and "Outcome unknown" in html
    assert "private-case" not in pdf and "private-contract" not in pdf
    assert "None" not in pdf
    if detail == "technical":
        assert rows[2]["expected_kind"] == "string or null"
        assert "Expected kind: string or null" in pdf and "string or null" in html
        assert "Status expectation source: configured" in pdf
        assert parsed_json["run"]["openapi_sha256"] in pdf
        assert "The POST outcome is unknown." in pdf
    else:
        assert "Technical evidence" not in pdf and "OpenAPI SHA-256" not in pdf


def test_pdf_is_static_and_does_not_load_markup_resources(tmp_path, monkeypatch):
    def deny_network(*_args, **_kwargs):
        pytest.fail("PDF rendering attempted network access")

    monkeypatch.setattr(socket.socket, "connect", deny_network)
    monkeypatch.setattr(socket, "getaddrinfo", deny_network)
    data = project("technical")
    data["limitations"] = ('Ação: <img src="https://example.invalid/"> <a href="file:///private">text</a>',)
    path = tmp_path / "offline.pdf"
    report.export_report(path, data)
    reader = PdfReader(path, strict=True)
    text = pdf_text(reader)
    assert 'Ação: <img src="https://example.invalid/">' in text and '<a href="file:///private">' in text
    assert {"/OpenAction", "/AA", "/Names", "/AcroForm"}.isdisjoint(reader.root_object)
    assert all({"/Annots", "/AA"}.isdisjoint(page) for page in reader.pages)
    assert any(page.images for page in reader.pages)


def test_pdf_paginates_maximum_plan_and_keeps_case_numbers(tmp_path):
    cases = tuple(CaseResult(i, "HEAD", 200, "communication_error", reason="timeout")
                  for i in range(1, MAX_CASES + 1))
    path = tmp_path / "long.pdf"
    report.export_report(path, project("technical", SmokeResult("url", 5, cases)))
    reader = PdfReader(path, strict=True)
    assert len(reader.pages) >= 3
    text = pdf_text(reader)
    assert "Planned: 20" in text
    assert "Communication failure: 20" in text
    for i in range(1, MAX_CASES + 1):
        assert f"Case {i} Status expectation source" in text
    assert text.count("Configured HTTP") >= 2
    for i, page in enumerate(reader.pages, start=1):
        page_text = page.extract_text()
        assert "TrialChimp test report" in page_text and f"Page {i}" in page_text
        assert 590 < float(page.mediabox.width) < 600
        assert 835 < float(page.mediabox.height) < 850


def test_pdf_dependency_is_optional_and_reports_failure_without_writing(monkeypatch, capsys, tmp_path):
    monkeypatch.setitem(sys.modules, "trialchimp.pdf_report", None)
    for ext in ("json", "html", "csv"):
        report.export_report(tmp_path / f"previous.{ext}", project("summary"))
    path = tmp_path / "unavailable.pdf"

    def run(*_, on_result, **__):
        on_result(PARTIAL)
        return 130

    monkeypatch.setattr(cli, "execute_smoke", run)
    args = SimpleNamespace(case=[["GET", "/health", "200"]], suite=None, openapi=None, url=None, project=None,
                           timeout=5, group=None, case_id=None, on_failure="continue", report=path,
                           report_detail="summary")
    assert cli.smoke_target(args) == 130
    assert '[report_pdf_unavailable]' in capsys.readouterr().err
    assert not path.exists()


@pytest.mark.parametrize("code", [0, 1, 130])
def test_pdf_render_failure_preserves_exit_and_sanitizes_diagnostic(tmp_path, monkeypatch, capsys, code):
    from trialchimp import pdf_report

    def fail(*_, **__):
        raise RuntimeError("private path")

    def run(*_, on_result, **__):
        on_result(PARTIAL)
        return code

    monkeypatch.setattr(pdf_report.SimpleDocTemplate, "build", fail)
    monkeypatch.setattr(cli, "execute_smoke", run)
    path = tmp_path / "failed.pdf"
    args = SimpleNamespace(case=[["GET", "/health", "200"]], suite=None, openapi=None, url=None, project=None,
                           timeout=5, group=None, case_id=None, on_failure="continue", report=path,
                           report_detail="technical")
    assert cli.smoke_target(args) == code
    assert args.results == [PARTIAL]
    stderr = capsys.readouterr().err
    assert "[report_render]" in stderr and "private" not in stderr
    assert list(tmp_path.iterdir()) == []

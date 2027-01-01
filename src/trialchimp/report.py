"""Sanitized projections and local exports of one test run."""

import base64
import csv
import errno
import json
import os
from collections import Counter
from datetime import UTC, datetime
from html import escape
from importlib.resources import files
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unicodedata import category, normalize

from trialchimp.contract import MESSAGES, RULES, TYPES
from trialchimp.presentation import LABELS, REASONS, http_status
from trialchimp.smoke import MAX_CASES

LIMITATIONS = (
    "Case numbers refer to positions in the selected plan. Identifiers, URLs, headers and bodies are omitted.",
    "HTTP status expectations are configured for the run. OpenAPI checks are separate, and a mismatch does not establish a defect's cause.",
    "The OpenAPI fingerprint identifies the supplied file. Suggestion provenance is not verified during execution.",
)
NO_DIAGNOSTIC = '<span class="dash" aria-label="No diagnostic">—</span>'
REPORT_REASONS = {**REASONS, "status_mismatch": "Received a different HTTP status than expected."}
ACTIONS = {
    "timeout": "Check the authorized service's logs for this run and compare its response time with the case timeout.",
    "transport": "Verify the configured host and port and check whether the authorized service was reachable.",
    "proxy": "Inspect demo readiness and proxy logs. The recorded response came from the proxy.",
    "unknown": "Verify the response origin before using its status as evidence about the demo API.",
    "suite_header": "Compare the configured header name with the response header names in an authorized local capture.",
    "suite_value": "Check the authored JSON pointer and expected value against an authorized local capture.",
    "contract_schema": "Open the selected response schema and check the indicated rule against an authorized local capture.",
    "run_deadline": "Select a smaller group if you need to run the remaining cases within the same execution budget.",
    "investigation_deadline": "Review the recorded failure and select the unstarted cases for a separate run if appropriate.",
    "session_expired": "Review the partial results. A new demo session starts with empty state.",
    "cancelled": "Review completed cases before deciding whether to repeat any interrupted operation.",
}


def recommendation(row):
    reason = row["reason"]
    if row["outcome"] == "not_run":
        return None
    if (reason in ("contract_status", "suite_status", "status_mismatch")
            and row["expected_http"] is not None and row["observed_http"] is not None):
        expected = http_label(row["expected_http"])
        observed = http_label(row["observed_http"])
        return f"Compare {observed} with {expected} in the configured expectation for this method."
    if reason == "cancelled" and row["outcome"] == "interrupted" and row["method"] == "POST":
        return "The POST outcome is unknown. Check the available evidence before attempting another mutation."
    return ACTIONS.get(reason)


def known(value, allowed):
    return value if type(value) is str and value in allowed else None


def http_code(value):
    return value if type(value) is int and 100 <= value <= 599 else None


def http_label(value):
    return http_status(value, compact=False).removeprefix("HTTP ")


def expected_kind(value):
    if type(value) is not str:
        return None
    parts = value.split(" or ", 2)
    if len(parts) == 2 and len(set(parts)) == 2 and all(part in TYPES for part in parts):
        return value
    return known(value, TYPES + ("application/json", "empty body"))


def project(result, *, detail, started_at, exit_code, policy, contract_bytes):
    if detail not in ("summary", "technical"):
        raise ValueError("Unsupported report detail")
    technical = detail == "technical"
    state = known(result.stop_reason, REASONS)
    rows = []
    for case in result.cases:
        reason = known(case.reason, REASONS.keys() | MESSAGES.keys())
        expected, observed = http_code(case.expected_status), http_code(case.observed_status)
        if reason is None and case.outcome == "failed" and expected is not None and observed not in (None, expected):
            reason = "status_mismatch"
        row = {
            "case": case.index if type(case.index) is int and 1 <= case.index <= MAX_CASES else None,
            "method": known(case.method, ("GET", "HEAD", "POST")),
            "outcome": known(case.outcome, LABELS) or "inconclusive",
            "expected_http": expected,
            "status_expectation_source": "configured",
            "observed_http": observed,
            "reason": reason,
        }
        if technical:
            row["evidence"] = {
                "response_origin": known(case.origin, ("api", "proxy", "direct", "unknown")),
                "contract_selected": case.checked_contract or (result.contract_mode and case.case_id is None),
                "rule": known(case.rule, RULES | {"Content-Type", "body"}),
                "expected_kind": expected_kind(case.expected_kind),
                "observed_kind": known(case.observed_kind, ("missing", "ambiguous or non-JSON", "response bytes",
                                                             "object", "array", "string", "number", "integer",
                                                             "boolean", "null")),
            }
            row["recommendation"] = recommendation(row)
        rows.append(row)
    counts = Counter(row["outcome"] for row in rows)
    report = {
        "schema_version": 1,
        "detail": detail,
        "run": {
            "started_at_utc": started_at.astimezone(UTC).isoformat(timespec="seconds"),
            "started_at_scope": "command",
            "target": known(result.target, ("url", "docker")),
            "duration_seconds": round(result.duration_seconds, 3),
            "duration_scope": "engine",
            "policy": known(policy, ("continue", "fail-fast", "interactive")),
            "exit_code": exit_code,
            "stop_reason": state,
        },
        "counts": {outcome: counts[outcome] for outcome in LABELS},
        "totals": {"planned": len(rows), "executed": len(rows) - counts["not_run"]},
        "cases": rows,
    }
    if technical:
        from hashlib import sha256
        from importlib.metadata import version

        report["run"]["trialchimp_version"] = version("trialchimp")
        report["run"]["openapi_sha256"] = sha256(contract_bytes).hexdigest() if contract_bytes is not None else None
        report["run"]["recommendation"] = ACTIONS.get(state) if state != "cancelled" else None
        report["limitations"] = LIMITATIONS
    else:
        report["limitations"] = LIMITATIONS[:2]
    return report


STYLE = """
:root{color-scheme:light;--ink:#18231d;--muted:#46574d;--line:#d8e3da;--paper:#fff;--accent:#bfff42}
*{box-sizing:border-box}
body{margin:0;background:#f3f5f3;color:var(--ink);font:1rem/1.55 system-ui,sans-serif}
main{max-width:73rem;margin:auto;padding:clamp(1rem,4vw,3rem)}
.masthead{border-top:.4rem solid var(--accent);padding:1rem 0;display:flex;gap:clamp(.6rem,3vw,1.25rem);
  align-items:center}
.masthead img{width:clamp(4.5rem,10vw,6rem);aspect-ratio:1;flex:none;object-fit:contain;mix-blend-mode:multiply;
  clip-path:polygon(45% 9%,54% 9%,64% 13%,69% 19%,73% 25%,80% 26%,85% 30%,
    89% 38%,89% 48%,87% 53%,83% 55%,84% 60%,85% 66%,82% 72%,76% 77%,
    66% 81%,62% 86%,54% 88%,44% 88%,35% 84%,30% 79%,26% 73%,21% 67%,
    16% 64%,12% 59%,8% 51%,8% 42%,11% 35%,16% 29%,23% 25%,26% 23%,32% 16%,37% 12%)}
h1,h2,h3,p,dl{margin:0} h1{font-size:clamp(1.55rem,4vw,2.65rem);line-height:1.15;letter-spacing:-.025em}
h2{font-size:clamp(1.15rem,3vw,1.4rem);margin-bottom:.8rem} h3{font-size:1rem}
.profile{color:var(--muted);margin-top:.4rem}.facts{margin-top:1rem}
section{margin:clamp(1.3rem,4vw,2.3rem) 0}.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(9rem,1fr));
  gap:.65rem;list-style:none;padding:0;margin:.65rem 0}
.stats li{border:1px solid var(--line);border-radius:.65rem;padding:.65rem .9rem;background:var(--tone-bg,var(--paper));
  color:var(--tone-ink,var(--ink));border-top:3px solid var(--tone-edge,var(--accent));min-width:0}
.stats strong{display:block;font-size:clamp(1.35rem,3.5vw,2rem);line-height:1.2;font-variant-numeric:tabular-nums}
.stats-label{font-size:.875rem}
.passed{--tone-bg:#e3f4e8;--tone-ink:#164c2d;--tone-edge:#38814d}
.failed,.communication_error{--tone-bg:#fce8e6;--tone-ink:#842621;--tone-edge:#b94d47}
.inconclusive,.interrupted{--tone-bg:#fff0c9;--tone-ink:#684100;--tone-edge:#9c680d}
.not_run{--tone-bg:#e8ebeb;--tone-ink:#404b50;--tone-edge:#68777e}
.facts,.fields{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,12rem),1fr));gap:.65rem 1.1rem}
.facts dt,.fields dt{font-size:.8rem;color:var(--muted)}dd{margin:0;overflow-wrap:anywhere}
.table-wrap{overflow:auto;border:1px solid var(--line);border-radius:.65rem;background:var(--paper)}
.table-wrap:focus-visible{outline:3px solid #315f37;outline-offset:2px}
table{width:100%;min-width:36rem;border-collapse:collapse}
td,th{text-align:left;vertical-align:top;padding:.65rem .75rem;border-bottom:1px solid var(--line)}
thead{background:#e7ece7} tbody tr:last-child>*{border-bottom:0} tbody th{font-weight:650}
.badge{display:inline-block;border-radius:1rem;background:var(--tone-bg);color:var(--tone-ink);padding:.15rem .55rem;
  font-size:.82rem;font-weight:650}.dash{color:var(--muted)}
.case-technical{display:grid;gap:.65rem}.evidence{border:1px solid var(--line);border-radius:.65rem;
  background:var(--paper);padding:.8rem 1rem;min-width:0}
.evidence .fields,.evidence p{margin-top:.5rem}.evidence p{overflow-wrap:anywhere}
.limitations{color:var(--muted);padding-left:1.25rem;margin:0}
.scroll-hint{display:none;color:var(--muted);font-size:.875rem;margin-bottom:.4rem}
@media(max-width:42rem){.scroll-hint{display:block}}
@media(max-width:32rem){.stats{grid-template-columns:repeat(2,minmax(0,1fr))}.stats li{padding:.5rem .65rem}}
"""
CSP = "default-src 'none'; img-src data:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"


def show(value):
    return escape(str(value), quote=True)


def facts(entries, class_name):
    return f'<dl class="{class_name}">' + "".join(
        f"<div><dt>{show(label)}</dt><dd>{value}</dd></div>" for label, value in entries
    ) + "</dl>"


def diagnostic_for(case):
    if case["outcome"] == "interrupted":
        return "Execution interrupted. The request outcome is unknown."
    reason = case["reason"]
    return REPORT_REASONS.get(reason) or (MESSAGES.get(reason, "").split(". ", 1)[0] if reason else None)


def case_row(case):
    expected = case["expected_http"]
    observed = case["observed_http"]
    outcome = case["outcome"]
    observed_label = {
        "not_run": "Not sent",
        "interrupted": "Outcome unknown",
    }.get(outcome, "No HTTP status recorded")
    if observed is not None:
        observed_label = http_label(observed)
    expected_label = http_label(expected) if expected is not None else "No expectation recorded"
    diagnostic = diagnostic_for(case)
    diagnostic_cell = show(diagnostic) if diagnostic else NO_DIAGNOSTIC
    return (
        f'<tr><th scope="row">{show(case["case"] or "Unnumbered")}</th><td>{show(case["method"] or "Unspecified")}</td>'
        f'<td><span class="badge {show(outcome)}">{show(LABELS[outcome])}</span></td>'
        f'<td>{show(expected_label)}</td><td>{show(observed_label)}</td>'
        f'<td>{diagnostic_cell}</td></tr>'
    )


def technical_evidence(case):
    evidence = case["evidence"]
    entries = [(key.replace("_", " ").capitalize(), show("Yes" if value is True else value))
               for key, value in evidence.items() if value not in (None, False)]
    action = case["recommendation"]
    if not entries and not action:
        return ""
    description = f'<p><strong>Recommended next step</strong> {show(action)}</p>' if action else ""
    return (f'<article class="evidence"><h3>Case {show(case["case"] or "Unnumbered")}</h3>'
            f'{facts(entries, "fields") if entries else ""}{description}</article>')


def render_html(report):
    run = report["run"]
    symbol = files("trialchimp").joinpath("assets", "trialchimp-128.png").read_bytes()
    image = base64.b64encode(symbol).decode("ascii")
    totals = "".join(f'<li><span class="stats-label">{show(key.capitalize())}</span>'
                     f"<strong>{show(amount)}</strong></li>" for key, amount in report["totals"].items())
    counts = "".join(f'<li class="{show(key)}"><span class="stats-label">{show(LABELS[key])}</span>'
                     f"<strong>{show(amount)}</strong></li>" for key, amount in report["counts"].items() if amount)
    rows = "".join(case_row(case) for case in report["cases"])
    detail = "".join(technical_evidence(case) for case in report["cases"] if "evidence" in case)
    technical = (f'<section><h2>Technical evidence</h2><div class="case-technical">{detail}</div></section>'
                 if detail else "")
    started = run["started_at_utc"]
    readable = datetime.fromisoformat(started).strftime("%d %b %Y, %H:%M:%S UTC")
    meta = [("Command started", f'<time datetime="{show(started)}">{show(readable)}</time>'),
            ("Target", show(run["target"] or "Unspecified")),
            ("Engine duration", show(f'{run["duration_seconds"]} s')),
            ("Failure policy", show(run["policy"] or "Unspecified")),
            ("Exit code", show(run["exit_code"]))]
    for label, value in (("Stop reason", REASONS.get(run["stop_reason"])), ("TrialChimp", run.get("trialchimp_version")),
                         ("OpenAPI SHA-256", run.get("openapi_sha256")),
                         ("Run recommendation", run.get("recommendation"))):
        if value is not None:
            meta.append((label, show(value)))
    limitations = "".join(f"<li>{show(note)}</li>" for note in report["limitations"])
    interrupted = ('<p class="profile">Executed includes interrupted attempts with an unknown outcome.</p>'
                   if report["counts"]["interrupted"] else "")
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        f'<meta http-equiv="Content-Security-Policy" content="{show(CSP)}">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f'<title>TrialChimp test report</title><style>{STYLE}</style></head><body><main>'
        f'<header class="masthead"><img src="data:image/png;base64,{image}" alt=""><div><h1>TrialChimp test report</h1>'
        f'<p class="profile">{show(report["detail"].capitalize())} profile</p></div></header>'
        f'<section><h2>Run overview</h2><ul class="stats" aria-label="Test totals">{totals}</ul>'
        f'<ul class="stats" aria-label="Outcomes">{counts}</ul>{interrupted}{facts(meta, "facts")}</section>'
        '<section><h2 id="cases">Cases</h2><p id="cases-scroll" class="scroll-hint">'
        'Scroll the table horizontally to see all columns. With a keyboard, focus the table and use the arrow keys.</p>'
        '<div class="table-wrap" tabindex="0" role="region" aria-labelledby="cases" aria-describedby="cases-scroll">'
        '<table><thead><tr>'
        '<th scope="col">Case</th><th scope="col">Method</th><th scope="col">Outcome</th>'
        '<th scope="col">Configured HTTP</th><th scope="col">Observed HTTP</th><th scope="col">Diagnostic</th>'
        f'</tr></thead><tbody>{rows}</tbody></table></div></section>{technical}'
        f'<section><h2>Limitations</h2><ul class="limitations">{limitations}</ul></section></main></body></html>\n'
    )


CSV_RUN = ("started_at_utc", "started_at_scope", "target", "duration_seconds", "duration_scope",
           "policy", "exit_code", "stop_reason")
CSV_CASE = ("case", "method", "outcome", "expected_http", "status_expectation_source", "observed_http", "reason")
CSV_EVIDENCE = ("response_origin", "contract_selected", "rule", "expected_kind", "observed_kind")
REPORT_EXTENSIONS = (".json", ".html", ".csv", ".pdf")


def csv_cell(value):
    if value is None:
        return ""
    if type(value) is bool:
        return "true" if value else "false"
    if type(value) in (int, float):
        return value

    value = str(value)
    protect = False
    # Usa a forma normalizada só para detectar o início de uma fórmula.
    for char in normalize("NFKC", value):
        if char in "=+-@\t\r\n":
            protect = True
            break
        if not char.isspace() and category(char) not in ("Cc", "Cf"):
            break
    value = "".join(
        ascii(char)[1:-1] if category(char) in ("Cc", "Cf") and char not in "\t\r\n" else char
        for char in value
    )
    return f"Text: {value}" if protect else value


def render_csv(report):
    technical = report["detail"] == "technical"
    fields = (
        "row_type", "schema_version", "detail", *CSV_RUN, "planned", "executed",
        *(f"count_{outcome}" for outcome in LABELS), "limitations", *CSV_CASE, "diagnostic",
    )
    if technical:
        fields += ("trialchimp_version", "openapi_sha256", "run_recommendation", *CSV_EVIDENCE, "recommendation")

    output = StringIO(newline="")
    writer = csv.writer(output, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    writer.writerow(fields)
    shared = {key: report[key] for key in ("schema_version", "detail")}
    run = report["run"]
    overview = {
        **shared, "row_type": "run", **{key: run[key] for key in CSV_RUN}, **report["totals"],
        **{f"count_{outcome}": report["counts"][outcome] for outcome in LABELS},
        "limitations": " ".join(report["limitations"]),
    }
    if technical:
        overview.update(trialchimp_version=run["trialchimp_version"], openapi_sha256=run["openapi_sha256"],
                        run_recommendation=run["recommendation"])
    writer.writerow(csv_cell(overview.get(field)) for field in fields)
    for case in report["cases"]:
        row = {**shared, "row_type": "case", **{key: case[key] for key in CSV_CASE},
               "diagnostic": diagnostic_for(case)}
        if technical:
            row.update({key: case["evidence"][key] for key in CSV_EVIDENCE}, recommendation=case["recommendation"])
        writer.writerow(csv_cell(row.get(field)) for field in fields)
    return output.getvalue()


class ReportFilesystemError(OSError):
    """The destination cannot publish reports through a same-volume hard link."""


class ReportDestinationError(ValueError):
    """The report destination is not a supported local path."""


class ReportPdfUnavailableError(ValueError):
    """The optional PDF backend could not be imported."""


class ReportRenderError(ValueError):
    """The report could not be rendered."""


def export_report(path, report):
    extension = path.suffix.lower()
    if (str(path).startswith(("//", "\\\\")) or extension not in REPORT_EXTENSIONS
            or (os.name == "nt" and os.path.isreserved(path.name))):
        raise ReportDestinationError("Choose a local .json, .html, .csv or .pdf destination.")
    parent = path.parent.resolve(strict=True)
    if str(parent).startswith(("//", "\\\\")):
        raise ReportDestinationError("Choose a local .json, .html, .csv or .pdf destination.")
    if extension == ".pdf":
        try:
            try:
                from trialchimp.pdf_report import render_pdf
            except ImportError as error:
                raise ReportPdfUnavailableError("The PDF dependency could not be loaded.") from error
            content = render_pdf(report)
        except ReportPdfUnavailableError:
            raise
        except Exception as error:
            # Falhas do renderizador não devem substituir o resultado dos testes.
            raise ReportRenderError("PDF rendering failed.") from error
    elif extension == ".csv":
        content = render_csv(report).encode("utf-8-sig")
    elif extension == ".html":
        content = render_html(report).encode("utf-8")
    else:
        content = (json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
    # Grava completamente antes de disponibilizar o destino, sem substituir um arquivo existente.
    with TemporaryDirectory(dir=parent, prefix=".trialchimp-report-", ignore_cleanup_errors=True) as work:
        staged = Path(work) / "report"
        staged.write_bytes(content)
        try:
            os.link(staged, parent / path.name)
        except OSError as error:
            if (error.errno in (errno.ENOSYS, errno.EOPNOTSUPP, errno.ENOTSUP, errno.EXDEV)
                    or getattr(error, "winerror", None) in (1, 17, 50)):
                raise ReportFilesystemError("Report filesystem does not support hard-link publication.") from error
            raise


def offer_path():
    destination = input("Save a report? Enter a new .json, .html, .csv or .pdf path, or press Enter to skip: ").strip()
    return Path(destination) if destination else None


def utc_now():
    return datetime.now(UTC)

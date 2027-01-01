# Reports

[Home](../README.md) · [Português (Brasil)](reports.pt-BR.md) · [Privacy and data handling](privacy.md)

Run the examples from the repository root with the [local demo](../README.md#quick-start) running.

## Exporting test reports

Generate a report only when needed. The interactive terminal offers a destination
after execution and Docker cleanup. Press Enter to skip. In automation, provide
a new path with `--report`:

```console
python -m trialchimp test --url http://127.0.0.1:8000 --case GET /health 200 --report result.json --report-detail technical
python -m trialchimp test --url http://127.0.0.1:8000 --case GET /health 201 --case GET /health 200 --on-failure fail-fast --report partial.html
python -m trialchimp test --url http://127.0.0.1:8000 --case GET /health 200 --report result.csv --report-detail technical
```

Choose `.json` for integration, `.html` for offline browsing, `.csv` for spreadsheets,
or `.pdf` for sharing and printing. The default
`summary` profile shows counts, expected and observed status, and reasons for
cases that did not run. The `technical` profile adds available evidence and
recommendations grounded in the result. All four formats use the same model.
Case numbers are plan positions. The report omits user-authored IDs, URLs, query
values, headers and bodies. An unknown result stays unknown.

Reports require a new destination on a local filesystem that supports hard links.
The report is written before its final filename appears. Executed totals count
interrupted attempts, and their outcomes remain unknown. The start time refers to
the command. Engine duration excludes validation, confirmation and Docker startup.
Configured HTTP expectations are shown separately from OpenAPI response validation.

Export diagnostics go to stderr. A failed export preserves the terminal summary
and original test exit code, including `0` when all tests pass. Automation that
requires a report should choose a fresh destination and check that the file was
created, in addition to checking the exit code.

### CSV columns and spreadsheet import

The header has a fixed column order for each profile. The first data row has
`row_type=run`. Subsequent rows have `row_type=case` in plan order.

| Applies to | Columns |
|---|---|
| All rows | `row_type`, `schema_version`, `detail` |
| Run | `started_at_utc`, `started_at_scope`, `target`, `duration_seconds`, `duration_scope`, `policy`, `exit_code`, `stop_reason`, `planned`, `executed`, `count_<outcome>`, `limitations` |
| Case | `case`, `method`, `outcome`, `expected_http`, `status_expectation_source`, `observed_http`, `reason`, `diagnostic` |
| Technical only, run | `trialchimp_version`, `openapi_sha256`, `run_recommendation` |
| Technical only, case | `response_origin`, `contract_selected`, `rule`, `expected_kind`, `observed_kind`, `recommendation` |

Blank cells indicate unavailable or inapplicable data. Use `outcome` and
`reason` to distinguish cases that were never sent from interrupted requests
whose outcome is unknown. Technical booleans are written as `true` or `false`.

Import the file as UTF-8 in Excel or LibreOffice Calc and select comma as the
delimiter and double quote as the text qualifier. Use the import dialog if your
regional settings default to a semicolon. Files use UTF-8 with BOM and CRLF.
The exporter quotes all cells and prefixes formula-like text with `Text: `.
Some spreadsheet importers infer dates and numbers. Import identifier and UTC
timestamp columns as text to preserve their representation. The
`duration_seconds` column uses a decimal point (`1.234` means 1.234 seconds).
If your locale uses a decimal comma, import that column with a decimal-point
locale such as English (US), or import it as text to preserve the original value.
The CSV safeguards apply to the exported file with the documented delimiter and quote settings.
Editing the file or changing the import settings can change how cells are interpreted.

### PDF for sharing and printing

Install the optional PDF dependency from the repository root:

```console
python -m pip install -e ".[pdf]"
python -m trialchimp test --url http://127.0.0.1:8000 --case GET /health 200 --report result.pdf --report-detail technical
```

Omit `--report-detail` for the summary. The PDF uses A4 pages, repeats the case
table header on subsequent pages, and labels interrupted attempts and unstarted
cases separately. It is generated locally without a browser or external
resources. If the PDF dependency is unavailable, the export reports the problem
on stderr and preserves the test exit code. The PDF contains selectable text
and readable status labels. It does not claim PDF/A or PDF/UA conformance.

# TrialChimp

**English** | [Português (Brasil)](README.pt-BR.md)

**API Testing & Reliability Toolkit**

TrialChimp is a project under active development, designed to
simplify API testing, automated endpoint discovery, and
reliability analysis.

## Development Status

v0.1.0 — Experimental proof of concept

TrialChimp is a portfolio project in active development. The owner approved
v0.1.0 functionality in the tested Windows and Docker Desktop environment.
The project has not adopted an open-source
license. Third-party components retain their own terms.
See [Third-party components](THIRD_PARTY.md).

Currently implemented:

- Python command-line interface (CLI).
- Subcommand architecture.
- HTTP(S) URL and positive integer timeout validation.
- Package version reporting.
- HTTP availability checks with HTTPX and a local FastAPI demonstration API.
- Unit and CLI integration tests.
- Editable installation and development dependencies.

`scan` discovers operations from OpenAPI. The Docker workflow runs the demo on an
isolated internal network and publishes a dedicated reverse proxy on loopback.

## Requirements

- Python 3.13 or higher
- Git

## Development Setup

From the repository root, create and activate a virtual environment. On
Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

On Linux, run `python -m venv .venv` and `source .venv/bin/activate`.
Install the CLI with `python -m pip install -e .`. For development, use the
installation and test commands in [Testing](#testing).

### Local demonstration without Docker

Install the demo dependencies in the same environment. This also installs
FastAPI and Uvicorn for the HTTP integration tests.

```bash
python -m pip install -r examples/demo_api/requirements.txt
```

Start the demonstration API in a separate terminal from the repository root:

```bash
python -m uvicorn --app-dir examples/demo_api app:app --host 127.0.0.1 --port 8000 --no-access-log
```

The API exposes `GET /health` and `GET /items/42?include_details=true`.

## CLI Usage

Display available commands:

```bash
python -m trialchimp --help
```

Display the installed version:

```bash
python -m trialchimp --version
```

Run `python -m trialchimp` for first-run guidance or use
`python -m trialchimp --help` for commands and the documentation link.

Discover endpoints using the exact document URL:

```bash
python -m trialchimp scan --url http://127.0.0.1:8000/openapi.json
python -m trialchimp scan --compact --url http://127.0.0.1:8000/openapi.json
```

Example excerpt from the local demo, with exit code `0`:

```text
Discovered operations: 5
No endpoints were executed.
```

After building both Docker images, use
`python -m trialchimp scan --project examples/demo_api` to discover the
demo through the controlled environment. The output lists sorted methods,
paths and parameters, including location and whether each is required.
Discovery reads JSON OpenAPI 3.0 or 3.1 and never calls the listed endpoints.
It resolves local parameter references and rejects Path Item references
or external references needed for discovery. The response limit is 2 MiB
for both wire and decoded data. Identity and single-member gzip are
supported. The scan timeout (30 seconds by default) bounds the entire fetch.

Both `scan` and `check` use explanatory output by default. `scan` shows
the operation count, explains parameter labels and displays available
operation descriptions. `check` adds the standard meaning of known HTTP
status codes. Use `--compact` for the previous concise output.

Run the availability command:

```bash
python -m trialchimp check --url http://127.0.0.1:8000/health --timeout 30
python -m trialchimp check --url http://127.0.0.1:8000/missing
```

The demo returns `HTTP 200 OK` with exit code `0` for `/health` and
`HTTP 404 Not Found` with exit code `1` for `/missing`. An unreachable server
produces a connection diagnostic and exit code `1`.

`check` sends one GET and prints the HTTP status. It verifies HTTPS
certificates, connects directly without environment proxies, and does not
follow redirects. The timeout is a positive integer in seconds, defaults to
30, and applies per HTTPX operation. The check stops after the response
headers. It does not validate the complete body or business rules. Supply an
absolute HTTP or HTTPS URL without embedded credentials. The CLI does not
print the target URL or response body.

| Exit code | Result |
|---|---|
| `0` | `check` received HTTP 2xx or `scan` completed discovery |
| `1` | HTTP or communication failure, invalid OpenAPI document, or Docker operation failure |
| `2` | Invalid or missing arguments |

### Smoke tests

With the local demo running, select each method, path and expected status:

```bash
python -m trialchimp test --url http://127.0.0.1:8000 --case GET /health 200 --case HEAD /openapi.json 200
```

Use an authorized HTTP(S) origin without a base path, query or credentials.
The command accepts up to 20 explicitly selected `GET` or `HEAD` cases with
plain absolute paths and expected status codes from 200 through 599. It
validates the complete plan before sending requests. The request timeout
is 1–30 seconds, with a total execution budget of 30 seconds for the cases.
Requests stop at the response headers, with no redirects or retries.

Exit code `0` means every case passed, `1` means an unsuccessful execution,
and `2` means invalid input. Cases that cannot start before the time budget
expires are listed as not run. The output identifies cases by position and
omits URLs, paths, headers and bodies. After building the trusted demo images,
you can use `--project examples/demo_api` in place of `--url`.

### Response contract tests

With the demo running, validate its JSON response using a local OpenAPI contract.

```bash
python -m pip install -e ".[contract]"
python -m trialchimp test --url http://127.0.0.1:8000 --case GET /health 200 --openapi examples/contracts/health.json
```

The engine compiles every selected case before starting Docker or sending requests.
The exact status takes precedence over a range such as `2XX`, followed by `default`.
OpenAPI 3.0 and 3.1 JSON support scalar types, objects, homogeneous arrays, required
properties, additional properties, scalar enums, size and numeric bounds, and
nullable types. Named component references must be local and acyclic. Only an
entire path segment can be a parameter. Optional scalar query and header inputs
are omitted. A required input that the command cannot supply blocks the plan.
The target always comes from the CLI.

The response must match the selected JSON media type and schema, or have an empty
body where required. Unsupported rules such as `anyOf`, `pattern`, formats,
response headers or authentication stop preflight (exit 2). Divergent responses
and incomplete validations both exit 1, with separate diagnostics. Compressed
responses are inconclusive. The document and body are each limited to 2 MiB,
20,000 values and 64 levels. Compilation and body validation have separate
two-second cooperative budgets. Body reading also consumes the case timeout.
Without `--openapi`, smoke tests continue to inspect only the status.

### Authored test suites

Generate an editable JSON template or use the terminal wizard to enter multiple cases:

```console
python -m trialchimp suite init --output demo.json
python -m trialchimp suite init --guided --output my-tests.json
python -m trialchimp test --url http://127.0.0.1:8000 --suite demo.json --case-id health-is-ok
python -m trialchimp test --project examples/demo_api --suite demo.json --group smoke
```

The version 1 template includes inert `_instructions` and `_examples`. New files are created exclusively.
In each group, edit a case's `request` and `expect`. For GET and HEAD, use scalar synthetic inputs in
`path_params` (whole segments such as `{id}`), `query` or `headers`. Allowed request headers are
`Accept-Language`, `X-Demo-Header` and `X-Test-Label`. Request bodies are unsupported.
Set `expect.status` and optionally add checks with `{"op":"header_present","name":"Content-Type"}`
or `{"op":"json_equals","pointer":"/status","value":"ok"}`. An empty pointer checks the entire JSON value.
Set `expect.contract` to true and supply a local `--openapi` file for additional contract validation.

Use short synthetic IDs (a lowercase ASCII letter followed by up to 47 lowercase letters, digits or hyphens).
Case IDs are unique throughout the suite. Select groups or cases explicitly with repeatable selectors.
The whole file is validated, then the selection runs once in file order after you type `RUN` in a terminal.
The wizard shows examples and retries invalid fields without discarding earlier answers. The execution preview
shows endpoint templates, expected status, header checks and JSON Pointer locations. It hides bound path values,
query values, request header values and expected JSON values. Use synthetic route names and identifiers.
Limits are 256 KiB and 20 cases per suite. Declining returns 130, and an unattended invocation returns 2.

### Failure policies and partial results

Use `test --on-failure interactive` in a terminal to inspect a failed result,
continue to the next failure, run all remaining cases, or stop. Details use
the recorded result. Each case is sent at most once. The menu appears when
there are further cases to run. Suites default to interactive mode and require
`RUN` in that mode. Inline `--case` runs default to `continue`.

Use `--on-failure continue` or `--on-failure fail-fast` for automation with GET
or HEAD, including authored suites. These modes never prompt. POST remains
restricted to the trusted Docker demo in interactive mode, with `RUN`.

Execution has a 30-second budget. Failure menus share a separate 60-second
investigation budget. Both respect the time remaining on the 120-second Docker
watchdog. An expired session ends the run without restarting it. Completed
results are kept in the terminal summary, and cases that did not run show why.
Ctrl+C or a requested stop exits with 130. A cancelled in-flight request has
an unknown outcome. Fail-fast, test failures and expired budgets exit with 1.
All passed exits with 0. Invalid input exits with 2.

### Exporting test reports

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

#### CSV columns and spreadsheet import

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

#### PDF for sharing and printing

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

### Controlled POST in the Docker demo

```console
python -m trialchimp build-demo --project examples/demo_api
python -m trialchimp test --project examples/demo_api --suite examples/suites/registrations.json --group registration --openapi examples/contracts/registrations.json
```

The preview identifies cases that may modify demo data and hides their JSON bodies.
Type `RUN` to start a fresh isolated session. The sample suite sends four requests
in file order, expecting HTTP 201 for creation, 409 for the same username, and
422 for missing or invalid input. The registration rules require a case-sensitive
username string of 3 to 32 characters and reject extra properties.

POST cases are authored in suite JSON as `request.body`, using synthetic values.
Only `POST /registrations` is supported, exclusively through the trusted Docker
demo. `--url` cannot authorize POST, including when it points at loopback. Each
body is limited to 16 KiB, 16 levels and 1,024 nodes. The contract checks
the response and inspects the request schema while allowing deliberately invalid
inputs. The in-memory registry lasts for one execution; run the entire group to
exercise the duplicate case. Rebuild the trusted demo image after updating.
The HAProxy security update remains pending.

### OpenAPI test suggestions

```console
python -m pip install -e ".[contract]"
python -m trialchimp suite suggest --openapi examples/contracts/health.json
python -m trialchimp suite suggest --openapi examples/contracts/health.json --case-id case-1 --output suggested.json
python -m trialchimp test --url http://127.0.0.1:8000 --suite suggested.json --group suggested --openapi examples/contracts/health.json
```

The first command after installation lists cases offline. **Ready** means the operation
can be exported without inputs. **Needs-input** means a required parameter is missing
or the document does not identify one exact success status. **Incompatible** means
the operation or its contract is outside the supported subset.

Export only the chosen IDs. For a case with a documented status that requires parameters,
provide `--inputs bindings.json`, with content such as
`{"case-3":{"path_params":{"id":7},"query":{"limit":5}}}`. Supply your own synthetic values.
OpenAPI defaults and examples are never inserted. Export defaults to contract checks.
Use `--smoke` to export status-only cases and omit `--openapi` when running that suite.
The preview still requires `RUN` before any request. Keep the OpenAPI document fixed
between listing and export, since IDs reflect its sorted operations. Export rejects
unresolved status expectations, unsupported schemas, and bindings that select another route.
Export records the OpenAPI SHA-256 and the exact method, path and status behind each
expectation. If the OpenAPI file changes, regenerate the suggestions from that file.
Numeric bindings retain their precision as HTTP parameter strings.
The complete serialized suite is validated before the output file is created.
Only local OpenAPI JSON 3.0/3.1 and GET or HEAD are eligible.

### Docker demonstration

Install the Docker extra and use a local Linux Docker Engine **28.0.0 or
newer**, with cgroup v2 and built-in seccomp. The Engine must report a
stable version. On Windows, TrialChimp uses Docker Desktop's local Linux
endpoint. Acceptance was tested on Windows x86-64 with Docker Desktop and
Engine 29.10.2. Other platforms are outside the validated environment.

The HAProxy pin remains at 3.2.29 while a corrected Docker Official Image
is unavailable. This workflow is for local demonstration.

```bash
python -m pip install -e ".[dev,docker]"
python -m trialchimp build-demo --project examples/demo_api
python -m trialchimp check --project examples/demo_api
```

`build-demo` builds the demo and HAProxy images from pinned base digests.
The demo image installs only the wheels pinned by version and hash in
`examples/demo_api/requirements.lock`. The separate `requirements.txt`
provides the dependency ranges for running the demo locally.
`check --project` uses the local images and accepts only the known demo
files. The API is attached only to the session's internal isolated bridge.
HAProxy joins that bridge and a separate frontend bridge. The Engine publishes
one dynamically assigned port, bound to `127.0.0.1`, on HAProxy only.

HAProxy listens on its frontend interface and forwards to the API's fixed
session address. It preserves the application status, method, origin-form
path, query, body and end-to-end headers. It rejects CONNECT, Upgrade and
absolute-form targets, handles hop-by-hop headers, and reserves
`X-TrialChimp-Origin` to distinguish API responses from proxy responses.
A missing or invalid marker leaves the origin undetermined.
HTTP framing and connection headers can change when the proxy relays a message.
The API sees the proxy's connection as the peer. The HTTP path is unsuitable
for tests of client source addresses or connection persistence.
It neither follows redirects nor retries requests, and closes connections
on both sides after each response. The upstream timeouts are
1 second to connect and 5 seconds of inactivity while waiting for the server.
The proxy accepts at most 32 concurrent connections and emits no access log.

The CLI verifies runtime restrictions and expects an API-origin HTTP 200
within 15 seconds of starting the API container. Each readiness probe is
cancelled after at most 1 second and is shortened to the remaining startup
budget. This is separate from the per-operation HTTPX timeout for `check`.
Both containers run under separate 120-second watchdogs from their own start.
The proxy keeps the frontend route required by Docker port publishing.
IP forwarding is disabled in the proxy namespace and it exposes no
listener to the isolated API network.
Each invocation removes only its own containers and networks, keeping the
built images. An abrupt host process or Engine shutdown can leave stopped
containers and networks. Use `docker ps -a --filter label=org.trialchimp.demo.run`
and `docker network ls --filter label=org.trialchimp.demo.run` to locate them.
Verify the session label and that the session ended before removing its
containers, then its networks, by ID.

The build uses Docker's existing credential configuration. On Windows,
TrialChimp looks for `docker-credential-desktop.exe` in the terminal's
`PATH` and, if needed, in the standard Docker Desktop installation
directories. It adds a discovered directory to the build process only.
If the configured helper remains unavailable, use a terminal where the
helper is accessible to your Docker account and retry.

The direct `check --url` workflow remains available and does not use Docker.

## Testing

Install Pytest and the Docker SDK to collect the development suite. The
unit tests include mocked Docker operations and need no Docker Engine.

```bash
python -m pip install -e ".[dev,docker]"
python -m pip check
python -m pytest -q -m "not http_integration and not docker_e2e"
python -m pip install -r examples/demo_api/requirements.txt
python -m pytest -q -m http_integration
```

Unit tests use a controlled HTTP transport. Integration tests start local
services on loopback and do not contact external services.
To include the Docker acceptance tests, build both images first and set
`TRIALCHIMP_DOCKER_E2E=1` for the pytest process. Missing Docker prerequisites
fail an explicitly enabled run. The host isolation control uses Docker
Desktop's `host.docker.internal` and requires a non-loopback IPv4 address
on the test host to check that the published port is unreachable there.
Run `python -m pytest -q -m docker_e2e` with the opt-in set to select only
Docker E2E. GitHub Actions runs unit and HTTP integration tests on Windows
and Linux. The Docker Desktop isolation checks run separately in the local
acceptance environment.

### Updating the acceptance images

Resolve `requirements.txt` in a clean Linux CPython 3.13 environment matching
the pinned base. From the demo directory, use
`python -m pip install --dry-run --ignore-installed --only-binary=:all: --report resolved.json -r requirements.txt`
to review the resolved versions and wheel hashes. Update the lock with
exact versions and verified wheel hashes for the intended architectures.
For base updates, verify the published version and digest of each official
image before updating its Dockerfile.

When the demo files change, run the following from the repository root and
update `DEMO_DIGEST` with the reviewed fingerprint. The proxy build context
is fingerprinted automatically.

```bash
python -c "from pathlib import Path; from trialchimp.docker_environment import DEMO_FILES, build_context; context, digest = build_context(Path('examples/demo_api'), DEMO_FILES); context.close(); print(digest)"
```

Rebuild both images and run the Docker acceptance suite. Its output reports
the image IDs and installed API versions. Keep them with the acceptance evidence.

## Roadmap

- [x] FastAPI demonstration environment
- [x] Docker orchestration for the demonstration
- [x] OpenAPI endpoint discovery
- [ ] HTTP contract and smoke testing engine
- [ ] Test reports and evidence
- [ ] Reliability analysis

## Technology Stack

Python · Argparse · HTTPX · FastAPI · Uvicorn · Pytest · Setuptools · Git

---

TrialChimp — Built for testing. Designed for reliability.

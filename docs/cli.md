# CLI guide

[Home](../README.md) · [Português (Brasil)](cli.pt-BR.md) · [Reports](reports.md) · [Docker](docker-and-validation.md)

Run commands from the repository root. For the API at `http://127.0.0.1:8000`, start the [local demo](../README.md#quick-start).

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
Discovered operations: 6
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

### Interactive API authentication

Use `--auth bearer` or `--auth api-key` with a direct HTTPS URL. Replace these
example addresses with an API you are authorized to test.

```console
python -m trialchimp check --url https://qa.example.com/health --auth bearer
python -m trialchimp test --url https://qa.example.com --case GET /health 200 --auth api-key
```

Enter the credential at the hidden prompt. Bearer uses `Authorization` and API
key uses `X-API-Key`. The credential is used for this command only. The
terminal must support hidden input. The command aborts if it cannot safely
ask for the credential. Keep secrets out of command arguments, URLs, suite
files and reports.

Authentication is limited to `check --url` and `test --url`. The HTTPS
scheme, normalized host and effective port must match the selected origin.
Certificate verification stays enabled and redirects are not followed.
The Docker demo, discovery and unattended execution do not use API credentials.
Authored suites retain their selection and confirmation rules. OpenAPI response
contracts still use the existing subset. This option does not interpret OpenAPI
security schemes.

`check` shows HTTP 401 or 403 as received, with exit code 1. In `test`, a
case still compares the observed status with its configured expectation.
Invalid authentication input exits with 2 and interruption exits with 130.
If the authenticated transport fails to open, no requests are sent. A close
failure keeps the observed HTTP status or completed cases. Both transport
failures are reported without connection details and exit with 1 unless the run
was interrupted or stopped by the user, which keeps exit code 130.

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
The whole file is validated before the selection runs once in file order. In interactive mode, type `RUN` to confirm.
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
See the [Docker guide](docker-and-validation.md#haproxy-security-update) for the pinned HAProxy image and its limitations.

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

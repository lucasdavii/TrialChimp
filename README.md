# TrialChimp

<img src="src/trialchimp/assets/trialchimp-128.png" alt="TrialChimp symbol" width="96">

**English** | [Português (Brasil)](README.pt-BR.md)

TrialChimp is a Python CLI for API testing. Use it to check HTTP availability, discover OpenAPI operations, run test suites, and export evidence for review.

## What you can do

- Check HTTP status and discover endpoints and parameters from OpenAPI JSON.
- Run GET and HEAD smoke and response contract tests, author reusable suites, and review deterministic OpenAPI suggestions before running them.
- Choose how to proceed after a failure and keep partial results when a run stops.
- Export summary or technical reports in JSON, offline HTML, CSV, or PDF.
- Use the trusted FastAPI demo in Docker for controlled POST scenarios.

## Quick start

From a Git checkout, use Python 3.13 or later. In PowerShell, create and activate a virtual environment.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

On Linux, use `python -m venv .venv` and `source .venv/bin/activate`. Run the following commands from the repository root with the virtual environment active. This example uses the local demo without Docker.

```console
python -m pip install -e .
python -m pip install -r examples/demo_api/requirements.txt
python -m uvicorn --app-dir examples/demo_api app:app --host 127.0.0.1 --port 8000 --no-access-log
```

In a second terminal, activate the same environment and run:

```console
python -m trialchimp check --url http://127.0.0.1:8000/health
python -m trialchimp scan --url http://127.0.0.1:8000/openapi.json
python -m trialchimp test --url http://127.0.0.1:8000 --case GET /health 200 --report results.html
```

`check` reports the status, `scan` lists operations without executing them, and `test` runs the selected case. Use a new destination for the report. Run `python -m trialchimp --help` to explore the CLI.

## Documentation

- [CLI guide](docs/cli.md) · OpenAPI limits, contracts, suites, suggestions, and exit codes
- [Reports](docs/reports.md) · profiles, CSV import, and the optional PDF dependency
- [Docker and validation](docs/docker-and-validation.md) · setup, isolation, test commands, and acceptance evidence
- [Privacy and data handling](docs/privacy.md) · what is sent, shown, and stored

## Project status

TrialChimp v0.2 is an experimental portfolio project for learning and local testing. It is unsuitable for production. The HAProxy security update remains pending. See [validated environments and limitations](docs/docker-and-validation.md#v02-acceptance). TrialChimp has no open-source license at this time. [Third-party components](THIRD_PARTY.md) retain their own license terms.

# TrialChimp

**English** | [Português (Brasil)](README.pt-BR.md)

**API Testing & Reliability Toolkit**

TrialChimp is a project under active development, designed to
simplify API testing, automated endpoint discovery, and
reliability analysis.

## Development Status

Foundation stage — v0.1.0

Currently implemented:

- Python command-line interface (CLI).
- Subcommand architecture.
- Argument parsing and type validation.
- Package version reporting.
- Unit and CLI integration tests.
- Editable installation and development dependencies.

The discovery and availability commands currently simulate
CLI behavior. Actual HTTP requests and Docker integration
are planned for future development.

## Requirements

- Python 3.13 or higher
- Git

## Development Setup

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
```

## CLI Usage

Display available commands:

```bash
python -m trialchimp --help
```

Display the installed version:

```bash
python -m trialchimp --version
```

Run the discovery command:

```bash
python -m trialchimp scan --url http://localhost:8000
```

Run the availability command:

```bash
python -m trialchimp check --url http://localhost:8000 --timeout 30
```

## Testing

```bash
python -m pytest -v
```

The test suite includes unit tests, CLI integration tests,
parametrized scenarios, and invalid argument validation.

## Roadmap

- [ ] FastAPI demonstration environment
- [ ] Docker orchestration
- [ ] OpenAPI endpoint discovery
- [ ] Automated HTTP testing
- [ ] Test reports and evidence
- [ ] Reliability analysis

## Technology Stack

Python · Argparse · Pytest · Setuptools · Git

---

TrialChimp — Built for testing. Designed for reliability.

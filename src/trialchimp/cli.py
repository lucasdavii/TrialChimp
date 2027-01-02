import argparse
import asyncio
import ipaddress
import re
import signal
import sys
from contextlib import contextmanager
from importlib.metadata import version
from pathlib import Path
from typing import Never
from urllib.parse import urlsplit

import httpx

from trialchimp.auth import AuthError, RequestAuth, https_origin, prompt_auth
from trialchimp.contract import ContractError
from trialchimp.http_client import (
    AuthTransportError,
    DocumentFetchError,
    fetch_openapi,
    get_status,
    get_status_and_origin,
)
from trialchimp.interaction import failure_decision
from trialchimp.openapi import MAX_DOCUMENT_BYTES, OpenAPIError, discover
from trialchimp.presentation import REASONS, discovery_lines, http_status, smoke_lines
from trialchimp.report import (
    ReportDestinationError,
    ReportFilesystemError,
    ReportPdfUnavailableError,
    ReportRenderError,
    export_report,
    offer_path,
    project,
    utc_now,
)
from trialchimp.smoke import (
    PlanError,
    SmokeCase,
    SmokePlan,
    run_smoke,
    stopped_before_run,
    validate_origin,
)
from trialchimp.suite_cli import add_authoring, prepare_suite

TIMEOUT_ERROR = "timeout must be a positive integer"
URL_ERROR = "expected a valid HTTP or HTTPS URL with a host and without credentials"
DOCUMENTATION_URL = "https://github.com/lucasdavii/TrialChimp"


class SafeArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> Never:
        # O argparse pode incluir valores brutos nas mensagens de erro.
        safe_messages = {
            f"argument --url: {URL_ERROR}",
            f"argument --timeout: {TIMEOUT_ERROR}",
            "one of the arguments --url --project is required",
            "the following arguments are required: command",
            "the following arguments are required: --url",
            "the following arguments are required: --project",
            "argument --url: not allowed with argument --project",
            "argument --project: not allowed with argument --url",
            *(f"argument {option}: expected one argument" for option in ("--url", "--timeout", "--project")),
        }
        if message in safe_messages:
            safe_message = message
        elif message.startswith("unrecognized arguments:"):
            safe_message = "unrecognized or extra arguments"
        elif message.startswith("argument command: invalid choice:"):
            safe_message = "invalid command. Choose scan, check, test, suite or build-demo."
        else:
            safe_message = "invalid arguments. See --help."
        super().error(safe_message)


def http_url(value: str) -> httpx.URL:
    error = argparse.ArgumentTypeError(URL_ERROR)
    if any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in value):
        raise error
    if re.search(r'%(?![0-9a-fA-F]{2})|[\\<>"{}|`^]', value):
        raise error

    try:
        parts = urlsplit(value)
        port = parts.port
        url = httpx.URL(value)
        if parts.netloc.startswith("["):
            if not re.fullmatch(r"\[[^\]]+\](?::[0-9]+)?", parts.netloc):
                raise error
            ipaddress.IPv6Address(parts.hostname)
    except (ValueError, httpx.InvalidURL):
        raise error from None

    if (
        parts.scheme not in ("http", "https")
        or not parts.hostname
        or "@" in parts.netloc
        or "%" in parts.netloc
        or parts.netloc.endswith(":")
        or port == 0
    ):
        raise error

    if not parts.netloc.startswith("["):
        labels = url.raw_host.decode("ascii").removesuffix(".").split(".")
        label_pattern = r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?"
        if not all(re.fullmatch(label_pattern, label) for label in labels):
            raise error
    return url


def positive_timeout(value: str) -> int:
    try:
        timeout = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(TIMEOUT_ERROR) from None
    if timeout <= 0:
        raise argparse.ArgumentTypeError(TIMEOUT_ERROR)
    return timeout


def communication_failure(message: str, hint: str, *, compact: bool) -> int:
    print(message if compact else f"{message} {hint}", file=sys.stderr)
    return 1


def scan(args: argparse.Namespace, *, proxied: bool = False) -> int:
    compact = getattr(args, "compact", False)
    try:
        body = asyncio.run(fetch_openapi(args.url, args.timeout, proxied=proxied))
        operations = discover(body)
    except (DocumentFetchError, OpenAPIError) as error:
        message = str(error)
        if isinstance(error, DocumentFetchError) and error.status is not None:
            message = message.replace(
                f"HTTP {error.status}", http_status(error.status, compact=compact), 1,
            )
        print(message, file=sys.stderr)
        return 1
    except (TimeoutError, httpx.TimeoutException):
        return communication_failure(
            "OpenAPI request timed out.", "Check server responsiveness or increase --timeout.", compact=compact,
        )
    except httpx.NetworkError:
        target = "demo proxy" if proxied else "server"
        return communication_failure(
            "OpenAPI request failed.", f"Verify that the {target} is running and reachable.", compact=compact,
        )
    except (httpx.RequestError, OverflowError):
        print("OpenAPI request failed.", file=sys.stderr)
        return 1

    for line in discovery_lines(operations, compact=compact):
        print(line)
    return 0


def check(args: argparse.Namespace, *, proxied: bool = False, auth: RequestAuth | None = None) -> int:
    compact = getattr(args, "compact", False)
    try:
        if proxied:
            status, origin = get_status_and_origin(args.url, args.timeout)
            if origin == "proxy":
                print(f"Demo proxy returned {http_status(status, compact=compact)}.", file=sys.stderr)
                return 1
            if origin != "api":
                print(f"{http_status(status, compact=compact)} from an undetermined origin.", file=sys.stderr)
                return 1
        elif auth is not None:
            status = get_status(args.url, args.timeout, auth=auth)
        else:
            status = get_status(args.url, args.timeout)
    except AuthTransportError as error:
        if error.status is not None:
            print(http_status(error.status, compact=compact))
        print(f"[{error.code}] {REASONS[error.code]}", file=sys.stderr)
        return 1
    except httpx.TimeoutException:
        return communication_failure(
            "Request timed out.", "Check server responsiveness or increase --timeout.", compact=compact,
        )
    except httpx.NetworkError:
        return communication_failure(
            "Connection to the demo proxy failed." if proxied else "Connection failed.",
            "Verify that the demo proxy is running and reachable." if proxied
            else "Verify that the server is running and reachable.",
            compact=compact,
        )
    except (httpx.RequestError, OverflowError):
        print("HTTP request failed.", file=sys.stderr)
        return 1

    print(http_status(status, compact=compact))
    return 0 if 200 <= status < 300 else 1


@contextmanager
def termination_signals(cancel=None):
    requested = False

    def interrupt(signum, frame):
        nonlocal requested
        if cancel is None:
            raise KeyboardInterrupt
        if not requested:
            requested = True
            cancel()

    signals = [signal.SIGTERM]
    if hasattr(signal, "SIGBREAK"):
        signals.append(signal.SIGBREAK)
    previous = {}
    try:
        for signum in signals:
            previous[signum] = signal.signal(signum, interrupt)
        yield
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)


def run_docker_command(args: argparse.Namespace) -> int:
    try:
        from docker.credentials.errors import StoreError
        from docker.errors import BuildError, DockerException
        from requests.exceptions import RequestException

        from trialchimp.docker_environment import (
            DockerEnvironmentError,
            DockerSessionError,
            build_demo,
            run_demo,
        )
    except ModuleNotFoundError:
        print("Install the TrialChimp docker extra to use Docker.", file=sys.stderr)
        return 1

    entered = False
    test_code = None
    try:
        if args.command == "build-demo":
            print(f"Built trusted demo images: {build_demo(args.project)}")
            return 0
        with termination_signals(), run_demo(args.project) as url:
            entered = True
            if args.command == "test":
                test_code = execute_smoke(args.plan, url.copy_with(path="/"), proxied=True, selected=args.selected,
                                          confirmation=args.confirmation, policy=args.on_failure,
                                          on_result=args.results.append)
                return test_code
            if args.command == "scan":
                args.url = url.copy_with(path="/openapi.json")
                return scan(args, proxied=True)
            args.url = url
            return check(args, proxied=True)
    except (DockerEnvironmentError, DockerException, RequestException, StoreError, KeyboardInterrupt) as error:
        failure = error.primary if isinstance(error, DockerSessionError) else error
        code = 1
        cause: BaseException | None = failure
        while cause is not None and not isinstance(cause, StoreError):
            cause = cause.__cause__
        if isinstance(failure, DockerEnvironmentError):
            message = str(failure)
        elif isinstance(failure, KeyboardInterrupt):
            message = "Docker operation interrupted."
            code = 130
            if args.command == "test" and not entered:
                result = stopped_before_run(args.plan, args.selected, proxied=True)
                args.results.append(result)
                show_smoke(result)
        elif cause is not None:
            message = (
                "Docker could not access its configured credential helper. "
                "Check that the helper is installed, accessible to your account and available "
                "in this terminal's PATH (docker-credential-desktop.exe on Docker Desktop)."
            )
        elif isinstance(failure, BuildError):
            message = "Docker image build failed. Check registry access and the local Linux Engine."
        else:
            message = "Docker operation failed. Check the local Linux Engine and trusted image."
        print(message, file=sys.stderr)
        if isinstance(error, DockerSessionError):
            print(error.cleanup_failure, file=sys.stderr)
        return 130 if test_code == 130 else code


def check_target(args: argparse.Namespace) -> int:
    mode = getattr(args, "auth", None)
    if mode is None:
        return run_docker_command(args) if args.project is not None else check(args)
    try:
        validate_auth_target(args)
        with termination_signals():
            auth = prompt_auth(args.url, mode)
            try:
                return check(args, auth=auth)
            finally:
                auth.clear()
    except AuthError as error:
        print(error, file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("Execution interrupted.", file=sys.stderr)
        return 130


def validate_auth_target(args: argparse.Namespace) -> None:
    if args.project is not None or args.url is None:
        raise AuthError("[auth_request] Authentication is only supported with --url.")
    https_origin(args.url)


def scan_target(args: argparse.Namespace) -> int:
    if args.project is not None:
        return run_docker_command(args)
    return scan(args)


def execute_smoke(
    plan: SmokePlan, url: httpx.URL, *, proxied: bool = False, selected=None, confirmation=None, policy="continue",
    on_result=None, auth: RequestAuth | None = None,
) -> int:
    async def execute():
        loop = asyncio.get_running_loop()
        task = asyncio.current_task()
        # O sinal agenda o cancelamento na tarefa, sem interromper o event loop.
        with termination_signals(lambda: loop.call_soon_threadsafe(task.cancel)):
            return await run_smoke(plan, url, proxied=proxied, selected=selected, confirmation=confirmation,
                                   policy=policy, decide=failure_decision if policy == "interactive" else None, auth=auth)

    try:
        result = asyncio.run(execute())
    except (PlanError, AuthError) as error:
        print(error, file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        result = stopped_before_run(plan, selected, proxied=proxied)
    if on_result is not None:
        on_result(result)
    return show_smoke(result)


def show_smoke(result) -> int:
    for line in smoke_lines(result):
        print(line)
    if result.transport_failure is not None:
        print(f"[{result.transport_failure}] {REASONS[result.transport_failure]}", file=sys.stderr)
    if result.stop_reason in ("cancelled", "user_stopped"):
        return 130
    return 0 if result.stop_reason is None and all(case.outcome == "passed" for case in result.cases) else 1


def maybe_report(args, result, *, started_at, exit_code, document, offer):
    try:
        path = args.report
        if (path is None and offer and args.on_failure == "interactive"
                and sys.stdin.isatty() and sys.stdout.isatty()):
            path = offer_path()
        if path is None:
            return
        report = project(result, detail=args.report_detail, started_at=started_at, exit_code=exit_code,
                         policy=args.on_failure, contract_bytes=document)
        export_report(path, report)
    except (KeyboardInterrupt, EOFError):
        print("[report_cancelled] Report export cancelled.", file=sys.stderr)
    except FileExistsError:
        print("[report_exists] The destination already exists. Choose a new file.", file=sys.stderr)
    except PermissionError:
        print("[report_permission] Permission denied. Choose a writable destination.", file=sys.stderr)
    except ReportFilesystemError:
        print("[report_filesystem] Choose a local filesystem that supports hard links.", file=sys.stderr)
    except ReportDestinationError:
        print("[report_destination] Choose a valid local .json, .html, .csv or .pdf path.", file=sys.stderr)
    except ReportPdfUnavailableError:
        print('[report_pdf_unavailable] Install the PDF extra with python -m pip install -e ".[pdf]".',
              file=sys.stderr)
    except ReportRenderError:
        print("[report_render] Could not render the PDF. Choose another format to export the results.",
              file=sys.stderr)
    except (OSError, ValueError):
        print("[report_failed] Could not write the report. Check the directory and available space.", file=sys.stderr)
    else:
        print("Report saved.")


def smoke_target(args: argparse.Namespace) -> int:
    started_at = utc_now()
    mode = getattr(args, "auth", None)
    auth = None
    try:
        if mode is not None:
            validate_auth_target(args)
        cases = tuple(
            SmokeCase(method, path, int(status) if re.fullmatch(r"[0-9]{3}", status) else 0)
            for method, path, status in args.case or ()
        )
        document = None
        if args.openapi is not None:
            path = args.openapi
            if str(path).startswith(("//", "\\\\")) or not path.is_file():
                raise ContractError("contract_file")
            with path.open("rb") as stream:
                document = stream.read(MAX_DOCUMENT_BYTES + 1)
        if args.url is not None:
            validate_origin(args.url)
        args.selected = None
        args.confirmation = None
        args.on_failure = args.on_failure or ("interactive" if args.suite is not None else "continue")
        if args.suite is not None:
            if not prepare_suite(args, document):
                result = stopped_before_run(args.plan, args.selected, proxied=args.project is not None)
                code = show_smoke(result)
                maybe_report(args, result, started_at=started_at, exit_code=code, document=document, offer=False)
                return code
        else:
            if args.group or args.case_id:
                raise PlanError("Use --suite with --group or --case-id.")
            if args.on_failure == "interactive" and not sys.stdin.isatty():
                raise PlanError("[suite_confirmation] An interactive terminal is required. No cases were sent.")
            args.plan = SmokePlan(cases, args.timeout, document)
        if mode is not None:
            with termination_signals():
                auth = prompt_auth(args.url, mode)
    except OSError:
        print(f"{ContractError('contract_file')} No cases were sent.", file=sys.stderr)
        return 2
    except ContractError as error:
        case = " ".join(getattr(error, "__notes__", []))
        print(f"{case} {error} No cases were sent.".lstrip(), file=sys.stderr)
        return 2
    except (PlanError, AuthError) as error:
        print(error, file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        if hasattr(args, "plan"):
            result = stopped_before_run(args.plan, args.selected, proxied=args.project is not None)
            code = show_smoke(result)
            maybe_report(args, result, started_at=started_at, exit_code=code, document=document, offer=False)
            return code
        print("Execution interrupted before requests were sent.", file=sys.stderr)
        return 130
    args.results = []
    if args.project is not None:
        code = run_docker_command(args)
    elif auth is not None:
        try:
            code = execute_smoke(args.plan, args.url, selected=args.selected, policy=args.on_failure,
                                 on_result=args.results.append, auth=auth)
        finally:
            auth.clear()
    else:
        code = execute_smoke(args.plan, args.url, selected=args.selected, policy=args.on_failure,
                             on_result=args.results.append)
    if args.results:
        maybe_report(args, args.results[0], started_at=started_at, exit_code=code, document=document, offer=True)
    return code


def add_timeout_argument(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--timeout",
        type=positive_timeout,
        default=30,
        help="HTTP timeout in seconds (default: 30)",
    )


def main() -> int:
    package_version = version("trialchimp")
    if len(sys.argv) == 1:
        print(
            f"TrialChimp v{package_version}\n"
            "API Testing & Reliability Toolkit\n\n"
            "New to TrialChimp?\n"
            "Read the README or use --help to get started.\n\n"
            f"Documentation:\n{DOCUMENTATION_URL}",
            file=sys.stderr,
        )
        return 2

    parser = SafeArgumentParser(
        prog="trialchimp",
        description="TrialChimp: API testing and reliability toolkit",
        epilog=f"Documentation: {DOCUMENTATION_URL}",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"TrialChimp {package_version}",
        help="Show the current version",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    scan_parser = subparsers.add_parser("scan", help="Discover API endpoints from OpenAPI")
    scan_parser.set_defaults(func=scan_target)
    scan_target_group = scan_parser.add_mutually_exclusive_group(required=True)
    scan_target_group.add_argument("--url", type=http_url, help="Exact OpenAPI JSON document URL")
    scan_target_group.add_argument("--project", type=Path, help="Trusted local demo directory")
    add_timeout_argument(scan_parser)
    scan_parser.add_argument("--compact", action="store_true", help="Use concise output")

    check_parser = subparsers.add_parser("check", help="Check API availability")
    check_parser.set_defaults(func=check_target)
    target = check_parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--url", type=http_url, help="Target API URL")
    target.add_argument("--project", type=Path, help="Trusted local demo directory")
    add_timeout_argument(check_parser)
    check_parser.add_argument("--compact", action="store_true", help="Use concise output")
    check_parser.add_argument("--auth", choices=("bearer", "api-key"), help="Prompt for an HTTPS credential")

    smoke_parser = subparsers.add_parser("test", help="Run explicitly selected HTTP smoke cases")
    smoke_parser.set_defaults(func=smoke_target)
    smoke_group = smoke_parser.add_mutually_exclusive_group(required=True)
    smoke_group.add_argument("--url", type=http_url, help="Authorized HTTP or HTTPS origin")
    smoke_group.add_argument("--project", type=Path, help="Trusted local demo directory")
    source = smoke_parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--suite", type=Path, help="Local version 1 JSON suite")
    smoke_parser.add_argument("--group", action="append", default=[], help="Select a group by ID")
    smoke_parser.add_argument("--case-id", action="append", default=[], help="Select a suite case by ID")
    source.add_argument(
        "--case", action="append", nargs=3, metavar=("METHOD", "PATH", "STATUS"),
        help="GET or HEAD, an absolute path and expected HTTP status (repeat for more cases)",
    )
    add_timeout_argument(smoke_parser)
    smoke_parser.add_argument("--auth", choices=("bearer", "api-key"), help="Prompt for an HTTPS credential")
    smoke_parser.add_argument("--openapi", type=Path, help="Validate selected cases against a local OpenAPI JSON file")
    smoke_parser.add_argument("--on-failure", choices=("interactive", "continue", "fail-fast"),
                              help="Choose how to handle failed cases")
    smoke_parser.add_argument("--report", type=Path, help="Write a report to a new .json, .html, .csv or .pdf file")
    smoke_parser.add_argument("--report-detail", choices=("summary", "technical"), default="summary",
                              help="Select the detail level for the report")

    build_parser = subparsers.add_parser("build-demo", help="Build the trusted demo image")
    build_parser.set_defaults(func=run_docker_command)
    build_parser.add_argument("--project", type=Path, required=True, help="Trusted local demo directory")

    add_authoring(subparsers)
    args = parser.parse_args()
    return args.func(args)

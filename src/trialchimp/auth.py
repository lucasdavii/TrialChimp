"""Interactive, origin-bound credentials for direct API requests."""

import getpass
import logging
import sys
import warnings
from contextlib import contextmanager
from contextvars import ContextVar

import httpx

_TRANSPORT_LOGGERS = (
    "httpx", "httpcore", "httpcore.connection", "httpcore.http11", "httpcore.http2",
    "httpcore.proxy", "httpcore.socks",
)


class _LogScope:
    active = True


_log_scopes: ContextVar[tuple[_LogScope, ...]] = ContextVar("auth_log_scopes", default=())


def _allow_transport_log(record: logging.LogRecord) -> bool:
    return not any(scope.active for scope in _log_scopes.get())


@contextmanager
def private_transport_logs():
    # Filtros no logger emissor também protegem handlers instalados pelo chamador.
    for name in _TRANSPORT_LOGGERS:
        logging.getLogger(name).addFilter(_allow_transport_log)
    scope = _LogScope()
    _log_scopes.set((*_log_scopes.get(), scope))
    try:
        yield
    finally:
        # Um escopo encerrado também deixa de valer em tarefas que herdaram o contexto.
        scope.active = False
        _log_scopes.set(tuple(entry for entry in _log_scopes.get() if entry.active))


class AuthError(ValueError):
    """An authentication precondition failed before a request was sent."""


def https_origin(url: httpx.URL) -> tuple[bytes, int]:
    if url.scheme != "https" or not url.raw_host or url.userinfo or url.fragment or url.port == 0:
        raise AuthError("[auth_origin] Authentication requires an authorized HTTPS URL without credentials or fragment.")
    return url.raw_host.lower(), url.port or 443


class RequestAuth:
    __slots__ = ("_header", "_origin", "_secret")

    def __init__(self, url: httpx.URL, scheme: str, secret: str):
        self._origin = https_origin(url)
        if scheme not in ("bearer", "api-key"):
            raise AuthError("[auth_scheme] Choose bearer or api-key.")
        if not secret or len(secret) > 4096 or any(not 33 <= ord(char) <= 126 for char in secret):
            raise AuthError("[auth_credential] Enter a nonempty credential without spaces or control characters.")
        self._header = "Authorization" if scheme == "bearer" else "X-API-Key"
        self._secret = f"Bearer {secret}" if scheme == "bearer" else secret

    def clear(self) -> None:
        self._secret = ""

    def validate_origin(self, url: httpx.URL) -> None:
        if https_origin(url) != self._origin:
            raise AuthError("[auth_origin] The request destination differs from the authorized HTTPS origin.")

    @contextmanager
    def apply(self, request: httpx.Request):
        self.validate_origin(request.url)
        if (request.method not in ("GET", "HEAD") or request.headers.get_list("host") != [
            request.url.netloc.decode("ascii")
        ] or request.extensions.get("trace") is not None):
            raise AuthError("[auth_request] Authentication requires a direct GET or HEAD request.")
        if not self._secret or "Authorization" in request.headers or "X-API-Key" in request.headers:
            raise AuthError("[auth_credential] No usable credential for this request.")
        request.headers[self._header] = self._secret
        # O transporte pode registrar cabeçalhos de resposta e exceções no nível DEBUG.
        try:
            with private_transport_logs():
                yield
        finally:
            request.headers.pop(self._header, None)


def prompt_auth(url: httpx.URL, scheme: str) -> RequestAuth:
    https_origin(url)
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise AuthError("[auth_terminal] Authentication requires an interactive terminal with hidden input.")
    label = "Bearer token" if scheme == "bearer" else "API key"
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            secret = getpass.getpass(f"{label} (hidden): ")
    except (getpass.GetPassWarning, OSError, EOFError):
        pass
    else:
        return RequestAuth(url, scheme, secret)
    raise AuthError("[auth_terminal] Could not read a credential without echo.")

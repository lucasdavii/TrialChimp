import argparse

import httpx
import pytest

from trialchimp.cli import check, http_url, main
from trialchimp.http_client import get_status, get_status_and_origin


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ([], None),
        (["unknown"], None),
        (["api", "proxy"], None),
        (["api", "api"], None),
        (["api, proxy"], None),
        (["api"], "api"),
        (["proxy"], "proxy"),
    ],
)
def test_response_origin_requires_one_known_marker(values, expected):
    def handler(request):
        return httpx.Response(200, headers=[("X-TrialChimp-Origin", value) for value in values])

    result = get_status_and_origin(
        httpx.URL("http://localhost"), 1, transport=httpx.MockTransport(handler)
    )
    assert result == (200, expected)


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:8000/health",
        "https://example.test/items/1?include_details=true",
        "HTTP://127.0.0.1/health",
        "http://[::1]:8000/health",
        "https://bücher.test/",
    ],
)
def test_http_url_accepts_valid_targets(url):
    assert http_url(url) == httpx.URL(url)


@pytest.mark.parametrize(
    "url",
    [
        "//localhost/health",
        "ftp://localhost",
        "http:///health",
        "http://user:private-value@localhost/health",
        "http://localhost:65536/",
        "http://localhost:0/",
        "http://localhost:/",
        "http://localhost:port/",
        "http://[::1/",
        "http://[::1]other/",
        "http://local..host/",
        "http://local%2Fhost/",
        "http://localhost/bad%zz",
        "http://localhost/a b",
        "http://localhost/a\nb",
        "http://localhost\\other",
    ],
)
def test_http_url_rejects_malformed_or_credential_bearing_targets(url):
    with pytest.raises(argparse.ArgumentTypeError) as error:
        http_url(url)
    assert url not in str(error.value)


@pytest.mark.parametrize(("options", "expected"), [([], 30), (["--timeout", "1"], 1)])
def test_check_passes_timeout_to_get(monkeypatch, capsys, options, expected):
    def handler(request):
        assert request.method == "GET"
        assert request.url == httpx.URL("http://localhost/health?token=private-value")
        assert request.extensions["timeout"] == {
            phase: expected for phase in ("connect", "read", "write", "pool")
        }
        return httpx.Response(204)

    def controlled_get(url, timeout):
        return get_status(url, timeout, transport=httpx.MockTransport(handler))

    monkeypatch.setattr("trialchimp.cli.get_status", controlled_get)
    monkeypatch.setattr(
        "sys.argv",
        [
            "trialchimp", "check", "--compact", "--url", "http://localhost/health?token=private-value",
            *options,
        ],
    )

    assert main() == 0
    assert capsys.readouterr() == ("HTTP 204\n", "")


@pytest.mark.parametrize(
    ("error_type", "expected_message"),
    [
        (httpx.ReadTimeout, "Request timed out."),
        (httpx.ConnectTimeout, "Request timed out."),
        (httpx.ConnectError, "Connection failed."),
        (httpx.RemoteProtocolError, "HTTP request failed."),
    ],
)
def test_check_reports_transport_failures_without_echoing_url(
    monkeypatch, capsys, error_type, expected_message
):
    def handler(request):
        raise error_type(f"Failed to contact {request.url}", request=request)

    def controlled_get(url, timeout):
        return get_status(url, timeout, transport=httpx.MockTransport(handler))

    monkeypatch.setattr("trialchimp.cli.get_status", controlled_get)
    args = argparse.Namespace(
        url=httpx.URL("http://localhost/health?token=private-value"), timeout=30, compact=True,
    )

    assert check(args) == 1
    assert capsys.readouterr() == ("", f"{expected_message}\n")


def test_default_transport_requires_tls_verification(monkeypatch):
    def transport_factory(*, verify, trust_env):
        assert verify is True
        assert trust_env is False
        return httpx.MockTransport(lambda request: httpx.Response(200))

    monkeypatch.setattr(httpx, "HTTPTransport", transport_factory)
    assert get_status(httpx.URL("https://example.test/"), 30) == 200


def test_get_status_does_not_follow_redirect_or_read_body():
    class ResponseBody(httpx.SyncByteStream):
        closed = False

        def __iter__(self):
            pytest.fail("check must not read the response body")

        def close(self):
            self.closed = True

    body = ResponseBody()

    def handler(request):
        assert request.url.path == "/start"
        return httpx.Response(
            302,
            headers={"Location": "/next?token=private-value"},
            stream=body,
        )

    transport = httpx.MockTransport(handler)
    assert get_status(httpx.URL("https://example.test/start"), 1, transport=transport) == 302
    assert body.closed

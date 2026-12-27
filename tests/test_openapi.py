import argparse
import asyncio
import gzip
import json

import httpx
import pytest

from trialchimp import cli
from trialchimp.http_client import DocumentFetchError, fetch_openapi
from trialchimp.openapi import MAX_DOCUMENT_BYTES, OpenAPIError, Parameter, discover


def document(paths, **extra):
    return json.dumps({"openapi": "3.1.0", "paths": paths, **extra}).encode()


def test_discovery_merges_parameters_and_sorts_operations():
    item = {
        "parameters": [{"$ref": "#/components/parameters/term~1search"}],
        "post": {"parameters": [{"name": "term", "in": "query", "required": True}]},
        "get": {},
    }
    operations = discover(document(
        {"/z": {"get": {}}, "/a": item},
        components={"parameters": {"term/search": {"name": "term", "in": "query"}}},
    ))
    assert [(op.path, op.method, op.parameters) for op in operations] == [
        ("/a", "GET", (Parameter("query", "term", False),)),
        ("/a", "POST", (Parameter("query", "term", True),)),
        ("/z", "GET", ()),
    ]
    assert discover(b'{"openapi":"3.0.3","paths":{}}') == []


@pytest.mark.parametrize(("body", "message"), [
    (b'{"openapi":"3.1.0","paths":{},"paths":{}}', "duplicate"),
    (b'{"paths":' + b"[" * 65, "nesting"),
    (b'{"openapi":NaN}', "valid JSON"),
    (b'{"openapi":"2.0","paths":{}}', "Expected an OpenAPI"),
    (document({"/a": {"$ref": "#/paths/~1b"}}), "Path Item references"),
    (document({"/a": {"get": {"parameters": [{"$ref": "https://example.test/p"}]}}}), "local parameter"),
    (document({"/a": {"get": {"parameters": [{"$ref": "#/p"}]}}}, p={"$ref": "#/p"}), "cycle"),
    (document({"/a": {"get": {"parameters": [{"$ref": "#/missing"}]}}}), "Unresolved"),
])
def test_invalid_documents_fail_explicitly(body, message):
    with pytest.raises(OpenAPIError, match=message):
        discover(body)


def test_scan_escapes_terminal_controls(monkeypatch, capsys):
    async def fetch(*args, **kwargs):
        return document({"/a\x1b\n": {"get": {"parameters": [{"name": "x\u202ey", "in": "query"}]}}})

    monkeypatch.setattr(cli, "fetch_openapi", fetch)
    assert cli.scan(argparse.Namespace(url=httpx.URL("http://localhost"), timeout=1, compact=True)) == 0
    assert capsys.readouterr().out == 'GET "/a\\u001b\\n"\n  query "x\\u202ey" (optional)\n'


def test_explanatory_scan_uses_only_supplied_and_sanitized_descriptions(monkeypatch, capsys):
    async def fetch(*args, **kwargs):
        return document({
            "/a": {"get": {"summary": "Example\x1b https://example.test/?token=PRIVATE"}},
            "/b": {"get": {}},
        })

    monkeypatch.setattr(cli, "fetch_openapi", fetch)
    assert cli.scan(argparse.Namespace(url=httpx.URL("http://localhost"), timeout=1)) == 0
    output = capsys.readouterr().out
    assert "Discovered operations: 2" in output
    assert "No endpoints were executed." in output
    assert output.count("Description:") == 1
    assert "Example\\u001b [URL omitted]" in output
    assert "\x1b" not in output and "PRIVATE" not in output


class Stream(httpx.AsyncByteStream):
    def __init__(self, data):
        self.data = data

    async def __aiter__(self):
        for start in range(0, len(self.data), 1024):
            yield self.data[start:start + 1024]


@pytest.mark.parametrize("encoding", ["identity", "gzip"])
@pytest.mark.parametrize("extra", [0, 1])
def test_fetch_enforces_streaming_size_limit(encoding, extra):
    body = b"x" * (MAX_DOCUMENT_BYTES + extra)
    wire = gzip.compress(body) if encoding == "gzip" else body

    def handler(request):
        assert request.method == "GET" and request.url.path == "/spec.json"
        return httpx.Response(200, headers={"Content-Encoding": encoding}, stream=Stream(wire))

    request = fetch_openapi(
        httpx.URL("http://localhost/spec.json"), 5, transport=httpx.MockTransport(handler),
    )
    if extra:
        with pytest.raises(DocumentFetchError, match="size limit"):
            asyncio.run(request)
    else:
        assert asyncio.run(request) == body

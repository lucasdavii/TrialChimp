import asyncio
import zlib

import httpx

from trialchimp.openapi import MAX_DOCUMENT_BYTES


class DocumentFetchError(ValueError):
    def __init__(self, message: str, *, status: int | None = None):
        super().__init__(message)
        self.status = status


async def fetch_openapi(
    url: httpx.URL, timeout: int, *, proxied: bool = False,
    transport: httpx.AsyncBaseTransport | None = None,
) -> bytes:
    request = httpx.Request(
        "GET", url, headers={"Accept": "application/json", "Accept-Encoding": "gzip"},
        extensions={"timeout": httpx.Timeout(timeout).as_dict()},
    )
    if transport is None:
        transport = httpx.AsyncHTTPTransport(verify=True, trust_env=False)
    async with asyncio.timeout(timeout), transport:
        response = await transport.handle_async_request(request)
        try:
            if proxied:
                origin = response_origin(response.headers)
                if origin == "proxy":
                    raise DocumentFetchError(
                        f"Demo proxy returned HTTP {response.status_code}.", status=response.status_code,
                    )
                if origin != "api":
                    raise DocumentFetchError(
                        f"HTTP {response.status_code} from an undetermined origin.", status=response.status_code,
                    )
            if not 200 <= response.status_code < 300:
                raise DocumentFetchError(
                    f"OpenAPI request returned HTTP {response.status_code}.", status=response.status_code,
                )
            return await _read_document(response)
        finally:
            await response.aclose()


async def _read_document(response: httpx.Response) -> bytes:
    encoding = response.headers.get("Content-Encoding", "identity").strip().lower()
    if encoding not in ("identity", "gzip"):
        raise DocumentFetchError("Unsupported OpenAPI response compression.")
    decoder = zlib.decompressobj(16 + zlib.MAX_WBITS) if encoding == "gzip" else None
    body = bytearray()
    received = 0
    try:
        async for chunk in response.aiter_raw(chunk_size=65536):
            received += len(chunk)
            if received > MAX_DOCUMENT_BYTES:
                raise DocumentFetchError("The OpenAPI response exceeds the size limit.")
            if decoder is not None:
                chunk = decoder.decompress(chunk, MAX_DOCUMENT_BYTES - len(body) + 1)
            if len(body) + len(chunk) > MAX_DOCUMENT_BYTES:
                raise DocumentFetchError("The OpenAPI response exceeds the size limit.")
            body.extend(chunk)
        if decoder is not None and (not decoder.eof or decoder.unused_data):
            raise DocumentFetchError("Invalid compressed OpenAPI response.")
    except zlib.error:
        raise DocumentFetchError("Invalid compressed OpenAPI response.") from None
    return bytes(body)


def response_origin(headers: httpx.Headers) -> str | None:
    values = headers.get_list("X-TrialChimp-Origin")
    if len(values) == 1 and values[0] in ("api", "proxy"):
        return values[0]
    return None


def get_status(
    url: httpx.URL, timeout: int, *, transport: httpx.BaseTransport | None = None
) -> int:
    return get_status_and_origin(url, timeout, transport=transport)[0]


def get_status_and_origin(
    url: httpx.URL, timeout: int, *, transport: httpx.BaseTransport | None = None
) -> tuple[int, str | None]:
    request = httpx.Request(
        "GET",
        url,
        extensions={"timeout": httpx.Timeout(timeout).as_dict()},
    )
    if transport is None:
        transport = httpx.HTTPTransport(verify=True, trust_env=False)

    # Envia uma única requisição, sem seguir redirecionamentos nem ler o corpo.
    # O acesso direto ao transporte também evita o log de URLs do cliente HTTPX.
    with transport:
        response = transport.handle_request(request)
        try:
            return response.status_code, response_origin(response.headers)
        finally:
            response.close()

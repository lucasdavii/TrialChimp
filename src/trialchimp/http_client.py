import httpx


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

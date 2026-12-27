import asyncio

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import JSONResponse

app = FastAPI(title="TrialChimp Demo API")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/items/{item_id}")
def read_item(item_id: int, include_details: bool = False) -> dict[str, int | str]:
    if include_details:
        return {"id": item_id, "details": "Demo item"}
    return {"id": item_id}


@app.post("/echo/{item_id}")
def echo(item_id: int, body: dict, details: str, x_demo_header: str = Header()) -> JSONResponse:
    response = JSONResponse(
        {"id": item_id, "details": details, "body": body, "header": x_demo_header},
        headers={"X-Demo-Reply": "echo"},
    )
    # Valores sintéticos para verificar que o proxy controla o marcador reservado.
    response.headers.append("X-TrialChimp-Origin", "proxy")
    response.headers.append("X-TrialChimp-Origin", "unknown")
    return response


@app.get("/errors/500")
def demo_error() -> None:
    raise HTTPException(
        status_code=500, detail="Controlled demo error", headers={"X-TrialChimp-Origin": "proxy"},
    )


@app.get("/slow")
async def slow() -> dict[str, str]:
    await asyncio.sleep(7)
    return {"status": "ok"}

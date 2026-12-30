import asyncio

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

app = FastAPI(title="TrialChimp Demo API")
registrations: set[str] = set()


class Registration(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    username: str = Field(min_length=3, max_length=32)


def registration_response(result: str, description: str) -> dict:
    return {
        "description": description,
        "content": {"application/json": {"schema": {
            "type": "object",
            "required": ["result"],
            "additionalProperties": False,
            "properties": {"result": {"type": "string", "enum": [result]}},
        }}},
    }


@app.post(
    "/registrations",
    status_code=201,
    description="Create a synthetic username once per demo process. Usernames are case-sensitive.",
    openapi_extra={"requestBody": {"required": True, "content": {
        "application/json": {"schema": Registration.model_json_schema()},
    }}},
    responses={
        201: registration_response("created", "A new username was registered."),
        409: registration_response("duplicate", "The username already exists."),
        422: registration_response("invalid", "Expected only a username string of 3 to 32 characters."),
    },
)
async def create_registration(request: Request) -> JSONResponse:
    try:
        registration = Registration.model_validate(await request.json())
    except (ValueError, ValidationError, RecursionError):
        return JSONResponse({"result": "invalid"}, status_code=422)
    if registration.username in registrations:
        return JSONResponse({"result": "duplicate"}, status_code=409)
    registrations.add(registration.username)
    return JSONResponse({"result": "created"}, status_code=201)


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

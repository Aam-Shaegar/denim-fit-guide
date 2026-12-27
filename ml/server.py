import hmac
import os
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, Header
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from fit.domain.features import MAX_CANDIDATES, SCHEMA, Features
from fit.domain.fit import FitPolicy, FitScore
from ml.scoring import Bundle, file_digest


class Batch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_id: str
    policy: str
    version: str
    items: list[Features] = Field(min_length=1, max_length=MAX_CANDIDATES)


class Version(BaseModel):
    schema_id: str
    policy: str
    version: str


class Response(Version):
    scores: list[FitScore]


class Failure(BaseModel):
    code: str


def application(path: Path, key: str, digest: str) -> FastAPI:
    if len(key) < 32 or not hmac.compare_digest(file_digest(path / "release.json"), digest):
        raise ValueError("manifest or key")
    bundle = Bundle(path)
    api = FastAPI(title="Denim scorer", version="1.0.0")

    @api.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        return JSONResponse({"code": "features"}, 422)

    @api.get("/ready", response_model=Version)
    def ready():
        return {"version": bundle.info["version"], "schema_id": SCHEMA, "policy": FitPolicy.version}

    @api.post(
        "/score",
        response_model=Response,
        responses={
            422: {"model": Failure},
            403: {"model": Failure},
            409: {"model": Failure},
        },
    )
    def score(batch: Batch, x_model_key: Annotated[str, Header()]):
        if not hmac.compare_digest(key.encode(), x_model_key.encode()):
            return JSONResponse({"code": "model_key"}, 403)
        if (
            batch.schema_id != SCHEMA
            or batch.version != bundle.info["version"]
            or batch.policy != FitPolicy.version
        ):
            return JSONResponse({"code": "incompatible"}, 409)
        if len({f.sku for f in batch.items}) != len(batch.items):
            return JSONResponse({"code": "duplicates"}, 422)
        return ready() | {"scores": bundle.score(batch.items)}

    return api


def app():
    return application(
        Path(os.environ["TF_MODEL_PATH"]),
        Path(os.environ["TF_MODEL_KEY_FILE"]).read_text().strip(),
        os.environ["TF_MANIFEST_SHA256"],
    )

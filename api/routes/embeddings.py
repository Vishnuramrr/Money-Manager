"""Generate one local embedding without accessing the ledger or Ollama."""

from typing import Annotated, Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, StringConstraints

from api.exception_handlers import error_response
from core.embedding_assets import MODEL_ID
from core.embeddings import CPU_PROVIDER, DIMENSIONS, MAX_TEXT_LENGTH, EmbeddingBusy, EmbeddingUnavailable

router = APIRouter(tags=["Embeddings"])


class EmbeddingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=MAX_TEXT_LENGTH)]


class EmbeddingResponse(BaseModel):
    model: str
    dimensions: Literal[384]
    provider: Literal["CPUExecutionProvider"]
    embedding: list[float]


@router.post("/embeddings", response_model=EmbeddingResponse)
def embed(body: EmbeddingRequest, request: Request):
    try:
        vector = request.app.state.embeddings.embed(body.text)
    except EmbeddingBusy as error:
        return error_response(429, "embedding_busy", str(error), headers={"Retry-After": "1"})
    except EmbeddingUnavailable as error:
        return error_response(503, "embedding_unavailable", str(error))
    return {"model": MODEL_ID, "dimensions": DIMENSIONS, "provider": CPU_PROVIDER, "embedding": vector}

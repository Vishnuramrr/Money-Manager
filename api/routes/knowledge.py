"""Local knowledge-document management and semantic search."""

from typing import Annotated

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StringConstraints, field_validator

from api.exception_handlers import error_response
from core.embeddings import MAX_TEXT_LENGTH, EmbeddingBusy, EmbeddingUnavailable
from core.knowledge import CONTENT_HASH, DocumentConflict, DocumentMissing, KnowledgeUnavailable

router = APIRouter(prefix="/knowledge", tags=["Knowledge"])

DocumentID = Annotated[str, StringConstraints(strict=True, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}$")]
Passage = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=MAX_TEXT_LENGTH)]
MetaKey = Annotated[str, StringConstraints(min_length=1, max_length=80)]
MetaText = Annotated[str, StringConstraints(strict=True, max_length=500)]
MetaInt = Annotated[int, Field(strict=True, ge=-(2**63), le=2**63 - 1)]
MetaFloat = Annotated[float, Field(strict=True, allow_inf_nan=False)]
Metadata = Annotated[dict[MetaKey, MetaText | StrictBool | MetaInt | MetaFloat], Field(max_length=24)]


class KnowledgeInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DocumentBody(KnowledgeInput):
    content: Passage
    metadata: Metadata = Field(default_factory=dict)

    @field_validator("metadata")
    @classmethod
    def reject_internal_metadata(cls, values):
        if CONTENT_HASH in values:
            raise ValueError("The content checksum key is reserved.")
        return values


class DocumentCreate(DocumentBody):
    id: DocumentID


class Document(DocumentCreate):
    pass


class SearchRequest(KnowledgeInput):
    query: Passage
    limit: int = Field(default=5, strict=True, ge=1, le=20)


class SearchMatch(Document):
    distance: float = Field(ge=0, le=2, allow_inf_nan=False)
    similarity: float = Field(ge=-1, le=1, allow_inf_nan=False)


class SearchResponse(BaseModel):
    results: list[SearchMatch]


async def knowledge_error(request, error):
    mapping = {
        DocumentConflict: (409, "document_conflict"),
        DocumentMissing: (404, "document_not_found"),
        KnowledgeUnavailable: (503, "knowledge_unavailable"),
        EmbeddingUnavailable: (503, "embedding_unavailable"),
        EmbeddingBusy: (429, "embedding_busy"),
    }
    status, code = mapping[type(error)]
    headers = {"Retry-After": "1"} if status == 429 else None
    return error_response(status, code, str(error), headers=headers)


@router.post("/documents", response_model=Document, status_code=201)
def add(body: DocumentCreate, request: Request):
    request.app.state.knowledge.add(body.id, body.content, body.metadata, request.app.state.embeddings.embed)
    return body


@router.get("/documents/{document_id}", response_model=Document)
def get(document_id: DocumentID, request: Request):
    return request.app.state.knowledge.get(document_id)


@router.put("/documents/{document_id}", response_model=Document)
def update(document_id: DocumentID, body: DocumentBody, request: Request):
    request.app.state.knowledge.update(document_id, body.content, body.metadata, request.app.state.embeddings.embed)
    return {"id": document_id, **body.model_dump()}


@router.delete("/documents/{document_id}", status_code=204)
def delete(document_id: DocumentID, request: Request):
    request.app.state.knowledge.delete(document_id)
    return Response(status_code=204)


@router.post("/search", response_model=SearchResponse)
def search(body: SearchRequest, request: Request):
    results = request.app.state.knowledge.search(body.query, body.limit, request.app.state.embeddings.embed)
    return {"results": results}

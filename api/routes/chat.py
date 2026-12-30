"""Expose the local read-only financial assistant."""

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from api.exception_handlers import error_response
from core.ollama_chat import ChatBusy, GenerationFailed, GenerationTimeout, InsufficientMemory, OllamaUnavailable

router = APIRouter(prefix="/ai", tags=["Local AI"])

Question = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=600)]
TurnText = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=500)]


ReportingMonth = Annotated[str, StringConstraints(strict=True, pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])-01$")]


class ConversationTurn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["user", "assistant"]
    content: TurnText
    reporting_month: ReportingMonth | None = None
    ledger_question: TurnText | None = None

    @model_validator(mode="after")
    def validate_ledger_context(self):
        if self.reporting_month is None and self.ledger_question is None:
            return self
        if self.role != "assistant" or self.reporting_month is None or self.ledger_question is None:
            raise ValueError("A ledger context needs an assistant turn, reporting month, and ledger question.")
        date.fromisoformat(self.reporting_month)
        return self


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: Question
    conversation_context: list[ConversationTurn] = Field(default_factory=list, max_length=4)


class ChatSource(BaseModel):
    id: str
    quote: str
    similarity: float = Field(ge=0, le=1, allow_inf_nan=False)
    metadata: dict[str, str | int | float | bool]


class LedgerFact(BaseModel):
    label: str
    amount_minor: str | None
    reporting_month: str | None = None
    transaction_date: str | None = None


class ChatMetadata(BaseModel):
    answer_kind: Literal["ledger", "knowledge", "clarification"]
    ledger_question: str | None = None
    currency: Literal["INR"] | None = None
    numbers_only: bool | None = None
    reporting_month: str | None = None
    reporting_months: list[str] | None = None
    balance_as_of: str | None = None
    ledger_facts: list[LedgerFact] | None = None
    relevance_threshold: float | None = None
    candidate_count: int | None = None
    evidence_count: int | None = None
    generation_method: Literal["ollama", "retrieval"] | None = None
    memory_limited: bool | None = None
    model: str | None = None
    context_tokens: int | None = None
    model_warm: bool | None = None
    available_memory_before_mib: int | None = None
    available_memory_after_mib: int | None = None
    total_duration_ms: float | None = None
    load_duration_ms: float | None = None
    eval_duration_ms: float | None = None
    generated_tokens: int | None = None
    tokens_per_second: float | None = None


class ChatResponse(BaseModel):
    status: Literal["ok", "insufficient_context", "clarification_required"]
    answer: str
    sources: list[ChatSource]
    metadata: ChatMetadata


async def chat_error(request, error):
    cases = {
        ChatBusy: (429, "chat_busy"),
        OllamaUnavailable: (503, "ollama_unavailable"),
        GenerationTimeout: (504, "generation_timeout"),
        GenerationFailed: (502, "generation_failed"),
        InsufficientMemory: (503, "insufficient_memory"),
    }
    status, code = cases.get(type(error), (502, "generation_failed"))
    headers = {"Retry-After": "2"} if status == 429 else None
    return error_response(status, code, str(error), headers=headers)


@router.post("/chat", response_model=ChatResponse, response_model_exclude_unset=True)
def answer(body: ChatRequest, request: Request):
    state = request.app.state
    history = [turn.model_dump(exclude_none=True) for turn in body.conversation_context]
    return state.rag.answer(body.question, history, finance=state.finance_service,
                            knowledge=state.knowledge, embeddings=state.embeddings)

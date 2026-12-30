"""Local-only HTTP entry point for Smart Finance AI."""

from os import environ

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from starlette.exceptions import HTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware

from api import exception_handlers as handlers
from api.routes import insights, chat, dashboard, embeddings, knowledge, ledger, voice
from core.embeddings import LOCAL_EMBEDDINGS, EmbeddingBusy, EmbeddingUnavailable
from core.errors import FinanceError
from core.finance_service import FinanceService
from core.knowledge import LOCAL_KNOWLEDGE, KnowledgeError
from core.ollama_chat import ChatError
from core.rag import LOCAL_RAG
from core.voice import VoiceError, VoiceService
from database.connection import DEFAULT_PATH

LOCAL_VOICE = VoiceService()
LOCAL_FRONTENDS = ("http://127.0.0.1:5173", "http://localhost:5173")


def create_app(service: FinanceService | None = None, *, embedding_runtime=None, knowledge_store=None, rag_service=None, voice_service=None):
    app = FastAPI(title="Smart Finance AI", version="0.5.0")
    app.state.finance_service = service if service is not None else FinanceService(
        environ.get("SMART_FINANCE_DATABASE") or DEFAULT_PATH
    )
    app.state.embeddings = embedding_runtime if embedding_runtime is not None else LOCAL_EMBEDDINGS

    app.state.knowledge = knowledge_store if knowledge_store is not None else LOCAL_KNOWLEDGE

    app.state.rag = rag_service if rag_service is not None else LOCAL_RAG
    app.state.voice = voice_service if voice_service is not None else LOCAL_VOICE

    @app.middleware("http")
    async def reject_cross_site_writes(request: Request, call_next):
        origin = request.headers.get("origin")
        allowed_origins = (*LOCAL_FRONTENDS, str(request.base_url).rstrip("/"))
        if request.method in ("POST", "PUT", "PATCH", "DELETE") and origin is not None and origin not in allowed_origins:
            return handlers.error_response(403, "origin_not_allowed", "Use the local React application.")
        return await call_next(request)

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    app.add_middleware(CORSMiddleware, allow_origins=LOCAL_FRONTENDS,
                       allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                       allow_headers=["Content-Type", "Idempotency-Key"])
    app.add_exception_handler(FinanceError, handlers.domain_error)
    for error in (KnowledgeError, EmbeddingBusy, EmbeddingUnavailable):
        app.add_exception_handler(error, knowledge.knowledge_error)
    app.add_exception_handler(ChatError, chat.chat_error)
    app.add_exception_handler(VoiceError, voice.voice_error)
    app.add_exception_handler(RequestValidationError, handlers.validation_error)
    app.add_exception_handler(HTTPException, handlers.http_error)
    app.add_exception_handler(Exception, handlers.unexpected_error)
    app.include_router(dashboard.router, prefix="/api")
    app.include_router(ledger.router, prefix="/api")
    app.include_router(embeddings.router, prefix="/api")
    app.include_router(knowledge.router, prefix="/api")
    app.include_router(chat.router, prefix="/api")
    app.include_router(voice.router, prefix="/api")
    app.include_router(insights.router, prefix="/api")
    return app


app = create_app()

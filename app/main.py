"""FastAPI-приложение Triage API."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.classifier import Classifier
from app.config import settings
from app.db import add_event, get_ticket, init_db, insert_ticket, list_tickets, stats
from app.llm import LLMClient
from app.rate_limit import RateLimiter
from app.schemas import ClassifyRequest, ClassifyResponse, TicketOut

logging.basicConfig(
    level=settings.log_level,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("triage")


LLM_UNSET = object()


def create_app(
    db_path: Path | str | None = None,
    llm: LLMClient | None | object = LLM_UNSET,
    limiter: RateLimiter | None = None,
) -> FastAPI:
    """llm=LLM_UNSET — взять из настроек; llm=None — принудительно работать на правилах."""
    db = Path(db_path or settings.db_path)
    init_db(db)

    if llm is LLM_UNSET:
        llm = None
        if settings.llm_configured:
            llm = LLMClient(
                api_key=settings.api_key,
                base_url=settings.base_url,
                model=settings.chat_model,
                timeout=settings.llm_timeout,
            )

    classifier = Classifier(db, llm)
    rate_limiter = limiter or RateLimiter(db, settings.rate_limit_per_minute)

    app = FastAPI(
        title="Triage API",
        version="1.0.0",
        description=(
            "Классификация обращений в поддержку через LLM: категория, приоритет, "
            "черновик ответа, лимиты и история."
        ),
    )

    @app.exception_handler(RequestValidationError)
    async def validation_handler(request, exc: RequestValidationError):
        problems = []
        for item in exc.errors()[:5]:
            field = ".".join(str(part) for part in item.get("loc", ()) if part != "body")
            problems.append(f"{field or 'запрос'}: {item.get('msg')}")
        return JSONResponse(status_code=400, content={"error": "; ".join(problems)})

    @app.post("/classify", response_model=ClassifyResponse)
    def classify(payload: ClassifyRequest) -> ClassifyResponse:
        allowed, retry_after = rate_limiter.check(payload.client_id)
        if not allowed:
            add_event(db, "rate_limited", payload.client_id)
            logger.info(json.dumps(
                {"event": "rate_limited", "client_id": payload.client_id, "retry_after": retry_after},
                ensure_ascii=False,
            ))
            raise HTTPException(
                status_code=429,
                detail=f"слишком много запросов, повторите через {retry_after} с",
                headers={"Retry-After": str(retry_after)},
            )

        result = classifier.classify(payload.message)
        answer = result.answer

        ticket_id = insert_ticket(
            db,
            {
                "client_id": payload.client_id,
                "message": payload.message,
                "category": answer.category,
                "confidence": answer.confidence,
                "priority": answer.priority,
                "needs_human": answer.needs_human,
                "draft_reply": answer.draft_reply,
                "source": result.source,
                "latency_ms": result.latency_ms,
                "prompt_tokens": result.usage.get("prompt_tokens", 0),
                "completion_tokens": result.usage.get("completion_tokens", 0),
            },
        )

        logger.info(json.dumps(
            {
                "event": "classified",
                "ticket_id": ticket_id,
                "client_id": payload.client_id,
                "category": answer.category,
                "source": result.source,
                "latency_ms": result.latency_ms,
            },
            ensure_ascii=False,
        ))

        return ClassifyResponse(
            id=ticket_id,
            category=answer.category,
            confidence=answer.confidence,
            priority=answer.priority,
            needs_human=answer.needs_human,
            draft_reply=answer.draft_reply,
            source=result.source,
            latency_ms=result.latency_ms,
            tokens={
                "prompt": result.usage.get("prompt_tokens", 0),
                "completion": result.usage.get("completion_tokens", 0),
            },
        )

    @app.get("/tickets", response_model=list[TicketOut])
    def tickets(
        client_id: str | None = Query(default=None, max_length=64),
        limit: int = Query(default=20, ge=1, le=100),
    ) -> list[TicketOut]:
        rows = list_tickets(db, client_id, limit)
        return [TicketOut(**row) for row in rows]

    @app.get("/tickets/{ticket_id}", response_model=TicketOut)
    def ticket(ticket_id: int) -> TicketOut:
        row = get_ticket(db, ticket_id)
        if row is None:
            raise HTTPException(status_code=404, detail=f"обращение {ticket_id} не найдено")
        return TicketOut(**row)

    @app.get("/stats")
    def stats_endpoint() -> dict:
        return stats(db)

    @app.get("/health")
    def health() -> dict:
        try:
            init_db(db)
            db_ok = True
        except Exception:  # noqa: BLE001
            logger.exception("проверка базы не прошла")
            db_ok = False

        return {
            "status": "ok" if db_ok else "degraded",
            "db": "ok" if db_ok else "fail",
            "llm_configured": bool(settings.llm_configured),
            "llm_model": settings.chat_model,
            "rate_limit_per_minute": rate_limiter.limit,
            "version": "1.0.0",
        }

    return app


app = create_app()
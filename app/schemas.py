"""Схемы запросов и ответов."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

CATEGORIES = ("payment", "account", "tech", "refund", "other")
PRIORITIES = ("low", "normal", "high", "urgent")

Category = Literal["payment", "account", "tech", "refund", "other"]
Priority = Literal["low", "normal", "high", "urgent"]


class ClassifyRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    client_id: str = Field(min_length=3, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    message: str = Field(min_length=1, max_length=2000)

    @field_validator("message")
    @classmethod
    def message_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("сообщение не может быть пустым")
        return value


class LLMAnswer(BaseModel):
    """Строгий ответ модели: всё, что не проходит — повод для fallback."""

    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    category: Category
    confidence: float = Field(ge=0, le=1)
    priority: Priority
    needs_human: bool
    draft_reply: str = Field(min_length=20, max_length=600)


class TicketOut(BaseModel):
    id: int
    client_id: str
    message: str
    category: str
    confidence: float
    priority: str
    needs_human: bool
    draft_reply: str
    source: str
    latency_ms: int
    created_at: str


class ClassifyResponse(BaseModel):
    id: int
    category: str
    confidence: float
    priority: str
    needs_human: bool
    draft_reply: str
    source: str
    latency_ms: int
    tokens: dict
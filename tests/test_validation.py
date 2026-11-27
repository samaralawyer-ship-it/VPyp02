"""Тесты схем запроса."""

import pytest
from pydantic import ValidationError

from app.schemas import ClassifyRequest, LLMAnswer


def test_valid_request():
    request = ClassifyRequest(client_id="user_123", message="Не приходит код")
    assert request.client_id == "user_123"


@pytest.mark.parametrize("client_id", ["ab", "a" * 65, "юзер", "user id", "user.id"])
def test_bad_client_id(client_id):
    with pytest.raises(ValidationError):
        ClassifyRequest(client_id=client_id, message="текст")


@pytest.mark.parametrize("message", ["", "   ", "x" * 2001])
def test_bad_message(message):
    with pytest.raises(ValidationError):
        ClassifyRequest(client_id="user_1", message=message)


def test_extra_field_forbidden():
    with pytest.raises(ValidationError):
        ClassifyRequest(client_id="user_1", message="текст", extra="лишнее")


@pytest.mark.parametrize(
    "payload",
    [
        {"category": "spam", "confidence": 0.5, "priority": "low", "needs_human": False,
         "draft_reply": "Здравствуйте! Уточните, пожалуйста, детали обращения."},
        {"category": "tech", "confidence": 2, "priority": "low", "needs_human": False,
         "draft_reply": "Здравствуйте! Уточните, пожалуйста, детали обращения."},
        {"category": "tech", "confidence": 0.5, "priority": "low", "needs_human": False,
         "draft_reply": "коротко"},
    ],
)
def test_llm_schema_rejects_bad_answers(payload):
    with pytest.raises(ValidationError):
        LLMAnswer(**payload)
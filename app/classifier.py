"""Классификатор: LLM с откатом на правила по ключевым словам."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from pathlib import Path

from app.db import add_event
from app.llm import LLMClient, LLMError
from app.schemas import LLMAnswer

logger = logging.getLogger(__name__)

RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("refund", ("возврат", "верните деньг", "вернуть деньг", "отмена заказ", "отменить заказ",
                "отказ от подписк", "refund", "money back")),
    ("payment", ("оплат", "платеж", "платёж", "списан", "списание", "списали", "списыва", "счет", "счёт", "чек",
                 "картой", "подписк", "тариф", "invoice", "payment")),
    ("account", ("вход", "войти", "пароль", "логин", "аккаунт", "доступ", "блокиров",
                 "авториз", "смс-код", "sms", "login", "password")),
    ("tech", ("ошибк", "ошибка 500", "не работает", "падает", "зависа", "баг", "глючит",
              "не грузит", "вылетает", "не открывается", "error", "bug", "crash")),
)

DRAFT_REPLIES = {
    "refund": (
        "Здравствуйте! Мы получили запрос на возврат. Уточните, пожалуйста, номер заказа "
        "и дату оплаты — передам обращение специалисту, он свяжется с вами."
    ),
    "payment": (
        "Здравствуйте! Проверим начисления по вашему аккаунту. Пришлите, пожалуйста, "
        "дату и сумму списания — этого достаточно, чтобы начать проверку."
    ),
    "account": (
        "Здравствуйте! Поможем восстановить доступ. Попробуйте восстановить пароль по ссылке "
        "на странице входа, а если письмо не приходит — напишите нам, проверим вручную."
    ),
    "tech": (
        "Здравствуйте! Спасибо, что сообщили о проблеме. Уточните, пожалуйста, устройство и "
        "время, когда появилась ошибка, — передадим разработчикам для проверки."
    ),
    "other": (
        "Здравствуйте! Спасибо за обращение. Опишите, пожалуйста, ситуацию подробнее, "
        "и мы подскажем, что можно сделать."
    ),
}

PRIORITY_BY_CATEGORY = {
    "refund": "high",
    "account": "high",
    "tech": "high",
    "payment": "normal",
    "other": "low",
}


def rule_based(message: str) -> LLMAnswer:
    """Определить категорию по ключевым словам — работает без модели."""
    text = (message or "").lower()
    category = "other"
    for name, keywords in RULES:
        if any(keyword in text for keyword in keywords):
            category = name
            break

    needs_human = category == "refund" or "жалоб" in text or "суд" in text
    return LLMAnswer(
        category=category,
        confidence=0.55,
        priority=PRIORITY_BY_CATEGORY[category],
        needs_human=needs_human,
        draft_reply=DRAFT_REPLIES[category],
    )


@dataclass
class ClassifyResult:
    answer: LLMAnswer
    source: str
    latency_ms: int
    usage: dict = field(default_factory=dict)
    error: str = ""


class Classifier:
    """Главный сценарий: пробуем модель, при сбое — правила."""

    def __init__(self, db_path: Path | str, llm: LLMClient | None = None) -> None:
        self.db_path = db_path
        self.llm = llm

    def classify(self, message: str) -> ClassifyResult:
        started = time.perf_counter()

        if self.llm is not None:
            try:
                answer, usage = self.llm.classify(message)
                latency = int((time.perf_counter() - started) * 1000)
                return ClassifyResult(answer=answer, source="llm", latency_ms=latency, usage=usage)
            except LLMError as exc:
                logger.warning("модель не справилась: %s", exc)
                add_event(self.db_path, "llm_error", str(exc))

        answer = rule_based(message)
        latency = int((time.perf_counter() - started) * 1000)
        return ClassifyResult(answer=answer, source="fallback", latency_ms=latency)
"""Тесты классификатора и правил."""

import pytest

from app.classifier import Classifier, rule_based
from app.db import init_db, stats
from app.llm import LLMError
from app.schemas import LLMAnswer


@pytest.fixture()
def db_path(tmp_path):
    path = tmp_path / "triage.db"
    init_db(path)
    return path


@pytest.mark.parametrize(
    "message,expected",
    [
        ("Хочу вернуть деньги за заказ", "refund"),
        ("Списали деньги дважды, почему?", "payment"),
        ("Не могу войти в аккаунт, пароль не подходит", "account"),
        ("Сайт падает с ошибкой 500", "tech"),
        ("Подскажите, как поменять язык интерфейса", "other"),
    ],
)
def test_rules_cover_categories(message, expected):
    assert rule_based(message).category == expected


def test_rule_marks_refund_as_human():
    answer = rule_based("Оформите возврат, пожалуйста")
    assert answer.category == "refund"
    assert answer.needs_human is True
    assert answer.priority == "high"


def test_rule_draft_is_long_enough():
    answer = rule_based("что-то непонятное")
    assert 20 <= len(answer.draft_reply) <= 600


class FakeLLM:
    def __init__(self, answer=None, error=None):
        self.answer = answer
        self.error = error
        self.calls = 0

    def classify(self, message):
        self.calls += 1
        if self.error:
            raise self.error
        return self.answer, {"prompt_tokens": 100, "completion_tokens": 40}


def test_classifier_uses_llm(db_path):
    fake = FakeLLM(
        answer=LLMAnswer(
            category="tech",
            confidence=0.9,
            priority="high",
            needs_human=False,
            draft_reply="Здравствуйте! Уточните устройство и время ошибки, передадим разработчикам.",
        )
    )
    result = Classifier(db_path, fake).classify("Не работает кнопка оплаты")

    assert result.source == "llm"
    assert result.answer.category == "tech"
    assert result.usage["prompt_tokens"] == 100
    assert fake.calls == 1


def test_classifier_falls_back_on_llm_error(db_path):
    fake = FakeLLM(error=LLMError("таймаут"))
    result = Classifier(db_path, fake).classify("Хочу вернуть деньги")

    assert result.source == "fallback"
    assert result.answer.category == "refund"
    events = stats(db_path)["events"]
    assert events.get("llm_error") == 1


def test_classifier_without_llm(db_path):
    result = Classifier(db_path, None).classify("Не приходит смс-код")
    assert result.source == "fallback"
    assert result.answer.category == "account"
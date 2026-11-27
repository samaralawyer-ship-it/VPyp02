"""Тесты HTTP-контрактов."""

import pytest
from fastapi.testclient import TestClient

from app.db import init_db
from app.llm import LLMError
from app.main import create_app
from app.rate_limit import RateLimiter
from app.schemas import LLMAnswer

GOOD_ANSWER = LLMAnswer(
    category="account",
    confidence=0.93,
    priority="high",
    needs_human=False,
    draft_reply="Здравствуйте! Восстановите пароль по ссылке на странице входа, и доступ вернётся.",
)


class FakeLLM:
    def __init__(self, answer=GOOD_ANSWER, error=None):
        self.answer = answer
        self.error = error
        self.calls = 0

    def classify(self, message):
        self.calls += 1
        if self.error:
            raise self.error
        return self.answer, {"prompt_tokens": 120, "completion_tokens": 45}


@pytest.fixture()
def client(tmp_path):
    db = tmp_path / "api.db"
    init_db(db)
    app = create_app(db_path=db, llm=FakeLLM(), limiter=RateLimiter(db, 20))
    with TestClient(app) as test_client:
        test_client.db_path = db
        yield test_client


@pytest.fixture()
def fallback_client(tmp_path):
    db = tmp_path / "fb.db"
    init_db(db)
    app = create_app(db_path=db, llm=FakeLLM(error=LLMError("503")), limiter=RateLimiter(db, 20))
    with TestClient(app) as test_client:
        test_client.db_path = db
        yield test_client


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["db"] == "ok"


def test_classify_ok(client):
    response = client.post("/classify", json={"client_id": "user_1", "message": "Не могу войти"})
    assert response.status_code == 200

    body = response.json()
    assert body["category"] == "account"
    assert body["source"] == "llm"
    assert body["draft_reply"]
    assert body["tokens"]["prompt"] == 120
    assert isinstance(body["id"], int)


def test_classify_fallback_when_llm_fails(fallback_client):
    response = fallback_client.post(
        "/classify", json={"client_id": "user_2", "message": "Хочу вернуть деньги за тур"}
    )
    assert response.status_code == 200

    body = response.json()
    assert body["source"] == "fallback"
    assert body["category"] == "refund"
    assert body["needs_human"] is True


@pytest.mark.parametrize("payload", [
    {"client_id": "ab", "message": "текст"},
    {"client_id": "user_1", "message": ""},
    {"client_id": "user 1", "message": "текст"},
])
def test_classify_validation_400(client, payload):
    response = client.post("/classify", json=payload)
    assert response.status_code == 400
    assert "error" in response.json()


def test_rate_limit_429(tmp_path):
    db = tmp_path / "limit.db"
    init_db(db)
    app = create_app(db_path=db, llm=FakeLLM(), limiter=RateLimiter(db, limit_per_minute=2))
    with TestClient(app) as client:
        assert client.post("/classify", json={"client_id": "fast", "message": "раз"}).status_code == 200
        assert client.post("/classify", json={"client_id": "fast", "message": "два"}).status_code == 200

        blocked = client.post("/classify", json={"client_id": "fast", "message": "три"})
        assert blocked.status_code == 429
        assert "Retry-After" in blocked.headers
        assert int(blocked.headers["Retry-After"]) > 0

        other = client.post("/classify", json={"client_id": "slow", "message": "три"})
        assert other.status_code == 200


def test_tickets_history(client):
    first = client.post("/classify", json={"client_id": "hist", "message": "Списали деньги"}).json()
    client.post("/classify", json={"client_id": "hist", "message": "Не работает вход"})

    response = client.get("/tickets", params={"client_id": "hist", "limit": 10})
    assert response.status_code == 200

    tickets = response.json()
    assert len(tickets) == 2
    assert tickets[0]["client_id"] == "hist"
    assert any(ticket["id"] == first["id"] for ticket in tickets)


def test_ticket_by_id_and_404(client):
    ticket_id = client.post(
        "/classify", json={"client_id": "one", "message": "Нужен счёт на оплату"}
    ).json()["id"]

    found = client.get(f"/tickets/{ticket_id}")
    assert found.status_code == 200
    assert found.json()["id"] == ticket_id

    missing = client.get("/tickets/999999")
    assert missing.status_code == 404


def test_stats(tmp_path):
    """Статистика считается по фактическим данным: категории берём из правил."""
    db = tmp_path / "stats.db"
    init_db(db)
    app = create_app(db_path=db, llm=None, limiter=RateLimiter(db, 20))

    with TestClient(app) as client:
        client.post("/classify", json={"client_id": "stat", "message": "Не могу войти в аккаунт"})
        client.post("/classify", json={"client_id": "stat", "message": "Хочу вернуть деньги за тур"})

        response = client.get("/stats")
        assert response.status_code == 200
        body = response.json()

    assert body["total"] == 2
    assert body["by_category"]["account"] == 1
    assert body["by_category"]["refund"] == 1
    assert body["by_source"]["fallback"] == 2
    assert body["fallback_share"] == 1.0
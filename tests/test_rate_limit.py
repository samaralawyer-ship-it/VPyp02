"""Тесты лимитера."""

import pytest

from app.db import init_db
from app.rate_limit import RateLimiter


@pytest.fixture()
def limiter(tmp_path):
    path = tmp_path / "triage.db"
    init_db(path)
    return RateLimiter(path, limit_per_minute=3, window_seconds=60)


def test_allows_up_to_limit(limiter):
    for _ in range(3):
        allowed, retry = limiter.check("client_1", now=1000.0)
        assert allowed is True
        assert retry == 0


def test_blocks_after_limit(limiter):
    for _ in range(3):
        limiter.check("client_1", now=1000.0)

    allowed, retry = limiter.check("client_1", now=1001.0)
    assert allowed is False
    assert retry > 0


def test_window_resets(limiter):
    for _ in range(3):
        limiter.check("client_1", now=1000.0)

    allowed, _ = limiter.check("client_1", now=1061.0)
    assert allowed is True


def test_clients_are_independent(limiter):
    for _ in range(3):
        limiter.check("client_1", now=1000.0)

    allowed, _ = limiter.check("client_2", now=1000.0)
    assert allowed is True
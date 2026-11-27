"""Клиент LLM: классификация обращения по категориям."""

from __future__ import annotations

import json
import logging
import time

import httpx
from pydantic import ValidationError

from app.schemas import LLMAnswer

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = (
    "Ты классификатор обращений в службу поддержки онлайн-сервиса.\n"
    "Верни ТОЛЬКО JSON-объект, без markdown и без пояснений:\n"
    '{"category": "...", "confidence": 0.0-1.0, "priority": "...", '
    '"needs_human": true-или-false, "draft_reply": "..."}\n\n'
    "Категории:\n"
    "- payment — оплата, списания, счёт, чек, подписка, тариф;\n"
    "- account — вход, пароль, логин, доступ, блокировка аккаунта;\n"
    "- tech — ошибки, падения, ничего не загружается, баг;\n"
    "- refund — возврат денег, отмена заказа, отказ от подписки;\n"
    "- other — всё остальное.\n\n"
    "Приоритеты: low, normal, high, urgent. Возвраты и блокировки — high или urgent.\n"
    "needs_human=true, если нужен человек: возвраты, жалобы, спорные ситуации.\n"
    "draft_reply — вежливый ответ оператора на русском, 2–4 предложения, без обещаний "
    "конкретных сроков возврата; для возврата попроси номер заказа."
)


class LLMError(RuntimeError):
    """Модель недоступна или ответ не соответствует схеме."""


def extract_json_object(raw: str) -> dict:
    """Достать первый законченный JSON-объект из ответа модели."""
    if not raw or not raw.strip():
        raise LLMError("модель вернула пустой ответ")

    text = raw.strip()
    start = text.find("{")
    if start < 0:
        raise LLMError("в ответе модели нет JSON")

    depth = 0
    in_string = False
    escaped = False
    for index in range(start, len(text)):
        char = text[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                candidate = text[start : index + 1]
                try:
                    data = json.loads(candidate)
                except json.JSONDecodeError as exc:
                    raise LLMError(f"JSON не разобрался: {exc.msg}") from exc
                if not isinstance(data, dict):
                    raise LLMError("ожидался JSON-объект")
                return data

    raise LLMError("JSON-объект не закрыт")


class LLMClient:
    def __init__(
        self,
        api_key: str,
        base_url: str,
        model: str,
        timeout: float = 30.0,
        retries: int = 1,
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout
        self.retries = max(0, retries)

    def _post(self, messages: list[dict]) -> dict:
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.2,
        }
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        last_error = LLMError("запрос не выполнен")

        for attempt in range(self.retries + 1):
            try:
                response = httpx.post(
                    f"{self.base_url}/chat/completions",
                    json=payload,
                    headers=headers,
                    timeout=self.timeout,
                )
            except httpx.TimeoutException as exc:
                last_error = LLMError(f"таймаут модели: {exc}")
            except httpx.HTTPError as exc:
                last_error = LLMError(f"сеть: {exc}")
            else:
                if response.status_code == 200:
                    return response.json()
                last_error = LLMError(f"{response.status_code}: {response.text[:200]}")
                if response.status_code != 429 and response.status_code < 500:
                    raise last_error
            if attempt < self.retries:
                time.sleep(1.0)

        raise last_error

    def classify(self, message: str) -> tuple[LLMAnswer, dict]:
        data = self._post(
            [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": f"Обращение клиента:\n{message}"},
            ]
        )
        content = ((data.get("choices") or [{}])[0]).get("message") or {}
        raw = content.get("content") or ""
        usage = data.get("usage") or {}

        try:
            answer = LLMAnswer(**extract_json_object(raw))
        except ValidationError as exc:
            problems = "; ".join(
                f"{'.'.join(str(part) for part in item['loc'])}: {item['msg']}"
                for item in exc.errors()[:3]
            )
            raise LLMError(f"ответ не прошёл схему: {problems}") from exc

        return answer, {
            "prompt_tokens": int(usage.get("prompt_tokens") or 0),
            "completion_tokens": int(usage.get("completion_tokens") or 0),
        }
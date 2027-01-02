"""AI providers for Ask MarketPulse, behind one interface.

A model gets fixed instructions and one block of data, and returns JSON. It has no tools, no web access and no
memory. Each call is made once: no retries and no second provider. Errors never carry the question, the prompt
or the provider's reply, so they're safe to log.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from app.core.config import Settings
from app.core.llm import ANTHROPIC_URL, ANTHROPIC_VERSION

logger = logging.getLogger(__name__)

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
TIMEOUT_S = 20.0


class AnswerModelError(Exception):
    """The provider gave no usable reply."""


class AnswerModelBusy(AnswerModelError):
    """The provider refused the call before doing any work (HTTP 429)."""


@dataclass(frozen=True)
class ModelReply:
    text: str
    # As counted by the provider, thinking included. None when it doesn't say.
    total_tokens: int | None = None


class AnswerModel(Protocol):
    # The provider's name, shown to users next to the question box.
    name: str
    model: str

    async def reply(self, system: str, data: str, schema: dict[str, Any], max_tokens: int) -> ModelReply: ...


async def _post(
    client: httpx.AsyncClient, url: str, headers: dict[str, str], body: dict[str, Any]
) -> dict[str, Any]:
    # `from None` throughout: the original errors can quote the request or the reply.
    try:
        response = await client.post(url, headers=headers, json=body)
    except httpx.HTTPError as exc:
        raise AnswerModelError(f"request failed ({type(exc).__name__})") from None
    if response.status_code == 429:
        raise AnswerModelBusy("HTTP 429")
    if response.status_code != 200:
        raise AnswerModelError(f"HTTP {response.status_code}")
    try:
        payload = response.json()
    except ValueError:
        raise AnswerModelError("the reply wasn't JSON") from None
    if not isinstance(payload, dict):
        raise AnswerModelError("unexpected reply")
    return payload


def _tokens(*counts: object) -> int | None:
    numbers = [c for c in counts if isinstance(c, int)]
    return sum(numbers) if numbers else None


class GroqModel:
    name = "Groq"

    def __init__(self, client: httpx.AsyncClient, api_key: str, model: str) -> None:
        self._http = client
        self._key = api_key
        self.model = model

    async def reply(self, system: str, data: str, schema: dict[str, Any], max_tokens: int) -> ModelReply:
        payload = await _post(
            self._http,
            GROQ_URL,
            {"Authorization": f"Bearer {self._key}"},
            {
                "model": self.model,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": data}],
                "max_completion_tokens": max_tokens,
                "reasoning_effort": "low",
                "include_reasoning": False,
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {"name": "answer", "strict": True, "schema": schema},
                },
            },
        )
        try:
            choice = payload["choices"][0]
            finished, text = choice["finish_reason"] == "stop", choice["message"]["content"]
        except (KeyError, IndexError, TypeError):
            raise AnswerModelError("unexpected reply") from None
        if not finished or not isinstance(text, str) or not text.strip():
            raise AnswerModelError("incomplete reply")
        usage = payload.get("usage")
        return ModelReply(text, _tokens(usage.get("total_tokens")) if isinstance(usage, dict) else None)


class ClaudeModel:
    name = "Anthropic"

    def __init__(self, client: httpx.AsyncClient, api_key: str, model: str) -> None:
        self._http = client
        self._key = api_key
        self.model = model

    async def reply(self, system: str, data: str, schema: dict[str, Any], max_tokens: int) -> ModelReply:
        payload = await _post(
            self._http,
            ANTHROPIC_URL,
            {"x-api-key": self._key, "anthropic-version": ANTHROPIC_VERSION},
            {
                "model": self.model,
                "max_tokens": max_tokens,
                "system": system,
                "messages": [{"role": "user", "content": data}],
                "output_config": {"effort": "low", "format": {"type": "json_schema", "schema": schema}},
            },
        )
        blocks = payload.get("content")
        if payload.get("stop_reason") != "end_turn" or not isinstance(blocks, list):
            raise AnswerModelError("incomplete reply")
        # The reply can start with thinking blocks, so pick text blocks by type.
        text = "".join(
            str(b.get("text", "")) for b in blocks if isinstance(b, dict) and b.get("type") == "text"
        )
        if not text.strip():
            raise AnswerModelError("empty reply")
        usage = payload.get("usage")
        counts = (usage.get("input_tokens"), usage.get("output_tokens")) if isinstance(usage, dict) else ()
        return ModelReply(text, _tokens(*counts))


def build_answer_model(settings: Settings, client: httpx.AsyncClient) -> AnswerModel | None:
    """The provider named in ASK_AI_PROVIDER, or None. A key alone never turns it on."""
    provider = settings.ask_ai_provider
    if provider == "groq" and settings.groq_api_key and settings.groq_api_key.get_secret_value().strip():
        return GroqModel(client, settings.groq_api_key.get_secret_value().strip(), settings.groq_model)
    if provider == "claude" and settings.llm_api_key and settings.llm_api_key.get_secret_value().strip():
        return ClaudeModel(client, settings.llm_api_key.get_secret_value().strip(), settings.llm_model)
    if provider:
        logger.warning("ASK_AI_PROVIDER is %s but its API key is not set; /ask shows facts only", provider)
    return None

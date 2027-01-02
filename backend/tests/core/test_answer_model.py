"""The AI providers behind /ask, and the switches. No test reaches a real provider."""

import json
import logging
from typing import Any

import httpx
import pytest

from app.container import build_container
from app.core.answer_model import (
    AnswerModelBusy,
    AnswerModelError,
    ClaudeModel,
    GroqModel,
    build_answer_model,
)  # fmt: skip
from tests.api_helpers import make_settings

SCHEMA = {"type": "object"}
GROQ_REPLY = {
    "choices": [{"finish_reason": "stop", "message": {"content": "{}"}}],
    "usage": {"total_tokens": 1234},
}
CLAUDE_REPLY = {
    "stop_reason": "end_turn",
    "content": [{"type": "thinking", "thinking": ""}, {"type": "text", "text": "{}"}],
    "usage": {"input_tokens": 1000, "output_tokens": 200},
}


def client(status: int, body: Any, seen: list[httpx.Request] | None = None) -> httpx.AsyncClient:
    def handle(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return (
            httpx.Response(status, json=body)
            if not isinstance(body, str)
            else httpx.Response(status, text=body)
        )

    return httpx.AsyncClient(transport=httpx.MockTransport(handle))


async def test_groq_request_and_reply() -> None:
    seen: list[httpx.Request] = []
    model = GroqModel(client(200, GROQ_REPLY, seen), "secret", "openai/gpt-oss-120b")
    reply = await model.reply("rules", "data", SCHEMA, 700)
    assert (reply.text, reply.total_tokens) == ("{}", 1234)
    body = json.loads(seen[0].content)
    assert body["model"] == "openai/gpt-oss-120b"
    assert body["max_completion_tokens"] == 700
    assert body["response_format"]["json_schema"]["strict"] is True
    assert [m["role"] for m in body["messages"]] == ["system", "user"]
    assert not {"tools", "user", "metadata"} & set(body)
    assert seen[0].headers["authorization"] == "Bearer secret"


async def test_claude_request_and_reply() -> None:
    seen: list[httpx.Request] = []
    model = ClaudeModel(client(200, CLAUDE_REPLY, seen), "secret", "claude-haiku-5-5")
    reply = await model.reply("rules", "data", SCHEMA, 700)
    assert (reply.text, reply.total_tokens) == ("{}", 1200)
    body = json.loads(seen[0].content)
    assert body["output_config"]["format"]["schema"] == SCHEMA
    assert not {"tools", "metadata"} & set(body)


@pytest.mark.parametrize("make", [GroqModel, ClaudeModel])
async def test_429_is_reported_as_busy_and_not_retried(make: type[GroqModel] | type[ClaudeModel]) -> None:
    seen: list[httpx.Request] = []
    with pytest.raises(AnswerModelBusy):
        await make(client(429, {}, seen), "secret", "m").reply("s", "d", SCHEMA, 10)
    assert len(seen) == 1


@pytest.mark.parametrize(
    ("status", "body"),
    [
        (500, {"error": "PRIVATE"}), (200, "PRIVATE not json"), (200, []), (200, {"choices": []}),
        (200, {"choices": [{"finish_reason": "length", "message": {"content": "PRIVATE"}}]}),
        (200, {"choices": [{"finish_reason": "stop", "message": {"content": None}}]}),
        (200, {"stop_reason": "refusal", "content": [{"type": "text", "text": "PRIVATE"}]}),
        (200, {"stop_reason": "end_turn", "content": []}),
    ],
)  # fmt: skip
@pytest.mark.parametrize("make", [GroqModel, ClaudeModel])
async def test_bad_replies_fail_without_quoting_anything(
    make: type[GroqModel] | type[ClaudeModel], status: int, body: Any
) -> None:
    with pytest.raises(AnswerModelError) as caught:
        await make(client(status, body), "secret", "m").reply("s", "PRIVATE question", SCHEMA, 10)
    assert "PRIVATE" not in str(caught.value) and "secret" not in str(caught.value)
    assert caught.value.__cause__ is None


async def test_network_failures_fail_without_quoting_anything() -> None:
    def fail(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("PRIVATE", request=request)

    http = httpx.AsyncClient(transport=httpx.MockTransport(fail))
    with pytest.raises(AnswerModelError) as caught:
        await GroqModel(http, "secret", "m").reply("s", "d", SCHEMA, 10)
    assert "PRIVATE" not in str(caught.value)


async def test_keys_alone_turn_nothing_on() -> None:
    container = build_container(make_settings(llm_api_key="a", groq_api_key="b"))
    try:
        assert container.brief_llm is None
        assert container.news_llm is None
        assert container.answer_model is None
    finally:
        await container.close()


@pytest.mark.parametrize(
    ("switch", "on"),
    [
        ({"ask_ai_provider": "groq"}, "answer_model"), ({"ask_ai_provider": " Claude "}, "answer_model"),
        ({"llm_brief_enabled": True}, "brief_llm"), ({"llm_news_enabled": True}, "news_llm"),
    ],
)  # fmt: skip
async def test_each_switch_turns_on_one_feature(switch: dict[str, Any], on: str) -> None:
    container = build_container(make_settings(llm_api_key="a", groq_api_key="b", **switch))
    try:
        features = ("brief_llm", "news_llm", "answer_model")
        assert [f for f in features if getattr(container, f) is not None] == [on]
    finally:
        await container.close()


async def test_a_provider_without_its_key_stays_off(caplog: pytest.LogCaptureFixture) -> None:
    async with httpx.AsyncClient() as http:
        with caplog.at_level(logging.WARNING):
            assert build_answer_model(make_settings(ask_ai_provider="groq", llm_api_key="a"), http) is None
            assert build_answer_model(make_settings(ask_ai_provider="groq", groq_api_key=" "), http) is None
            assert build_answer_model(make_settings(ask_ai_provider="claude", groq_api_key="b"), http) is None
    assert "facts only" in caplog.text

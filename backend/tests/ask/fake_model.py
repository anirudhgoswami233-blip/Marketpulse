"""A stand-in for the AI. It returns what a test tells it to and keeps what it was sent."""

import json
from typing import Any

from app.core.answer_model import ModelReply


def reply(*sentences: tuple[str, list[int]], status: str = "answered") -> str:
    return json.dumps({"status": status, "sentences": [{"text": t, "facts": f} for t, f in sentences]})


class FakeModel:
    name = "Fake AI"
    model = "fake-1"

    def __init__(self, answer: str | Exception = "") -> None:
        self.answer = answer or reply(("The rules returned 164.39%.", [2]))
        self.sent: list[str] = []

    async def reply(self, system: str, data: str, schema: dict[str, Any], max_tokens: int) -> ModelReply:
        self.sent.append(data)
        if isinstance(self.answer, Exception):
            raise self.answer
        return ModelReply(self.answer, 900)

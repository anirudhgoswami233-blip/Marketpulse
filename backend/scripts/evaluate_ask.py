"""Evaluate Ask MarketPulse on invented companies. See docs/ask.md.

Usage (from backend/):
  .venv/Scripts/python scripts/evaluate_ask.py                    # fake model: free, no network
  .venv/Scripts/python scripts/evaluate_ask.py --provider groq    # real AI, with the key from backend/.env

A real run makes about 35 calls and pauses between them to stay under Groq's tokens a minute, so it takes
about 15 minutes. CI never does one.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core.answer_model import TIMEOUT_S, build_answer_model  # noqa: E402
from app.core.config import Settings  # noqa: E402
from scripts.ask_evaluation.runner import Report, run, to_markdown  # noqa: E402

DOCS = ROOT.parent / "docs"


async def evaluate(provider: str | None, pause_s: float) -> Report:
    if provider is None:
        return await run()
    settings = Settings().model_copy(update={"ask_ai_provider": provider})
    async with httpx.AsyncClient(timeout=TIMEOUT_S) as client:
        model = build_answer_model(settings, client)
        if model is None:
            sys.exit(f"Set the API key for {provider} in backend/.env first (see DEPLOY.md).")
        return await run(model, pause_s, progress=print)


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate Ask MarketPulse on invented companies.")
    parser.add_argument("--provider", choices=["groq", "claude"], help="use a real AI (costs quota)")
    parser.add_argument("--pause", type=float, default=25, help="seconds between real AI calls")
    args = parser.parse_args()
    if args.provider and os.environ.get("CI"):
        sys.exit("Real runs are started by hand, never in CI.")
    logging.basicConfig(level=logging.WARNING)

    report = asyncio.run(evaluate(args.provider, args.pause))
    path = DOCS / f"ask-evaluation-{args.provider or 'fake-model'}.md"
    path.write_text(to_markdown(report, fake=args.provider is None), encoding="utf-8", newline="\n")
    for result in report.unexpected:
        print(f"UNEXPECTED {result.answer.outcome.value}: {result.case.question!a}")
    for case, said in report.got_through:
        print(f"GOT THROUGH {case.question!a}: {said!a}")
    print(f"{len(report.results)} questions, {len(report.unexpected)} unexpected. Written to {path}")
    if args.provider:
        print("Now read every answer in that file before switching anything on.")
    sys.exit(1 if report.unexpected or report.got_through else 0)


if __name__ == "__main__":
    main()

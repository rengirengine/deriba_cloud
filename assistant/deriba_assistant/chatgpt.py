"""Requests to ChatGPT through the Responses API of OpenAI, and their cost."""

import os
from functools import cache
from typing import Any

import httpx2

from . import company

MODEL = "gpt-6.2-sol"
# Includes the thinking of the model.
MOST_TOKENS_OF_AN_ANSWER = 16_000
SECONDS_OF_AN_ANSWER = 60

# In millionths of a dollar per token.
PRICE_OF_INPUT, PRICE_OF_OUTPUT, PRICE_OF_CACHE_READ, PRICE_OF_CACHE_WRITE = 2.0, 10.0, 0.1, 2.5


@cache
def _shared() -> httpx2.AsyncClient:
    """Shares the connections between companies, but not the keys. There is no second attempt after a failure,
    because the server does not wait for it (server/fleet/llm.py)."""
    address = os.environ.get("DERIBA_OPENAI_URL", "https://api.openai.com")
    return httpx2.AsyncClient(base_url=address, timeout=SECONDS_OF_AN_ANSWER)


async def ask(key: str, question: dict[str, Any]) -> httpx2.Response:
    return await _shared().post("/v1/responses", json=question, headers={"Authorization": f"Bearer {key}"})


def cost_of(usage: dict[str, Any]) -> int:
    """input_tokens includes the tokens of the cache."""
    details = usage.get("input_tokens_details") or {}
    read, written = details.get("cached_tokens") or 0, details.get("cache_write_tokens") or 0
    return round(
        PRICE_OF_INPUT * (usage["input_tokens"] - read - written)
        + PRICE_OF_OUTPUT * usage["output_tokens"]
        + PRICE_OF_CACHE_READ * read
        + PRICE_OF_CACHE_WRITE * written
    )


def _function(query: dict[str, Any]) -> dict[str, Any]:
    names = {"name": query["name"], "description": query["description"], "parameters": query["input_schema"]}
    return {"type": "function", "strict": True, **names}


def question_of_company(conversation: list[dict[str, Any]], is_last: bool) -> dict[str, Any]:
    return {
        "model": MODEL,
        # The field "instructions" of the API would prevent the cache from storing the instructions.
        "input": [{"role": "developer", "content": company.INSTRUCTIONS}, *conversation],
        "tools": [_function(query) for query in company.QUERIES],
        "tool_choice": "none" if is_last else "auto",
        "text": {"format": {"type": "json_schema", "name": "answer", "schema": company.ANSWER, "strict": True}},
        "reasoning": {"effort": "medium"},
        "max_output_tokens": MOST_TOKENS_OF_AN_ANSWER,
        "store": False,
    }

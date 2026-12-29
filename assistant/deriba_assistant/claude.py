"""Requests to Claude and their cost."""

import os
from functools import cache

from anthropic import AsyncAnthropic
from anthropic.types.beta import BetaUsage

MODEL = "claude-opus-5-6"
BETA_OF_FALLBACKS = "server-side-fallback-2026-07-01"
SECONDS_OF_AN_ANSWER = 60

# In millionths of a dollar per token. The cost is an estimate, because another model with other prices may
# answer.
PRICE_OF_INPUT, PRICE_OF_OUTPUT, PRICE_OF_CACHE_READ, PRICE_OF_CACHE_WRITE = 4.0, 20.0, 0.2, 5.0


@cache
def _shared() -> AsyncAnthropic:
    """Shares the connections between companies, but not the keys. The key and the address are set here,
    because the library would otherwise read them from the environment. It must not retry after a timeout,
    because the server does not wait for a second answer (server/fleet/llm.py)."""
    address = os.environ.get("DERIBA_CLAUDE_URL", "https://api.anthropic.com")
    return AsyncAnthropic(api_key="none", base_url=address, max_retries=0, timeout=SECONDS_OF_AN_ANSWER)


def client(key: str) -> AsyncAnthropic:
    return _shared().with_options(api_key=key)


def cost_of(usage: BetaUsage) -> int:
    """If a model refuses, another one answers, and the main numbers cover only the second model. The sum can
    be slightly too high, because most refusals before the first word are free."""
    return round(
        sum(
            PRICE_OF_INPUT * attempt.input_tokens
            + PRICE_OF_OUTPUT * attempt.output_tokens
            + PRICE_OF_CACHE_READ * (attempt.cache_read_input_tokens or 0)
            + PRICE_OF_CACHE_WRITE * (attempt.cache_creation_input_tokens or 0)
            for attempt in usage.iterations or [usage]
        )
    )

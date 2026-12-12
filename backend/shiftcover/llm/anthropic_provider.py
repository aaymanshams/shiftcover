"""The only place that calls the Anthropic API."""

import time
from typing import Any

import anthropic

from .prompts import (
    COMPOSE_SYSTEM,
    PARSE_SCHEMA,
    PARSE_SYSTEM,
    compose_user_turn,
    parse_user_turn,
)
from .types import ComposeRequest, ParseContext, Usage

# USD per million tokens (input, output). Thinking tokens are billed as output.
PRICES = {
    "claude-opus-5-5": (4.0, 20.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-opus-4-8": (5.0, 25.0),
    "claude-sonnet-5": (2.0, 10.0),
}
# Models that accept the server-side refusal fallback.
FALLBACK_MODELS = {"claude-opus-5-5", "claude-sonnet-5-5", "claude-opus-5"}
FALLBACK_BETA = "server-side-fallback-2026-07-01"


class LlmError(Exception):
    def __init__(self, message: str, usage: Usage | None = None):
        super().__init__(message)
        self.usage = usage  # set when the call was billed but its answer is unusable


def cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    price_in, price_out = PRICES.get(model, PRICES["claude-opus-5-5"])
    return (input_tokens * price_in + output_tokens * price_out) / 1_000_000


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, model: str, effort: str = "low", api_key: str | None = None):
        self.model = model
        self.effort = effort
        # With no key the SDK falls back to ANTHROPIC_API_KEY or an `ant auth login` profile.
        self._client = anthropic.Anthropic(api_key=api_key) if api_key else anthropic.Anthropic()

    def _call(
        self, purpose: str, system: str, user: str, schema: dict | None, max_tokens: int
    ) -> tuple[str, Usage]:
        output_config: dict = {"effort": self.effort}
        if schema is not None:
            output_config["format"] = {"type": "json_schema", "schema": schema}
        request: dict[str, Any] = {
            "model": self.model,
            "max_tokens": max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": user}],
            "output_config": output_config,
        }
        if self.model in FALLBACK_MODELS:
            request["betas"] = [FALLBACK_BETA]
            request["fallbacks"] = "default"

        started = time.perf_counter()
        try:
            resp = self._client.beta.messages.create(**request)
        except anthropic.APIError as exc:
            raise LlmError(f"{type(exc).__name__}: {exc}") from exc
        latency_ms = (time.perf_counter() - started) * 1000

        u = resp.usage
        input_tokens = (
            u.input_tokens + (u.cache_read_input_tokens or 0) + (u.cache_creation_input_tokens or 0)
        )
        usage = Usage(
            provider=self.name,
            model=resp.model,
            purpose=purpose,
            input_tokens=input_tokens,
            output_tokens=u.output_tokens,
            cost_usd=cost_usd(resp.model, input_tokens, u.output_tokens),
            latency_ms=latency_ms,
        )
        if resp.stop_reason == "refusal":
            usage.ok = False
            raise LlmError("model refused", usage)
        text = "".join(b.text for b in resp.content if b.type == "text")
        return text, usage

    def parse(
        self, ctx: ParseContext, text: str, retry_note: str | None = None
    ) -> tuple[str, Usage]:
        return self._call(
            "parse", PARSE_SYSTEM, parse_user_turn(ctx, text, retry_note), PARSE_SCHEMA, 4000
        )

    def compose(self, req: ComposeRequest) -> tuple[str, Usage]:
        text, usage = self._call(
            f"compose:{req.kind}", COMPOSE_SYSTEM, compose_user_turn(req), None, 2000
        )
        return text.strip(), usage

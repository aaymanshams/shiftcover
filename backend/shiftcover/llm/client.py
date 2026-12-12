"""Picks the LLM provider and records usage. All LLM access goes through here.

If the real provider is configured but today's spend has reached LLM_DAILY_BUDGET_USD, the app
switches to the mock provider until midnight UTC. That keeps the public demo's cost bounded.
"""

from datetime import UTC, datetime, time
from typing import Protocol

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import LlmUsage
from .anthropic_provider import AnthropicProvider, LlmError
from .mock_provider import MockProvider
from .types import ComposeRequest, ParseContext, Usage


class LlmProvider(Protocol):
    name: str
    model: str

    def parse(
        self, ctx: ParseContext, text: str, retry_note: str | None = None
    ) -> tuple[str, Usage]: ...

    def compose(self, req: ComposeRequest) -> tuple[str, Usage]: ...


_anthropic: AnthropicProvider | None = None


def spent_today(session: Session) -> float:
    midnight = datetime.combine(datetime.now(UTC).date(), time(0), tzinfo=UTC)
    total = session.scalar(
        select(func.coalesce(func.sum(LlmUsage.cost_usd), 0.0)).where(
            LlmUsage.created_at >= midnight
        )
    )
    return float(total or 0.0)


def get_provider(session: Session | None = None) -> LlmProvider:
    global _anthropic
    settings = get_settings()
    if settings.llm_provider != "anthropic":
        return MockProvider()
    if session is not None and spent_today(session) >= settings.llm_daily_budget_usd:
        return MockProvider()
    if _anthropic is None:
        _anthropic = AnthropicProvider(
            settings.llm_model, settings.llm_effort, settings.anthropic_api_key
        )
    return _anthropic


def record_usage(session: Session, usage: Usage, callout_id: int | None = None) -> None:
    if usage.provider == "mock":
        return
    session.add(
        LlmUsage(
            callout_id=callout_id,
            purpose=usage.purpose,
            provider=usage.provider,
            model=usage.model,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cost_usd=usage.cost_usd,
            latency_ms=usage.latency_ms,
            ok=usage.ok,
        )
    )


__all__ = ["LlmError", "LlmProvider", "MockProvider", "get_provider", "record_usage"]

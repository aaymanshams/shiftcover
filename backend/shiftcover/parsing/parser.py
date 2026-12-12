"""Inbound message -> validated ParsedMessage.

Flow: ask the provider for JSON, validate it with Pydantic, retry once with the error, then check
it against what the sender is allowed to refer to. Anything still ambiguous becomes a short
clarifying question instead of a guess.
"""

import re
from dataclasses import dataclass, field

from pydantic import ValidationError

from ..llm.anthropic_provider import LlmError
from ..llm.client import LlmProvider
from ..llm.mock_provider import MockProvider
from ..llm.types import Intent, ParseContext, ParsedItem, ParsedMessage, Usage

OWN_SHIFT_INTENTS = {Intent.CALLOUT, Intent.RUNNING_LATE, Intent.CANCEL_CALLOUT}
OFFER_INTENTS = {Intent.ACCEPT, Intent.DECLINE, Intent.COUNTER_OFFER}
HHMM = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


@dataclass
class ParseOutcome:
    parsed: ParsedMessage
    attempts: int
    usages: list[Usage] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    clarify: str | None = None  # which_shift | which_offer | counter_time | unclear
    dropped_shift_ids: list[int] = field(default_factory=list)
    used_fallback: bool = False


def parse_message(provider: LlmProvider, ctx: ParseContext, text: str) -> ParseOutcome:
    usages: list[Usage] = []
    errors: list[str] = []
    retry_note: str | None = None
    parsed: ParsedMessage | None = None
    used_fallback = False
    attempts = 0

    for _ in range(2):
        attempts += 1
        try:
            raw, usage = provider.parse(ctx, text, retry_note)
            usages.append(usage)
        except LlmError as exc:
            # The API failed or refused. Use the rule parser for this message rather than stall.
            if exc.usage:
                usages.append(exc.usage)
            errors.append(str(exc))
            raw, usage = MockProvider().parse(ctx, text)
            usages.append(usage)
            used_fallback = True
        try:
            parsed = ParsedMessage.model_validate_json(raw)
            break
        except ValidationError as exc:
            first = exc.errors()[0]
            retry_note = f"{'.'.join(str(p) for p in first['loc'])}: {first['msg']}"
            errors.append(retry_note)

    if parsed is None:
        parsed = ParsedMessage(items=[ParsedItem(intent=Intent.UNCLEAR)], confidence=0.0)

    parsed, dropped = check_against_context(parsed, ctx)
    return ParseOutcome(
        parsed=parsed,
        attempts=attempts,
        usages=usages,
        errors=errors,
        clarify=needs_clarification(parsed, ctx),
        dropped_shift_ids=dropped,
        used_fallback=used_fallback,
    )


def check_against_context(
    parsed: ParsedMessage, ctx: ParseContext
) -> tuple[ParsedMessage, list[int]]:
    """Drop shift ids the sender may not refer to, fill obvious defaults, clean fields."""
    own = {s.shift_id for s in ctx.own_shifts}
    offered = {s.shift_id for s in ctx.pending_offers}
    dropped: list[int] = []
    items = []
    for item in parsed.items:
        item = item.model_copy()
        allowed = own if item.intent in OWN_SHIFT_INTENTS else offered
        if item.intent in OWN_SHIFT_INTENTS | OFFER_INTENTS:
            dropped += [i for i in item.shift_ids if i not in allowed]
            item.shift_ids = [i for i in dict.fromkeys(item.shift_ids) if i in allowed]
        else:
            item.shift_ids = []
        if item.intent in OFFER_INTENTS and not item.shift_ids and len(offered) == 1:
            item.shift_ids = list(offered)
        if item.proposed_start is not None and not HHMM.match(item.proposed_start):
            item.proposed_start = None
        if item.proposed_start:
            hh, mm = item.proposed_start.split(":")
            item.proposed_start = f"{int(hh):02d}:{mm}"
        if item.eta_minutes is not None and not 0 < item.eta_minutes <= 600:
            item.eta_minutes = None
        items.append(item)
    return parsed.model_copy(update={"items": items}), dropped


def needs_clarification(parsed: ParsedMessage, ctx: ParseContext) -> str | None:
    for item in parsed.items:
        if item.intent == Intent.UNCLEAR:
            return "unclear"
        if item.intent in OWN_SHIFT_INTENTS and not item.shift_ids and ctx.own_shifts:
            return "which_shift"
        if item.intent in OFFER_INTENTS and not item.shift_ids and len(ctx.pending_offers) > 1:
            return "which_offer"
        if item.intent == Intent.COUNTER_OFFER and not item.proposed_start:
            return "counter_time"
    return None

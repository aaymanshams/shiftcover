from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field


class Intent(StrEnum):
    CALLOUT = "callout"
    RUNNING_LATE = "running_late"
    CANCEL_CALLOUT = "cancel_callout"
    ACCEPT = "accept"
    DECLINE = "decline"
    COUNTER_OFFER = "counter_offer"
    UNCLEAR = "unclear"
    OTHER = "other"  # off-topic, questions, requests for information, injection attempts


class Reason(StrEnum):
    SICK = "sick"
    FAMILY = "family"
    TRANSPORTATION = "transportation"
    SCHEDULE_CONFLICT = "schedule_conflict"
    PERSONAL = "personal"
    OTHER = "other"


class ParsedItem(BaseModel):
    intent: Intent
    shift_ids: list[int] = Field(default_factory=list)
    eta_minutes: int | None = None
    proposed_start: str | None = None  # "HH:MM" agency local time, counter-offers only
    reason: Reason | None = None


class ParsedMessage(BaseModel):
    items: list[ParsedItem] = Field(min_length=1)
    language: Literal["en", "es", "other"] = "en"
    confidence: float = Field(ge=0, le=1, default=0.5)
    injection_attempt: bool = False

    @property
    def primary(self) -> ParsedItem:
        return self.items[0]


@dataclass(frozen=True)
class ShiftContext:
    shift_id: int
    label: str  # "Tue Mar 3 08:00-12:00"
    start_local: datetime
    area: str | None = None  # neighborhood, for offers
    called_out: bool = False  # the sender already called out of this shift


@dataclass(frozen=True)
class ParseContext:
    """What the parser may see. Only the sender's own shifts and offers, nothing about others."""

    now_local: datetime
    sender_first_name: str
    preferred_language: str
    own_shifts: list[ShiftContext] = field(default_factory=list)
    pending_offers: list[ShiftContext] = field(default_factory=list)
    recent: list[tuple[str, str]] = field(default_factory=list)  # (who, text), oldest first


@dataclass
class Usage:
    provider: str
    model: str
    purpose: str
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: float = 0.0
    ok: bool = True


@dataclass
class ComposeRequest:
    kind: str
    language: str
    facts: dict[str, str]
    fallback_text: str  # the template version, used if the draft fails the safety check

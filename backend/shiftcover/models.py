"""Database tables. Times are stored as timestamptz (UTC)."""

from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

JsonType = JSON().with_variant(JSONB(), "postgresql")
TZDateTime = DateTime(timezone=True)


class Base(DeclarativeBase):
    type_annotation_map = {dict[str, Any]: JsonType, list[Any]: JsonType}


class Agency(Base):
    __tablename__ = "agencies"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    city: Mapped[str] = mapped_column(String(100))
    timezone: Mapped[str] = mapped_column(String(64))
    auto_assign: Mapped[bool] = mapped_column(Boolean, default=True)
    allow_overtime: Mapped[bool] = mapped_column(Boolean, default=False)
    max_weekly_hours: Mapped[float] = mapped_column(Float, default=40.0)
    wave_size: Mapped[int] = mapped_column(Integer, default=3)
    wave_interval_minutes: Mapped[int] = mapped_column(Integer, default=15)
    escalation_lead_minutes: Mapped[int] = mapped_column(Integer, default=60)
    # Counter-offers that start no more than this late can be approved by a scheduler in one click.
    max_counter_delay_minutes: Mapped[int] = mapped_column(Integer, default=90)
    oncall_name: Mapped[str] = mapped_column(String(100))
    oncall_phone: Mapped[str] = mapped_column(String(32))
    personas_enabled: Mapped[bool] = mapped_column(Boolean, default=True)


class Caregiver(Base):
    __tablename__ = "caregivers"

    id: Mapped[int] = mapped_column(primary_key=True)
    agency_id: Mapped[int] = mapped_column(ForeignKey("agencies.id"))
    name: Mapped[str] = mapped_column(String(100))
    phone: Mapped[str] = mapped_column(String(32), unique=True)
    gender: Mapped[str] = mapped_column(String(16))
    languages: Mapped[list[Any]] = mapped_column(default=list)
    preferred_language: Mapped[str] = mapped_column(String(8), default="en")
    skills: Mapped[list[Any]] = mapped_column(default=list)
    neighborhood: Mapped[str] = mapped_column(String(100))
    home_lat: Mapped[float] = mapped_column(Float)
    home_lon: Mapped[float] = mapped_column(Float)
    # {"0": [[480, 1020]], ...}: weekday -> minute windows in agency local time
    availability: Mapped[dict[str, Any]] = mapped_column(default=dict)
    cpr_expires: Mapped[date] = mapped_column(Date)
    tb_expires: Mapped[date] = mapped_column(Date)
    pet_allergy: Mapped[bool] = mapped_column(Boolean, default=False)
    acceptance_rate: Mapped[float] = mapped_column(Float, default=0.7)
    hire_date: Mapped[date] = mapped_column(Date)
    # Simulated behaviour for demo auto-replies and evals.
    persona: Mapped[str] = mapped_column(String(32), default="typical")


class Client(Base):
    __tablename__ = "clients"

    id: Mapped[int] = mapped_column(primary_key=True)
    agency_id: Mapped[int] = mapped_column(ForeignKey("agencies.id"))
    name: Mapped[str] = mapped_column(String(100))
    address: Mapped[str] = mapped_column(String(200))
    neighborhood: Mapped[str] = mapped_column(String(100))
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
    needs: Mapped[list[Any]] = mapped_column(default=list)
    gender_preference: Mapped[str | None] = mapped_column(String(16), nullable=True)
    language_required: Mapped[str | None] = mapped_column(String(8), nullable=True)
    has_pets: Mapped[bool] = mapped_column(Boolean, default=False)
    is_vip: Mapped[bool] = mapped_column(Boolean, default=False)
    preferred_caregiver_ids: Mapped[list[Any]] = mapped_column(default=list)
    do_not_send_ids: Mapped[list[Any]] = mapped_column(default=list)
    family_contact_name: Mapped[str] = mapped_column(String(100))
    family_phone: Mapped[str] = mapped_column(String(32))
    # Sensitive. Shown to the scheduler in the dashboard only, never in SMS or SMS prompts.
    care_notes: Mapped[str] = mapped_column(Text, default="")


class Shift(Base):
    __tablename__ = "shifts"

    id: Mapped[int] = mapped_column(primary_key=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    caregiver_id: Mapped[int | None] = mapped_column(
        ForeignKey("caregivers.id"), nullable=True, index=True
    )
    start_at: Mapped[datetime] = mapped_column(TZDateTime, index=True)
    end_at: Mapped[datetime] = mapped_column(TZDateTime)
    required_skills: Mapped[list[Any]] = mapped_column(default=list)
    status: Mapped[str] = mapped_column(String(16), default="scheduled")  # scheduled|open|cancelled

    client: Mapped[Client] = relationship()
    caregiver: Mapped[Caregiver | None] = relationship()


class Callout(Base):
    __tablename__ = "callouts"

    id: Mapped[int] = mapped_column(primary_key=True)
    shift_id: Mapped[int] = mapped_column(ForeignKey("shifts.id"), index=True)
    original_caregiver_id: Mapped[int | None] = mapped_column(
        ForeignKey("caregivers.id"), nullable=True
    )
    state: Mapped[str] = mapped_column(String(24), index=True)
    reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    strategy: Mapped[str] = mapped_column(String(16), default="agent")  # agent|baseline
    created_at: Mapped[datetime] = mapped_column(TZDateTime)  # simulated time
    deadline_at: Mapped[datetime] = mapped_column(TZDateTime)
    wave: Mapped[int] = mapped_column(Integer, default=0)
    filled_by_id: Mapped[int | None] = mapped_column(ForeignKey("caregivers.id"), nullable=True)
    filled_at: Mapped[datetime | None] = mapped_column(TZDateTime, nullable=True)
    resolved_by: Mapped[str | None] = mapped_column(String(16), nullable=True)  # agent|human
    pending_caregiver_id: Mapped[int | None] = mapped_column(
        ForeignKey("caregivers.id"), nullable=True
    )
    escalation_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    escalation_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    escalated_at: Mapped[datetime | None] = mapped_column(TZDateTime, nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(TZDateTime, nullable=True)

    shift: Mapped[Shift] = relationship()


class Candidate(Base):
    __tablename__ = "candidates"
    __table_args__ = (UniqueConstraint("callout_id", "caregiver_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    callout_id: Mapped[int] = mapped_column(ForeignKey("callouts.id"), index=True)
    caregiver_id: Mapped[int] = mapped_column(ForeignKey("caregivers.id"))
    eligible: Mapped[bool] = mapped_column(Boolean)
    rank: Mapped[int | None] = mapped_column(Integer, nullable=True)
    score: Mapped[float] = mapped_column(Float)
    failures: Mapped[list[Any]] = mapped_column(default=list)
    breakdown: Mapped[dict[str, Any]] = mapped_column(default=dict)


class Offer(Base):
    __tablename__ = "offers"

    id: Mapped[int] = mapped_column(primary_key=True)
    callout_id: Mapped[int] = mapped_column(ForeignKey("callouts.id"), index=True)
    caregiver_id: Mapped[int] = mapped_column(ForeignKey("caregivers.id"), index=True)
    wave: Mapped[int] = mapped_column(Integer)
    sent_at: Mapped[datetime] = mapped_column(TZDateTime)
    # pending|accepted|declined|counter|superseded|backup|withdrawn
    status: Mapped[str] = mapped_column(String(16), default="pending")
    responded_at: Mapped[datetime | None] = mapped_column(TZDateTime, nullable=True)
    response_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    decline_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    counter_start: Mapped[datetime | None] = mapped_column(TZDateTime, nullable=True)

    caregiver: Mapped[Caregiver] = relationship()


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    sim_time: Mapped[datetime] = mapped_column(TZDateTime, index=True)
    created_at: Mapped[datetime] = mapped_column(TZDateTime, server_default=func.now())
    direction: Mapped[str] = mapped_column(String(4))  # in|out
    party: Mapped[str] = mapped_column(String(16))  # caregiver|family|scheduler
    caregiver_id: Mapped[int | None] = mapped_column(
        ForeignKey("caregivers.id"), nullable=True, index=True
    )
    client_id: Mapped[int | None] = mapped_column(ForeignKey("clients.id"), nullable=True)
    phone: Mapped[str] = mapped_column(String(32))
    body: Mapped[str] = mapped_column(Text)
    callout_id: Mapped[int | None] = mapped_column(
        ForeignKey("callouts.id"), nullable=True, index=True
    )
    channel: Mapped[str] = mapped_column(String(16), default="sim")  # sim|whatsapp
    meta: Mapped[dict[str, Any]] = mapped_column(default=dict)


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    sim_time: Mapped[datetime] = mapped_column(TZDateTime, index=True)
    created_at: Mapped[datetime] = mapped_column(TZDateTime, server_default=func.now())
    callout_id: Mapped[int | None] = mapped_column(
        ForeignKey("callouts.id"), nullable=True, index=True
    )
    kind: Mapped[str] = mapped_column(String(32))
    reason: Mapped[str] = mapped_column(Text, default="")
    data: Mapped[dict[str, Any]] = mapped_column(default=dict)


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(32))
    due_at: Mapped[datetime] = mapped_column(TZDateTime, index=True)  # simulated time
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    payload: Mapped[dict[str, Any]] = mapped_column(default=dict)
    callout_id: Mapped[int | None] = mapped_column(ForeignKey("callouts.id"), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)


class SimClock(Base):
    """Single row. sim_now = anchor_sim + (real_now - anchor_real) * speed, unless paused."""

    __tablename__ = "sim_clock"

    id: Mapped[int] = mapped_column(primary_key=True)
    anchor_real: Mapped[datetime] = mapped_column(TZDateTime)
    anchor_sim: Mapped[datetime] = mapped_column(TZDateTime)
    speed: Mapped[float] = mapped_column(Float, default=1.0)
    paused: Mapped[bool] = mapped_column(Boolean, default=False)


class LlmUsage(Base):
    __tablename__ = "llm_usage"

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(TZDateTime, server_default=func.now(), index=True)
    callout_id: Mapped[int | None] = mapped_column(ForeignKey("callouts.id"), nullable=True)
    purpose: Mapped[str] = mapped_column(String(32))
    provider: Mapped[str] = mapped_column(String(16))
    model: Mapped[str] = mapped_column(String(64))
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    latency_ms: Mapped[float] = mapped_column(Float, default=0.0)
    ok: Mapped[bool] = mapped_column(Boolean, default=True)

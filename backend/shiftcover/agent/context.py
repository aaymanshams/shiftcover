"""Builds what the parser may see for one sender: their own shifts and offers, nothing else."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..llm.types import ParseContext, ShiftContext
from ..models import Agency, Callout, Caregiver, Message, Offer, Shift
from .labels import first_name, shift_label
from .state import ACTIVE


def build_parse_context(
    session: Session, agency: Agency, cg: Caregiver, now: datetime
) -> ParseContext:
    tz = ZoneInfo(agency.timezone)
    called_out = select(Callout.shift_id).where(
        Callout.original_caregiver_id == cg.id, Callout.state.in_([s.value for s in ACTIVE])
    )
    called_out_ids = set(session.scalars(called_out))
    own = session.scalars(
        select(Shift)
        .where(
            or_(
                (Shift.caregiver_id == cg.id) & (Shift.status == "scheduled"),
                Shift.id.in_(called_out),
            ),
            Shift.end_at > now - timedelta(hours=1),
            Shift.start_at < now + timedelta(days=8),
        )
        .order_by(Shift.start_at)
    ).all()

    offers = session.execute(
        select(Offer, Shift)
        .join(Callout, Callout.id == Offer.callout_id)
        .join(Shift, Shift.id == Callout.shift_id)
        .where(
            Offer.caregiver_id == cg.id,
            Offer.status.in_(["pending", "counter"]),
            Callout.state.in_([s.value for s in ACTIVE]),
        )
        .order_by(Shift.start_at)
    ).all()

    recent = session.scalars(
        select(Message)
        .where(Message.caregiver_id == cg.id)
        .order_by(Message.sim_time.desc(), Message.id.desc())
        .limit(4)
    ).all()

    return ParseContext(
        now_local=now.astimezone(tz),
        sender_first_name=first_name(cg.name),
        preferred_language=cg.preferred_language,
        own_shifts=[
            ShiftContext(
                s.id,
                shift_label(s.start_at, s.end_at, agency.timezone),
                s.start_at.astimezone(tz),
                called_out=s.id in called_out_ids,
            )
            for s in own
        ],
        pending_offers=[
            ShiftContext(
                s.id,
                shift_label(s.start_at, s.end_at, agency.timezone),
                s.start_at.astimezone(tz),
                area=s.client.neighborhood,
            )
            for _, s in offers
        ],
        recent=[
            ("caregiver" if m.direction == "in" else "agency", m.body) for m in reversed(recent)
        ],
    )

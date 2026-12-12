"""The callout lifecycle as an explicit state machine.

    open -> outreach -> filled
                     -> pending_approval -> filled | outreach | escalated | cancelled
                     -> escalated -> outreach | pending_approval | filled | cancelled
                     -> cancelled

Code decides every transition. The LLM never sets a state.
"""

from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy.orm import Session

from ..models import AuditEvent, Callout


class State(StrEnum):
    OPEN = "open"
    OUTREACH = "outreach"
    PENDING_APPROVAL = "pending_approval"
    ESCALATED = "escalated"
    FILLED = "filled"
    CANCELLED = "cancelled"


TRANSITIONS: dict[State, set[State]] = {
    State.OPEN: {State.OUTREACH, State.ESCALATED, State.CANCELLED},
    State.OUTREACH: {State.PENDING_APPROVAL, State.FILLED, State.ESCALATED, State.CANCELLED},
    State.PENDING_APPROVAL: {State.FILLED, State.OUTREACH, State.ESCALATED, State.CANCELLED},
    State.ESCALATED: {State.OUTREACH, State.PENDING_APPROVAL, State.FILLED, State.CANCELLED},
    State.FILLED: set(),
    State.CANCELLED: set(),
}
ACTIVE = {State.OPEN, State.OUTREACH, State.PENDING_APPROVAL, State.ESCALATED}


class IllegalTransition(Exception):
    pass


def audit(
    session: Session,
    now: datetime,
    kind: str,
    reason: str = "",
    callout_id: int | None = None,
    **data: Any,
) -> None:
    session.add(
        AuditEvent(sim_time=now, kind=kind, reason=reason, callout_id=callout_id, data=data)
    )


def transition(
    session: Session, callout: Callout, new: State, now: datetime, reason: str, **data: Any
) -> None:
    old = State(callout.state)
    if new not in TRANSITIONS[old]:
        raise IllegalTransition(f"callout {callout.id}: {old} -> {new}")
    callout.state = new.value
    if new in (State.FILLED, State.CANCELLED):
        callout.closed_at = now
    audit(session, now, "state_change", reason, callout.id, old=old.value, new=new.value, **data)

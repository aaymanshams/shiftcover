"""Timers as rows in the jobs table, due in simulated time."""

from datetime import datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..models import Job


def schedule(
    session: Session,
    kind: str,
    due_at: datetime,
    callout_id: int | None = None,
    **payload: Any,
) -> Job:
    job = Job(kind=kind, due_at=due_at, callout_id=callout_id, payload=payload)
    session.add(job)
    return job


def cancel_jobs(session: Session, callout_id: int, kinds: set[str] | None = None) -> None:
    stmt = (
        update(Job)
        .where(Job.callout_id == callout_id, Job.status == "pending")
        .values(status="cancelled")
    )
    if kinds:
        stmt = stmt.where(Job.kind.in_(kinds))
    session.execute(stmt)


def claim_due_job(session: Session, now: datetime) -> Job | None:
    """Lock the earliest due job. SKIP LOCKED lets several workers share the table safely."""
    return session.scalar(
        select(Job)
        .where(Job.status == "pending", Job.due_at <= now)
        .order_by(Job.due_at, Job.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )


def next_due_at(session: Session) -> datetime | None:
    return session.scalar(
        select(Job.due_at).where(Job.status == "pending").order_by(Job.due_at).limit(1)
    )

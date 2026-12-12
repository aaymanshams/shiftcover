"""Simulated clock.

The agent never calls datetime.now(). Callers read a clock and pass `now` in. The demo uses the
DB-backed clock so the API, worker and browser agree on the time and can fast-forward together.
Tests and evals use ManualClock and jump straight to the next due job.
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from .models import SimClock


class ManualClock:
    def __init__(self, start: datetime):
        self._now = start

    def now(self) -> datetime:
        return self._now

    def set(self, moment: datetime) -> None:
        self._now = moment

    def advance(self, delta: timedelta) -> None:
        self._now += delta


def _real_now() -> datetime:
    return datetime.now(UTC)


def _row(session: Session) -> SimClock:
    row = session.get(SimClock, 1)
    if row is None:
        row = SimClock(id=1, anchor_real=_real_now(), anchor_sim=_real_now(), speed=1.0)
        session.add(row)
        session.flush()
    return row


def sim_now(session: Session) -> datetime:
    row = _row(session)
    if row.paused:
        return row.anchor_sim
    elapsed = _real_now() - row.anchor_real
    return row.anchor_sim + elapsed * row.speed


def _reanchor(session: Session) -> SimClock:
    row = _row(session)
    row.anchor_sim = sim_now(session)
    row.anchor_real = _real_now()
    return row


def set_sim_time(session: Session, moment: datetime) -> None:
    row = _reanchor(session)
    row.anchor_sim = moment


def advance(session: Session, delta: timedelta) -> datetime:
    row = _reanchor(session)
    row.anchor_sim = row.anchor_sim + delta
    return row.anchor_sim


def set_speed(session: Session, speed: float) -> None:
    row = _reanchor(session)
    row.speed = max(0.0, speed)


def set_paused(session: Session, paused: bool) -> None:
    row = _reanchor(session)
    row.paused = paused


def clock_state(session: Session) -> dict:
    row = _row(session)
    return {"now": sim_now(session).isoformat(), "speed": row.speed, "paused": row.paused}

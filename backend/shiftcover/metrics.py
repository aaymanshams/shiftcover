"""Callout metrics, shared by the dashboard and the end-to-end eval."""

import statistics
from collections import Counter

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import AuditEvent, Callout, LlmUsage, Message


def compute_metrics(session: Session, strategy: str | None = None) -> dict:
    q = select(Callout)
    if strategy:
        q = q.where(Callout.strategy == strategy)
    callouts = list(session.scalars(q))
    ids = [c.id for c in callouts]
    # A callout the original caregiver took back is not a coverage problem; leave it out.
    withdrawn = {c.id for c in callouts if c.resolved_by == "original"}
    counted = [c for c in callouts if c.id not in withdrawn]
    n = len(counted)

    filled = [c for c in counted if c.state == "filled"]
    by_agent = [c for c in filled if c.resolved_by == "agent"]
    escalated_ids = set(
        session.scalars(
            select(AuditEvent.callout_id).where(
                AuditEvent.kind == "escalated", AuditEvent.callout_id.in_(ids)
            )
        )
    )
    escalated = [c for c in counted if c.id in escalated_ids]
    minutes = [(c.filled_at - c.created_at).total_seconds() / 60 for c in filled if c.filled_at]
    out_msgs = (
        session.scalar(
            select(func.count(Message.id)).where(
                Message.direction == "out", Message.callout_id.in_([c.id for c in counted])
            )
        )
        or 0
    )
    cost = (
        session.scalar(
            select(func.coalesce(func.sum(LlmUsage.cost_usd), 0.0)).where(
                LlmUsage.callout_id.in_(ids)
            )
        )
        or 0.0
    )

    def rate(part: int) -> float | None:
        return round(part / n, 4) if n else None

    return {
        "callouts": n,
        "by_state": dict(Counter(c.state for c in callouts)),
        "filled": len(filled),
        "filled_by_agent": len(by_agent),
        "fill_rate": rate(len(filled)),
        "agent_fill_rate": rate(len(by_agent)),
        "escalation_rate": rate(len(escalated)),
        "median_minutes_to_fill": round(statistics.median(minutes), 1) if minutes else None,
        "messages_per_fill": round(out_msgs / len(filled), 2) if filled else None,
        "llm_cost_usd": round(float(cost), 4),
        "llm_cost_per_callout": round(float(cost) / n, 4) if n else None,
    }

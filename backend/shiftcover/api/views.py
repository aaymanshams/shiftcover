"""JSON shapes for the dashboard. Client care notes and addresses are never included."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..agent.labels import shift_label
from ..models import (
    Agency,
    AuditEvent,
    Callout,
    Candidate,
    Caregiver,
    Job,
    LlmUsage,
    Message,
    Offer,
)


def agency(a: Agency) -> dict:
    return {
        "name": a.name,
        "city": a.city,
        "timezone": a.timezone,
        "auto_assign": a.auto_assign,
        "allow_overtime": a.allow_overtime,
        "personas_enabled": a.personas_enabled,
        "wave_size": a.wave_size,
        "wave_interval_minutes": a.wave_interval_minutes,
        "escalation_lead_minutes": a.escalation_lead_minutes,
        "oncall_name": a.oncall_name,
    }


def _name(session: Session, caregiver_id: int | None) -> str | None:
    if caregiver_id is None:
        return None
    cg = session.get(Caregiver, caregiver_id)
    return cg.name if cg else None


def callout_summary(session: Session, a: Agency, c: Callout) -> dict:
    shift = c.shift
    client = shift.client
    statuses = session.execute(
        select(Offer.status, func.count()).where(Offer.callout_id == c.id).group_by(Offer.status)
    ).all()
    return {
        "id": c.id,
        "state": c.state,
        "strategy": c.strategy,
        "shift_id": shift.id,
        "shift": shift_label(shift.start_at, shift.end_at, a.timezone),
        "shift_start": shift.start_at.isoformat(),
        "client": client.name,
        "client_area": client.neighborhood,
        "vip": client.is_vip,
        "original": _name(session, c.original_caregiver_id),
        "reason": c.reason,
        "wave": c.wave,
        "filled_by": _name(session, c.filled_by_id),
        "pending_caregiver": _name(session, c.pending_caregiver_id),
        "resolved_by": c.resolved_by,
        "escalation_reason": c.escalation_reason,
        "created_at": c.created_at.isoformat(),
        "deadline_at": c.deadline_at.isoformat(),
        "filled_at": c.filled_at.isoformat() if c.filled_at else None,
        "offers": {status: n for status, n in statuses},
    }


def message(m: Message) -> dict:
    return {
        "id": m.id,
        "sim_time": m.sim_time.isoformat(),
        "direction": m.direction,
        "party": m.party,
        "caregiver_id": m.caregiver_id,
        "client_id": m.client_id,
        "body": m.body,
        "callout_id": m.callout_id,
        "channel": m.channel,
        "kind": m.meta.get("kind"),
        "source": m.meta.get("source"),
        "parsed": m.meta.get("parsed"),
    }


def audit_event(e: AuditEvent) -> dict:
    return {
        "id": e.id,
        "sim_time": e.sim_time.isoformat(),
        "kind": e.kind,
        "reason": e.reason,
        "callout_id": e.callout_id,
        "data": e.data,
    }


def callout_detail(session: Session, a: Agency, c: Callout) -> dict:
    out = callout_summary(session, a, c)
    out["escalation_summary"] = c.escalation_summary
    names = dict(session.execute(select(Caregiver.id, Caregiver.name)).all())

    cands = session.scalars(
        select(Candidate)
        .where(Candidate.callout_id == c.id)
        .order_by(Candidate.eligible.desc(), Candidate.rank, Candidate.caregiver_id)
    ).all()
    out["candidates"] = [
        {
            "caregiver_id": x.caregiver_id,
            "name": names.get(x.caregiver_id),
            "eligible": x.eligible,
            "rank": x.rank,
            "score": x.score,
            "failures": x.failures,
            "breakdown": x.breakdown,
        }
        for x in cands
    ]
    out["offers_list"] = [
        {
            "id": o.id,
            "caregiver_id": o.caregiver_id,
            "name": names.get(o.caregiver_id),
            "wave": o.wave,
            "status": o.status,
            "sent_at": o.sent_at.isoformat(),
            "responded_at": o.responded_at.isoformat() if o.responded_at else None,
            "response_text": o.response_text,
            "decline_reason": o.decline_reason,
            "counter_start": o.counter_start.isoformat() if o.counter_start else None,
        }
        for o in session.scalars(select(Offer).where(Offer.callout_id == c.id).order_by(Offer.id))
    ]
    msgs = session.scalars(
        select(Message).where(Message.callout_id == c.id).order_by(Message.id)
    ).all()
    out["messages"] = [
        {**message(m), "name": names.get(m.caregiver_id) if m.caregiver_id else None} for m in msgs
    ]
    out["audit"] = [
        audit_event(e)
        for e in session.scalars(
            select(AuditEvent).where(AuditEvent.callout_id == c.id).order_by(AuditEvent.id)
        )
    ]
    out["timers"] = [
        {"kind": j.kind, "due_at": j.due_at.isoformat(), "status": j.status}
        for j in session.scalars(
            select(Job)
            .where(Job.callout_id == c.id, Job.kind.in_(["wave_timeout", "deadline"]))
            .order_by(Job.due_at)
        )
    ]
    cost = session.execute(
        select(
            func.coalesce(func.sum(LlmUsage.cost_usd), 0.0),
            func.coalesce(func.sum(LlmUsage.input_tokens + LlmUsage.output_tokens), 0),
            func.count(LlmUsage.id),
        ).where(LlmUsage.callout_id == c.id)
    ).one()
    out["llm"] = {"cost_usd": round(float(cost[0]), 5), "tokens": int(cost[1]), "calls": cost[2]}
    return out


def caregiver_list(session: Session) -> list[dict]:
    last = dict(
        session.execute(
            select(Message.caregiver_id, func.max(Message.id))
            .where(Message.caregiver_id.is_not(None))
            .group_by(Message.caregiver_id)
        ).all()
    )
    return [
        {
            "id": cg.id,
            "name": cg.name,
            "persona": cg.persona,
            "language": cg.preferred_language,
            "skills": cg.skills,
            "neighborhood": cg.neighborhood,
            "last_message_id": last.get(cg.id),
        }
        for cg in session.scalars(select(Caregiver).order_by(Caregiver.id))
    ]

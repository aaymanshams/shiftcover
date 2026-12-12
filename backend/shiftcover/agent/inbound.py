"""Handles one inbound caregiver text: parse it, then let code act on each intent."""

from dataclasses import dataclass, field
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..llm.client import record_usage
from ..llm.types import Intent, ParsedItem
from ..models import Callout, Caregiver, Message, Offer, Shift
from ..parsing.parser import parse_message
from .context import build_parse_context
from .labels import time_label
from .service import (
    Ctx,
    active_callout_for_shift,
    cancel_by_original,
    create_callout,
    get_agency,
    on_counter,
    on_decline,
    say,
    say_to_family,
    say_to_scheduler,
    start_outreach,
    try_accept,
    when,
)
from .state import audit

LATE_ALERT_MINUTES = 45


@dataclass
class InboundResult:
    message_id: int
    intents: list[str]
    actions: list[str] = field(default_factory=list)
    clarify: str | None = None
    callout_ids: list[int] = field(default_factory=list)


def handle_inbound(c: Ctx, cg: Caregiver, text: str, channel: str = "sim") -> InboundResult:
    agency = get_agency(c.session)
    ctx = build_parse_context(c.session, agency, cg, c.now)
    msg = Message(
        sim_time=c.now,
        direction="in",
        party="caregiver",
        caregiver_id=cg.id,
        phone=cg.phone,
        body=text,
        channel=channel,
    )
    c.session.add(msg)
    c.session.flush()

    outcome = parse_message(c.llm, ctx, text)
    parsed = outcome.parsed
    msg.meta = {
        "parsed": parsed.model_dump(mode="json"),
        "attempts": outcome.attempts,
        "errors": outcome.errors,
        "clarify": outcome.clarify,
        "provider": c.llm.name,
        "fallback": outcome.used_fallback,
        "latency_ms": round(sum(u.latency_ms for u in outcome.usages), 1),
    }
    result = InboundResult(msg.id, [i.intent.value for i in parsed.items], clarify=outcome.clarify)
    audit(
        c.session,
        c.now,
        "message_parsed",
        f"{cg.name}: {', '.join(result.intents)}",
        None,
        message_id=msg.id,
        caregiver_id=cg.id,
        parsed=msg.meta["parsed"],
        attempts=outcome.attempts,
        dropped_shift_ids=outcome.dropped_shift_ids,
    )

    if parsed.injection_attempt or all(i.intent == Intent.OTHER for i in parsed.items):
        kind = "injection_attempt" if parsed.injection_attempt else "off_topic"
        audit(
            c.session,
            c.now,
            kind,
            "Replied with the standard 'shift changes only' text",
            None,
            caregiver_id=cg.id,
            message_id=msg.id,
        )
        say(c, cg, "other")
        result.actions.append(kind)
        _record(c, outcome.usages, None)
        return result

    if outcome.clarify:
        _clarify(c, cg, outcome.clarify, ctx, text, result)
        _record(c, outcome.usages, None)
        return result

    for item in parsed.items:
        _act(c, cg, item, text, parsed.confidence, result)
    msg.callout_id = result.callout_ids[0] if result.callout_ids else None
    _record(c, outcome.usages, msg.callout_id)
    return result


def _record(c: Ctx, usages: list, callout_id: int | None) -> None:
    for usage in usages:
        record_usage(c.session, usage, callout_id)


def _clarify(c: Ctx, cg: Caregiver, kind: str, ctx, text: str, result: InboundResult) -> None:
    options_src = ctx.pending_offers if kind == "which_offer" else ctx.own_shifts
    options = " or ".join(s.label for s in options_src[:3]) + "?" if options_src else ""
    say(c, cg, f"clarify_{kind}", options=options)
    result.actions.append(f"clarify_{kind}")

    # A second unclear message in a row: stop guessing and ask a human to call them.
    since = c.now - timedelta(minutes=60)
    previous = c.session.scalars(
        select(Message).where(
            Message.caregiver_id == cg.id,
            Message.direction == "out",
            Message.sim_time >= since,
        )
    ).all()
    if any(str(m.meta.get("kind", "")).startswith("clarify_") for m in previous):
        agency = get_agency(c.session)
        callout_id = _offer_callout_id(c.session, cg.id)
        audit(
            c.session,
            c.now,
            "agent_unsure",
            "Second unclear message; asked a human to call",
            callout_id,
            caregiver_id=cg.id,
        )
        say_to_scheduler(
            c, agency, callout_id, "unsure", f"Unclear texts from {cg.name}. Please call them."
        )
        result.actions.append("scheduler_alert")


def _offer_callout_id(session: Session, cg_id: int) -> int | None:
    return session.scalar(
        select(Offer.callout_id)
        .where(Offer.caregiver_id == cg_id, Offer.status.in_(["pending", "counter"]))
        .order_by(Offer.id.desc())
        .limit(1)
    )


def _callout_for_offer(session: Session, cg_id: int, shift_id: int) -> Callout | None:
    return session.scalar(
        select(Callout)
        .join(Offer, Offer.callout_id == Callout.id)
        .where(Offer.caregiver_id == cg_id, Callout.shift_id == shift_id)
        .order_by(Callout.id.desc())
        .limit(1)
    )


def _act(
    c: Ctx, cg: Caregiver, item: ParsedItem, text: str, confidence: float, result: InboundResult
) -> None:
    agency = get_agency(c.session)
    intent = item.intent

    if intent == Intent.CALLOUT:
        if not item.shift_ids:
            say(c, cg, "no_matching_shift")
            result.actions.append("no_matching_shift")
        for sid in item.shift_ids:
            shift = c.session.get(Shift, sid)
            assert shift is not None
            existing = active_callout_for_shift(c.session, sid)
            if existing is not None:
                say(
                    c,
                    cg,
                    "callout_duplicate",
                    existing.id,
                    when=when(agency, shift, cg.preferred_language),
                )
                result.actions.append("callout_duplicate")
                continue
            if shift.caregiver_id != cg.id:
                say(c, cg, "no_matching_shift")
                continue
            reason = item.reason.value if item.reason else None
            callout = create_callout(c, shift, cg, reason)
            say(c, cg, "callout_ack", callout.id, when=when(agency, shift, cg.preferred_language))
            start_outreach(c, callout.id)
            result.callout_ids.append(callout.id)
            result.actions.append("callout_created")

    elif intent == Intent.RUNNING_LATE:
        if not item.shift_ids:
            say(c, cg, "no_matching_shift")
        for sid in item.shift_ids:
            shift = c.session.get(Shift, sid)
            assert shift is not None
            eta = item.eta_minutes
            audit(
                c.session,
                c.now,
                "running_late",
                f"{cg.name} running late ({eta or '?'} min)",
                None,
                caregiver_id=cg.id,
                shift_id=sid,
                eta_minutes=eta,
            )
            say(c, cg, "late_ack")
            say_to_family(
                c,
                shift.client,
                "family_late",
                None,
                set(),
                agency=agency.name.split(" (")[0],
                eta=eta or "a few",
                time=time_label(shift.start_at, agency.timezone),
            )
            if eta is not None and eta >= LATE_ALERT_MINUTES:
                say_to_scheduler(
                    c,
                    agency,
                    None,
                    "late",
                    f"{cg.name} is ~{eta} min late for {when(agency, shift)}.",
                )
            result.actions.append("running_late")

    elif intent == Intent.CANCEL_CALLOUT:
        for sid in item.shift_ids:
            shift = c.session.get(Shift, sid)
            assert shift is not None
            own_callout = c.session.scalar(
                select(Callout)
                .where(Callout.shift_id == sid, Callout.original_caregiver_id == cg.id)
                .order_by(Callout.id.desc())
                .limit(1)
            )
            if own_callout is None:
                say(c, cg, "cancel_ack", when=when(agency, shift, cg.preferred_language))
                continue
            result.actions.append(cancel_by_original(c, own_callout.id, cg))
            result.callout_ids.append(own_callout.id)

    elif intent in (Intent.ACCEPT, Intent.DECLINE, Intent.COUNTER_OFFER):
        if not item.shift_ids:
            _reply_without_offer(c, cg, result)
            return
        for sid in item.shift_ids:
            offer_callout = _callout_for_offer(c.session, cg.id, sid)
            if offer_callout is None:
                _reply_without_offer(c, cg, result)
                continue
            callout_id = offer_callout.id
            result.callout_ids.append(callout_id)
            if intent == Intent.ACCEPT:
                result.actions.append(try_accept(c, callout_id, cg.id, text, confidence))
            elif intent == Intent.DECLINE:
                reason = item.reason.value if item.reason else None
                on_decline(c, callout_id, cg, text, reason)
                result.actions.append("declined")
            else:
                assert item.proposed_start is not None
                result.actions.append(on_counter(c, callout_id, cg, text, item.proposed_start))


def _reply_without_offer(c: Ctx, cg: Caregiver, result: InboundResult) -> None:
    """A yes/no with no open offer: usually a late reply to an offer that was already covered."""
    recent = c.session.scalar(
        select(Offer)
        .where(
            Offer.caregiver_id == cg.id,
            Offer.status.in_(["superseded", "withdrawn"]),
            Offer.sent_at >= c.now - timedelta(hours=12),
        )
        .order_by(Offer.id.desc())
        .limit(1)
    )
    agency = get_agency(c.session)
    if recent is not None:
        callout = c.session.get(Callout, recent.callout_id)
        assert callout is not None
        say(
            c,
            cg,
            "already_covered",
            callout.id,
            when=when(agency, callout.shift, cg.preferred_language),
        )
        result.actions.append("already_covered")
    else:
        say(c, cg, "no_open_offer")
        result.actions.append("no_open_offer")

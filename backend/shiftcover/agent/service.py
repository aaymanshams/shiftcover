"""The callout agent.

Code decides who is eligible, who gets an offer, what state comes next and when to stop and ask a
human. The LLM is only used (elsewhere) to read replies and word messages.

Every function that changes a callout first takes a row lock on it with lock_callout(), so two
replies, a timer and a scheduler click can never interleave on the same callout.
"""

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..llm.client import LlmProvider
from ..matching import check_all, rank_candidates
from ..messaging.outbox import Effects, Outgoing
from ..models import Agency, Callout, Candidate, Caregiver, Client, Offer, Shift
from ..profiles import caregiver_profiles, policy_for, shift_request
from ..sim.personas import plan_reply
from .jobs import cancel_jobs, schedule
from .labels import date_label, first_name, shift_label, short_name, time_label
from .state import ACTIVE, State, audit, transition

ESCALATION_TEXT = {
    "vip": "VIP client: a scheduler chooses the replacement",
    "no_candidates": "No caregiver passes the hard constraints",
    "exhausted": "Every eligible caregiver was contacted and nobody accepted",
    "deadline": "Shift starts soon and is still open",
}
BASELINE_CALL_MINUTES = 10  # baseline: one phone call at a time, ~10 min per attempt
LOW_CONFIDENCE = 0.5


@dataclass
class Ctx:
    session: Session
    now: datetime
    llm: LlmProvider
    fx: Effects = field(default_factory=Effects)
    seed: str = "demo"  # salt for persona randomness


# --- small helpers -------------------------------------------------------------


def get_agency(session: Session) -> Agency:
    agency = session.scalar(select(Agency).order_by(Agency.id).limit(1))
    if agency is None:
        raise RuntimeError("no agency: run the seed first")
    return agency


def lock_callout(session: Session, callout_id: int) -> Callout:
    return session.execute(
        select(Callout)
        .where(Callout.id == callout_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one()


def _lock_caregiver(session: Session, caregiver_id: int) -> Caregiver:
    # Lock order is always callout first, then caregiver, so two paths cannot deadlock.
    return session.execute(
        select(Caregiver)
        .where(Caregiver.id == caregiver_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one()


def wave_settings(agency: Agency, strategy: str) -> tuple[int, int, str]:
    if strategy == "baseline":
        return 1, BASELINE_CALL_MINUTES, "seniority"
    return agency.wave_size, agency.wave_interval_minutes, "score"


def when(agency: Agency, shift: Shift, language: str = "en") -> str:
    return shift_label(shift.start_at, shift.end_at, agency.timezone, language)


def say(c: Ctx, cg: Caregiver, kind: str, callout_id: int | None = None, **facts: object) -> None:
    facts.setdefault("first_name", first_name(cg.name))
    c.fx.add(
        Outgoing(
            party="caregiver",
            phone=cg.phone,
            kind=kind,
            language=cg.preferred_language,
            facts={k: str(v) for k, v in facts.items()},
            callout_id=callout_id,
            caregiver_id=cg.id,
            allowed_names={first_name(cg.name)},
        )
    )


def say_to_family(
    c: Ctx, client: Client, kind: str, callout_id: int | None, allowed: set[str], **facts: object
) -> None:
    c.fx.add(
        Outgoing(
            party="family",
            phone=client.family_phone,
            kind=kind,
            language=client.language_required or "en",
            facts={k: str(v) for k, v in facts.items()},
            callout_id=callout_id,
            client_id=client.id,
            allowed_names=allowed,
        )
    )


def say_to_scheduler(
    c: Ctx, agency: Agency, callout_id: int | None, reason: str, summary: str
) -> None:
    c.fx.add(
        Outgoing(
            party="scheduler",
            phone=agency.oncall_phone,
            kind="scheduler_escalation" if callout_id else "scheduler_alert",
            language="en",
            facts={"callout_id": str(callout_id), "reason": reason, "summary": summary},
            callout_id=callout_id,
        )
    )


def _offers(session: Session, callout_id: int) -> list[Offer]:
    return list(
        session.scalars(select(Offer).where(Offer.callout_id == callout_id).order_by(Offer.id))
    )


# --- creating a callout ----------------------------------------------------------


def create_callout(
    c: Ctx, shift: Shift, cg: Caregiver, reason: str | None, strategy: str = "agent"
) -> Callout:
    agency = get_agency(c.session)
    callout = Callout(
        shift_id=shift.id,
        original_caregiver_id=cg.id,
        state=State.OPEN.value,
        reason=reason,
        strategy=strategy,
        created_at=c.now,
        deadline_at=shift.start_at - timedelta(minutes=agency.escalation_lead_minutes),
    )
    c.session.add(callout)
    c.session.flush()
    shift.caregiver_id = None
    shift.status = "open"
    audit(
        c.session,
        c.now,
        "callout_created",
        f"{cg.name} cannot work the shift ({reason or 'no reason given'})",
        callout.id,
        shift_id=shift.id,
        caregiver_id=cg.id,
        strategy=strategy,
        deadline=callout.deadline_at.isoformat(),
    )
    return callout


def start_outreach(c: Ctx, callout_id: int) -> None:
    callout = lock_callout(c.session, callout_id)
    if callout.state != State.OPEN.value:
        return
    agency = get_agency(c.session)
    shift = callout.shift
    ranked = rank_and_store(c, callout, agency)
    eligible = [r for r in ranked if r.eligible]

    if shift.client.is_vip:
        escalate(c, callout, "vip")
        return
    if not eligible:
        escalate(c, callout, "no_candidates")
        return
    if c.now >= callout.deadline_at:
        # Short notice: tell a human right away, but still send one wave so a yes can land.
        escalate(c, callout, "deadline")
        _send_batch(c, callout, agency)
        return
    transition(c.session, callout, State.OUTREACH, c.now, f"{len(eligible)} eligible caregivers")
    schedule(c.session, "deadline", callout.deadline_at, callout.id)
    advance_outreach(c, callout, "start")


def rank_and_store(c: Ctx, callout: Callout, agency: Agency) -> list:
    shift = callout.shift
    _, _, order = wave_settings(agency, callout.strategy)
    profiles = caregiver_profiles(c.session, agency.id, shift.start_at, shift.end_at, c.now)
    ranked = rank_candidates(
        profiles, shift_request(shift, callout.original_caregiver_id), policy_for(agency), order
    )
    for r in ranked:
        c.session.add(
            Candidate(
                callout_id=callout.id,
                caregiver_id=r.caregiver_id,
                eligible=r.eligible,
                rank=r.rank,
                score=r.score,
                failures=[{"code": f.code, "detail": f.detail} for f in r.failures],
                breakdown=r.breakdown,
            )
        )
    failure_counts = Counter(f.code for r in ranked for f in r.failures)
    eligible = [r for r in ranked if r.eligible]
    audit(
        c.session,
        c.now,
        "candidates_ranked",
        f"{len(eligible)} of {len(ranked)} caregivers pass all hard constraints",
        callout.id,
        order=order,
        top=[
            {"caregiver_id": r.caregiver_id, "rank": r.rank, "score": r.score} for r in eligible[:5]
        ],
        failure_counts=dict(failure_counts),
    )
    return ranked


# --- outreach waves ---------------------------------------------------------------


def advance_outreach(c: Ctx, callout: Callout, why: str) -> None:
    """Send the next wave. If nobody is left: wait for open offers, or escalate."""
    agency = get_agency(c.session)
    sent = _send_batch(c, callout, agency)
    if sent:
        return
    pending = [o for o in _offers(c.session, callout.id) if o.status == "pending"]
    if why == "early" and pending:
        return  # the current wave's timer will decide
    escalate(c, callout, "exhausted")


def _send_batch(c: Ctx, callout: Callout, agency: Agency) -> int:
    size, interval, _ = wave_settings(agency, callout.strategy)
    shift = callout.shift
    offered = {o.caregiver_id for o in _offers(c.session, callout.id)}
    queue = c.session.scalars(
        select(Candidate)
        .where(Candidate.callout_id == callout.id, Candidate.eligible.is_(True))
        .order_by(Candidate.rank)
    ).all()
    queue = [q for q in queue if q.caregiver_id not in offered]
    if not queue:
        return 0

    # Re-check the next people against fresh data: someone may have been booked since ranking.
    batch: list[Candidate] = []
    policy = policy_for(agency)
    req = shift_request(shift, callout.original_caregiver_id)
    for cand in queue:
        if len(batch) == size:
            break
        prof = caregiver_profiles(
            c.session, agency.id, shift.start_at, shift.end_at, c.now, [cand.caregiver_id]
        )[0]
        failures = check_all(prof, req, policy)
        if failures:
            cand.eligible = False
            cand.failures = [{"code": f.code, "detail": f.detail} for f in failures]
            audit(
                c.session,
                c.now,
                "candidate_dropped",
                "No longer eligible at send time",
                callout.id,
                caregiver_id=cand.caregiver_id,
                failures=cand.failures,
            )
            continue
        batch.append(cand)
    if not batch:
        return 0

    callout.wave += 1
    for cand in batch:
        cg = c.session.get(Caregiver, cand.caregiver_id)
        assert cg is not None
        offer = Offer(callout_id=callout.id, caregiver_id=cg.id, wave=callout.wave, sent_at=c.now)
        c.session.add(offer)
        c.session.flush()
        say(
            c,
            cg,
            "offer",
            callout.id,
            when=when(agency, shift, cg.preferred_language),
            area=shift.client.neighborhood,
        )
        _maybe_schedule_persona(c, agency, cg, offer, shift)
    audit(
        c.session,
        c.now,
        "wave_sent",
        f"Wave {callout.wave}: offered to {len(batch)} caregiver(s)",
        callout.id,
        wave=callout.wave,
        caregiver_ids=[b.caregiver_id for b in batch],
        ranks=[b.rank for b in batch],
    )
    cancel_jobs(c.session, callout.id, {"wave_timeout"})  # an earlier wave may have ended early
    schedule(
        c.session,
        "wave_timeout",
        c.now + timedelta(minutes=interval),
        callout.id,
        wave=callout.wave,
    )
    return len(batch)


def _maybe_schedule_persona(
    c: Ctx, agency: Agency, cg: Caregiver, offer: Offer, shift: Shift
) -> None:
    if not agency.personas_enabled:
        return
    s = get_settings()
    if s.twilio_enabled and s.demo_whatsapp_to and cg.id == s.demo_whatsapp_caregiver_id:
        return  # a real person answers for this one
    plan = plan_reply(
        cg.persona,
        cg.acceptance_rate,
        shift.start_at,
        agency.timezone,
        f"{c.seed}:{shift.id}:{cg.id}",
    )
    if plan is None:
        return
    schedule(
        c.session,
        "simulated_text",
        c.now + plan.delay,
        offer.callout_id,
        caregiver_id=cg.id,
        text=plan.text,
        offer_id=offer.id,
    )


def on_wave_timeout(c: Ctx, callout_id: int, wave: int) -> None:
    callout = lock_callout(c.session, callout_id)
    if callout.state != State.OUTREACH.value or callout.wave != wave:
        return
    audit(c.session, c.now, "wave_timeout", f"No acceptance within wave {wave}", callout.id)
    advance_outreach(c, callout, "timeout")


def on_deadline(c: Ctx, callout_id: int) -> None:
    callout = lock_callout(c.session, callout_id)
    if callout.state in (State.OPEN.value, State.OUTREACH.value):
        escalate(c, callout, "deadline")


# --- replies to offers -----------------------------------------------------------


def latest_offer(session: Session, callout_id: int, caregiver_id: int) -> Offer | None:
    return session.scalar(
        select(Offer)
        .where(Offer.callout_id == callout_id, Offer.caregiver_id == caregiver_id)
        .order_by(Offer.id.desc())
        .limit(1)
    )


def try_accept(c: Ctx, callout_id: int, cg_id: int, text: str = "", confidence: float = 1.0) -> str:
    """The only way a caregiver's yes becomes an assignment. Exactly one winner per callout.

    The callout row is locked first. A second acceptance that arrives while the first is being
    processed waits on the lock, then sees the callout already filled and gets "already covered".
    """
    callout = lock_callout(c.session, callout_id)
    cg = _lock_caregiver(c.session, cg_id)
    agency = get_agency(c.session)
    shift = callout.shift
    offer = latest_offer(c.session, callout.id, cg.id)
    label = when(agency, shift, cg.preferred_language)

    if offer is not None:
        offer.responded_at = c.now
        offer.response_text = text

    if callout.state == State.FILLED.value:
        if offer is not None and offer.status in ("pending", "counter"):
            offer.status = "superseded"
        audit(
            c.session,
            c.now,
            "accept_too_late",
            "Callout already filled",
            callout.id,
            caregiver_id=cg.id,
        )
        say(c, cg, "already_covered", callout.id, when=label)
        return "already_covered"
    if callout.state == State.CANCELLED.value:
        say(c, cg, "no_longer_needed", callout.id, when=label)
        return "cancelled"
    if callout.state == State.PENDING_APPROVAL.value and callout.pending_caregiver_id != cg.id:
        if offer is not None:
            offer.status = "backup"
        audit(
            c.session,
            c.now,
            "backup_accept",
            "Someone else is awaiting approval",
            callout.id,
            caregiver_id=cg.id,
        )
        say(c, cg, "backup_ack", callout.id, when=label)
        return "backup"

    prof = caregiver_profiles(c.session, agency.id, shift.start_at, shift.end_at, c.now, [cg.id])[0]
    failures = check_all(
        prof, shift_request(shift, callout.original_caregiver_id), policy_for(agency)
    )
    if failures:
        if offer is not None:
            offer.status = "declined"
            offer.decline_reason = "not eligible at accept time"
        audit(
            c.session,
            c.now,
            "accept_rejected",
            "Fails hard constraints at accept time",
            callout.id,
            caregiver_id=cg.id,
            failures=[{"code": f.code, "detail": f.detail} for f in failures],
        )
        say(c, cg, "cannot_take", callout.id, when=label)
        if callout.state == State.OUTREACH.value and not _has_pending(c.session, callout.id):
            advance_outreach(c, callout, "early")
        return "ineligible"

    if offer is not None:
        offer.status = "accepted"

    needs_human = []
    if shift.client.is_vip:
        needs_human.append("vip client")
    if not agency.auto_assign:
        needs_human.append("agency requires approval")
    if callout.state == State.ESCALATED.value:
        needs_human.append("callout already escalated")
    if confidence < LOW_CONFIDENCE:
        needs_human.append(f"low confidence reading the reply ({confidence:.2f})")

    if needs_human:
        transition(
            c.session,
            callout,
            State.PENDING_APPROVAL,
            c.now,
            "Accepted; waiting for a scheduler: " + ", ".join(needs_human),
            caregiver_id=cg.id,
        )
        callout.pending_caregiver_id = cg.id
        cancel_jobs(c.session, callout.id, {"wave_timeout"})
        say(c, cg, "pending_approval", callout.id, when=label)
        say_to_scheduler(
            c,
            agency,
            callout.id,
            "approval needed",
            f"{cg.name} accepted {when(agency, shift)}. Approve in the dashboard.",
        )
        return "pending_approval"

    fill(c, callout, cg, resolved_by="agent")
    return "filled"


def _has_pending(session: Session, callout_id: int) -> bool:
    return any(o.status == "pending" for o in _offers(session, callout_id))


def on_decline(c: Ctx, callout_id: int, cg: Caregiver, text: str, reason: str | None) -> None:
    callout = lock_callout(c.session, callout_id)
    offer = latest_offer(c.session, callout.id, cg.id)
    if offer is None:
        return
    offer.status = "declined"
    offer.responded_at = c.now
    offer.response_text = text
    offer.decline_reason = reason
    audit(
        c.session,
        c.now,
        "offer_declined",
        f"{cg.name} declined ({reason or 'no reason'})",
        callout.id,
        caregiver_id=cg.id,
    )
    say(c, cg, "decline_ack", callout.id)
    if callout.state == State.OUTREACH.value and not _has_pending(c.session, callout.id):
        advance_outreach(c, callout, "early")


def on_counter(c: Ctx, callout_id: int, cg: Caregiver, text: str, proposed: str) -> str:
    """Record a counter-offer. Changing a client's visit time is a human decision, so the agent
    never accepts one on its own; it keeps looking and shows the option to the scheduler."""
    callout = lock_callout(c.session, callout_id)
    agency = get_agency(c.session)
    shift = callout.shift
    tz = ZoneInfo(agency.timezone)
    hh, mm = (int(x) for x in proposed.split(":"))
    start_local = shift.start_at.astimezone(tz)
    counter_start = datetime(
        start_local.year, start_local.month, start_local.day, hh, mm, tzinfo=tz
    )
    if counter_start <= start_local:
        # "I can do 8" for an 8:00 shift is a yes, not a counter-offer.
        return try_accept(c, callout_id, cg.id, text)

    offer = latest_offer(c.session, callout.id, cg.id)
    if offer is None:
        return "no_offer"
    delay = (counter_start - start_local).total_seconds() / 60
    within_policy = (
        delay <= agency.max_counter_delay_minutes
        and counter_start < shift.end_at.astimezone(tz) - timedelta(hours=1)
    )
    offer.status = "counter"
    offer.responded_at = c.now
    offer.response_text = text
    offer.counter_start = counter_start
    audit(
        c.session,
        c.now,
        "counter_offer",
        f"{cg.name} offered to start at {proposed} ({delay:.0f} min late)",
        callout.id,
        caregiver_id=cg.id,
        proposed=proposed,
        delay_minutes=delay,
        within_policy=within_policy,
    )
    say(c, cg, "counter_ack", callout.id, proposed=time_label(counter_start, agency.timezone))
    if callout.state == State.OUTREACH.value and not _has_pending(c.session, callout.id):
        advance_outreach(c, callout, "early")
    return "counter"


# --- filling and closing ------------------------------------------------------------


def fill(
    c: Ctx,
    callout: Callout,
    cg: Caregiver,
    resolved_by: str,
    counter_offer: Offer | None = None,
) -> None:
    agency = get_agency(c.session)
    shift = callout.shift
    original_start = shift.start_at
    if counter_offer is not None and counter_offer.counter_start is not None:
        shift.start_at = counter_offer.counter_start
    shift.caregiver_id = cg.id
    shift.status = "scheduled"
    callout.filled_by_id = cg.id
    callout.filled_at = c.now
    callout.resolved_by = resolved_by
    callout.pending_caregiver_id = None
    transition(
        c.session,
        callout,
        State.FILLED,
        c.now,
        f"Assigned to {cg.name} ({resolved_by})",
        caregiver_id=cg.id,
        counter_start=shift.start_at.isoformat() if counter_offer else None,
    )

    for offer in _offers(c.session, callout.id):
        if offer.caregiver_id == cg.id:
            offer.status = "accepted"
        elif offer.status in ("pending", "counter", "backup", "accepted"):
            offer.status = "superseded"
            other = c.session.get(Caregiver, offer.caregiver_id)
            assert other is not None
            say(
                c,
                other,
                "already_covered",
                callout.id,
                when=when(agency, shift, other.preferred_language),
            )
    cancel_jobs(c.session, callout.id)

    say(c, cg, "confirm_assignment", callout.id, when=when(agency, shift, cg.preferred_language))
    client = shift.client
    family_language = client.language_required or "en"
    family_facts = {
        "agency": agency.name.split(" (")[0],
        "time": time_label(original_start, agency.timezone),
        "date": date_label(original_start, agency.timezone, family_language),
        "caregiver": short_name(cg.name),
    }
    if counter_offer is not None:
        say_to_family(
            c,
            client,
            "family_filled_counter",
            callout.id,
            {first_name(cg.name)},
            proposed=time_label(shift.start_at, agency.timezone),
            **family_facts,
        )
    else:
        say_to_family(c, client, "family_filled", callout.id, {first_name(cg.name)}, **family_facts)
    if callout.original_caregiver_id is not None:
        original = c.session.get(Caregiver, callout.original_caregiver_id)
        assert original is not None
        say(
            c,
            original,
            "thank_original",
            callout.id,
            when=when(agency, shift, original.preferred_language),
        )


def escalate(c: Ctx, callout: Callout, reason: str) -> None:
    agency = get_agency(c.session)
    summary, short = build_summary(c.session, agency, callout, reason)
    transition(c.session, callout, State.ESCALATED, c.now, ESCALATION_TEXT[reason], code=reason)
    callout.escalation_reason = reason
    callout.escalation_summary = summary
    callout.escalated_at = c.now
    cancel_jobs(c.session, callout.id, {"wave_timeout", "deadline"})
    audit(
        c.session,
        c.now,
        "escalated",
        ESCALATION_TEXT[reason],
        callout.id,
        code=reason,
        summary=summary,
    )
    say_to_scheduler(c, agency, callout.id, reason, short)


def build_summary(
    session: Session, agency: Agency, callout: Callout, reason: str
) -> tuple[str, str]:
    """Full text for the dashboard and a short one for the on-call scheduler's phone."""
    shift = callout.shift
    client = shift.client
    original = session.get(Caregiver, callout.original_caregiver_id or 0)
    initials = "".join(p[0] for p in client.name.split())
    offers = _offers(session, callout.id)
    by_status = Counter(o.status for o in offers)

    lines = [
        f"Reason: {ESCALATION_TEXT[reason]}.",
        f"Shift: {when(agency, shift)}, client {client.name} ({client.neighborhood})"
        + (" [VIP]" if client.is_vip else ""),
        f"Called out: {original.name if original else 'n/a'} ({callout.reason or 'no reason'})",
        f"Contacted: {len(offers)}",
    ]
    for o in offers:
        detail = o.status
        if o.status == "declined":
            detail = f"declined ({o.decline_reason or 'no reason'})"
        elif o.status == "counter" and o.counter_start:
            detail = f"counter-offer, can start {time_label(o.counter_start, agency.timezone)}"
        elif o.status == "pending":
            detail = "no reply yet"
        lines.append(f"  - {o.caregiver.name}: {detail}")
    offered = {o.caregiver_id for o in offers}
    remaining = session.scalars(
        select(Candidate)
        .where(Candidate.callout_id == callout.id, Candidate.eligible.is_(True))
        .order_by(Candidate.rank)
    ).all()
    remaining = [r for r in remaining if r.caregiver_id not in offered][:3]
    if remaining:
        lines.append("Not yet contacted:")
        for r in remaining:
            cg = session.get(Caregiver, r.caregiver_id)
            assert cg is not None
            lines.append(f"  - {cg.name} (score {r.score:.2f})")
    ineligible = session.scalars(
        select(Candidate).where(Candidate.callout_id == callout.id, Candidate.eligible.is_(False))
    ).all()
    codes = Counter(f["code"] for cand in ineligible for f in cand.failures)
    if codes:
        lines.append("Excluded by rules: " + ", ".join(f"{k} {v}" for k, v in codes.most_common()))

    short = (
        f"{when(agency, shift)}, client {initials} ({client.neighborhood})"
        f"{' VIP' if client.is_vip else ''}. Contacted {len(offers)}: "
        f"{by_status.get('declined', 0)} declined, {by_status.get('counter', 0)} counter, "
        f"{by_status.get('pending', 0)} no reply. See dashboard."
    )
    return "\n".join(lines), short


def cancel_by_original(c: Ctx, callout_id: int, cg: Caregiver) -> str:
    """The caregiver who called out can work after all."""
    callout = lock_callout(c.session, callout_id)
    agency = get_agency(c.session)
    shift = callout.shift
    label = when(agency, shift, cg.preferred_language)
    if callout.state == State.FILLED.value:
        say(c, cg, "cancel_too_late", callout.id, when=label)
        return "too_late"
    if State(callout.state) not in ACTIVE:
        return "closed"
    shift.caregiver_id = cg.id
    shift.status = "scheduled"
    _withdraw_offers(c, callout, agency)
    callout.resolved_by = "original"
    transition(
        c.session, callout, State.CANCELLED, c.now, f"{cg.name} can work the shift after all"
    )
    cancel_jobs(c.session, callout.id)
    say(c, cg, "cancel_ack", callout.id, when=label)
    return "cancelled"


def _withdraw_offers(c: Ctx, callout: Callout, agency: Agency) -> None:
    for offer in _offers(c.session, callout.id):
        if offer.status in ("pending", "counter", "backup", "accepted"):
            offer.status = "withdrawn"
            other = c.session.get(Caregiver, offer.caregiver_id)
            assert other is not None
            say(
                c,
                other,
                "no_longer_needed",
                callout.id,
                when=when(agency, callout.shift, other.preferred_language),
            )


def active_callout_for_shift(session: Session, shift_id: int) -> Callout | None:
    return session.scalar(
        select(Callout)
        .where(Callout.shift_id == shift_id, Callout.state.in_([s.value for s in ACTIVE]))
        .order_by(Callout.id.desc())
        .limit(1)
    )

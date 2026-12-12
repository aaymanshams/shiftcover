"""Demo controls: reset, random callout, and the one-click guided scenario."""

import random
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from .agent.jobs import schedule
from .agent.service import Ctx, active_callout_for_shift, get_agency
from .agent.state import audit
from .clock import set_sim_time, set_speed, sim_now
from .matching import rank_candidates
from .models import Candidate, Caregiver, Client, Shift
from .profiles import caregiver_profiles, policy_for, shift_request
from .seed import TZ, seed, wipe
from .sim.personas import callout_text

GUIDED_SPEED = 15.0  # 11 simulated minutes play out in about 45 seconds

# (minutes after 05:00, who, English text, Spanish text)
GUIDED_SCRIPT = [
    (0.5, "original", "sick, can't make my 8 AM shift", "estoy enferma, no puedo ir a las 8"),
    (3, 1, "sorry can't today, my daughter is home sick", "no puedo hoy, mi hija esta enferma"),
    (5, 2, "no sorry, I have another client then", "no puedo, lo siento, tengo otro cliente"),
    (8, 3, "I can do 9 instead of 8", "puedo a las 9 en vez de las 8"),
    (11, 4, "yes I can take it", "si, lo tomo"),
]


def reset_demo(session: Session, base: datetime | None = None) -> None:
    today = (base or datetime.now(TZ)).astimezone(TZ).date()
    wipe(session)
    seed(session, today)


def trigger_random_callout(session: Session, rng: random.Random | None = None) -> dict:
    """Pick an assigned shift starting 2-24h from now; its caregiver texts a callout."""
    rng = rng or random.Random()
    now = sim_now(session)
    shifts = session.scalars(
        select(Shift).where(
            Shift.caregiver_id.is_not(None),
            Shift.status == "scheduled",
            Shift.start_at >= now + timedelta(hours=2),
            Shift.start_at <= now + timedelta(hours=24),
        )
    ).all()
    shifts = [s for s in shifts if active_callout_for_shift(session, s.id) is None]
    if not shifts:
        return {"ok": False, "detail": "No upcoming shifts in the next 24 hours"}
    shift = rng.choice(shifts)
    cg = session.get(Caregiver, shift.caregiver_id)
    assert cg is not None
    agency = get_agency(session)
    start_local = shift.start_at.astimezone(ZoneInfo(agency.timezone))
    text = callout_text(cg.preferred_language, start_local, rng)
    if (start_local.date() - now.astimezone(ZoneInfo(agency.timezone)).date()).days == 1:
        text += " tomorrow" if cg.preferred_language == "en" else " manana"
    schedule(session, "simulated_text", now, None, caregiver_id=cg.id, text=text, scripted=True)
    return {"ok": True, "shift_id": shift.id, "caregiver": cg.name, "text": text}


def _guided_shift(session: Session, day_start: datetime) -> Shift | None:
    agency = get_agency(session)
    eight = datetime.combine(day_start.date(), time(8, 0), tzinfo=TZ).astimezone(UTC)
    candidates = session.scalars(
        select(Shift)
        .join(Client)
        .where(Shift.start_at == eight, Shift.caregiver_id.is_not(None), Client.is_vip.is_(False))
        .order_by(Shift.id)
    ).all()
    for shift in candidates:
        profiles = caregiver_profiles(session, agency.id, shift.start_at, shift.end_at, day_start)
        ranked = rank_candidates(
            profiles, shift_request(shift, shift.caregiver_id), policy_for(agency)
        )
        if sum(r.eligible for r in ranked) >= 6:
            return shift
    return None


def start_guided_demo(session: Session) -> dict:
    """Fresh data, clock at 05:00, then a scripted callout: two declines, a counter-offer, a fill.

    The script picks repliers by rank at run time, so it works whatever the ranking is. Random
    personas are switched off so only the script replies.
    """
    reset_demo(session)
    agency = get_agency(session)
    agency.personas_enabled = False
    session.flush()
    tz = ZoneInfo(agency.timezone)
    day_start = sim_now(session).astimezone(tz).replace(hour=5, minute=0, second=0, microsecond=0)
    shift = None
    for offset in range(4):  # today, or the next weekday with a suitable 8 AM visit
        day = day_start + timedelta(days=offset)
        shift = _guided_shift(session, day)
        if shift is not None:
            day_start = day
            break
    if shift is None:
        return {"ok": False, "detail": "No suitable 8 AM shift found"}

    set_sim_time(session, day_start.astimezone(UTC))
    set_speed(session, GUIDED_SPEED)
    original = session.get(Caregiver, shift.caregiver_id)
    assert original is not None
    for minutes, who, en, es in GUIDED_SCRIPT:
        due = day_start + timedelta(minutes=minutes)
        if who == "original":
            text = es if original.preferred_language == "es" else en
            schedule(
                session,
                "simulated_text",
                due,
                None,
                caregiver_id=original.id,
                text=text,
                scripted=True,
            )
        else:
            schedule(
                session,
                "scripted_reply",
                due,
                None,
                shift_id=shift.id,
                rank=who,
                text_en=en,
                text_es=es,
            )
    schedule(session, "demo_end", day_start + timedelta(minutes=12), None)
    audit(session, day_start, "guided_demo", "Guided demo started", None, shift_id=shift.id)
    return {"ok": True, "shift_id": shift.id, "starts": day_start.isoformat()}


def run_scripted_reply(c: Ctx, payload: dict) -> None:
    from .agent.inbound import handle_inbound

    callout = active_callout_for_shift(c.session, int(payload["shift_id"]))
    if callout is None:
        return
    cand = c.session.scalar(
        select(Candidate).where(
            Candidate.callout_id == callout.id, Candidate.rank == int(payload["rank"])
        )
    )
    if cand is None:
        return
    cg = c.session.get(Caregiver, cand.caregiver_id)
    assert cg is not None
    text = payload["text_es"] if cg.preferred_language == "es" else payload["text_en"]
    handle_inbound(c, cg, text, channel="sim")


def end_guided_demo(c: Ctx) -> None:
    set_speed(c.session, 1.0)
    audit(c.session, c.now, "guided_demo", "Guided demo finished; clock back to 1x", None)

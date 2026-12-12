"""Convert database rows into the plain types the matching engine works on."""

from collections import Counter
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from .matching import AgencyPolicy, AssignedShift, CaregiverProfile, ClientProfile, ShiftRequest
from .models import Agency, Callout, Caregiver, Client, Shift


def policy_for(agency: Agency) -> AgencyPolicy:
    return AgencyPolicy(
        timezone=agency.timezone,
        allow_overtime=agency.allow_overtime,
        max_weekly_hours=agency.max_weekly_hours,
    )


def client_profile(client: Client) -> ClientProfile:
    return ClientProfile(
        id=client.id,
        lat=client.lat,
        lon=client.lon,
        gender_preference=client.gender_preference,
        language_required=client.language_required,
        has_pets=client.has_pets,
        is_vip=client.is_vip,
        preferred_caregiver_ids=frozenset(client.preferred_caregiver_ids or []),
        do_not_send_ids=frozenset(client.do_not_send_ids or []),
    )


def shift_request(shift: Shift, original_caregiver_id: int | None = None) -> ShiftRequest:
    return ShiftRequest(
        shift_id=shift.id,
        client=client_profile(shift.client),
        start=shift.start_at,
        end=shift.end_at,
        required_skills=frozenset(shift.required_skills or []),
        original_caregiver_id=original_caregiver_id,
    )


def _availability(raw: dict) -> dict[int, list[tuple[int, int]]]:
    return {int(day): [(int(a), int(b)) for a, b in windows] for day, windows in raw.items()}


def caregiver_profile(
    cg: Caregiver,
    assigned: list[AssignedShift],
    visits: dict[int, int],
    called_out_days: frozenset[date] = frozenset(),
) -> CaregiverProfile:
    return CaregiverProfile(
        id=cg.id,
        name=cg.name,
        gender=cg.gender,
        languages=frozenset(cg.languages or []),
        skills=frozenset(cg.skills or []),
        home_lat=cg.home_lat,
        home_lon=cg.home_lon,
        availability=_availability(cg.availability or {}),
        cpr_expires=cg.cpr_expires,
        tb_expires=cg.tb_expires,
        pet_allergy=cg.pet_allergy,
        acceptance_rate=cg.acceptance_rate,
        hire_date=cg.hire_date,
        assigned_shifts=tuple(assigned),
        past_visits_by_client=visits,
        called_out_days=called_out_days,
    )


def caregiver_profiles(
    session: Session,
    agency_id: int,
    window_start: datetime,
    window_end: datetime,
    now: datetime,
    caregiver_ids: list[int] | None = None,
) -> list[CaregiverProfile]:
    """Profiles with every booked shift within 8 days of the window (enough for weekly hours)."""
    q = select(Caregiver).where(Caregiver.agency_id == agency_id).order_by(Caregiver.id)
    if caregiver_ids is not None:
        q = q.where(Caregiver.id.in_(caregiver_ids))
    caregivers = list(session.scalars(q))
    ids = [c.id for c in caregivers]

    lo, hi = window_start - timedelta(days=8), window_end + timedelta(days=8)
    booked = session.execute(
        select(Shift.id, Shift.client_id, Shift.caregiver_id, Shift.start_at, Shift.end_at).where(
            Shift.caregiver_id.in_(ids),
            Shift.status != "cancelled",
            Shift.start_at < hi,
            Shift.end_at > lo,
        )
    ).all()
    by_cg: dict[int, list[AssignedShift]] = {i: [] for i in ids}
    for sid, client_id, cg_id, start, end in booked:
        assert cg_id is not None
        by_cg[cg_id].append(AssignedShift(sid, client_id, start, end))

    past = session.execute(
        select(Shift.caregiver_id, Shift.client_id).where(
            Shift.caregiver_id.in_(ids), Shift.status != "cancelled", Shift.end_at <= now
        )
    ).all()
    visits: dict[int, Counter[int]] = {i: Counter() for i in ids}
    for cg_id, client_id in past:
        assert cg_id is not None
        visits[cg_id][client_id] += 1

    # Callouts the caregiver took back ("I can make it after all") do not count.
    tz_name = session.scalar(select(Agency.timezone).where(Agency.id == agency_id))
    tz = ZoneInfo(tz_name or "UTC")
    called = session.execute(
        select(Callout.original_caregiver_id, Shift.start_at)
        .join(Shift, Callout.shift_id == Shift.id)
        .where(
            Callout.original_caregiver_id.in_(ids),
            Shift.start_at < hi,
            Shift.end_at > lo,
            or_(Callout.resolved_by.is_(None), Callout.resolved_by != "original"),
        )
    ).all()
    out_days: dict[int, set[date]] = {i: set() for i in ids}
    for cg_id, start in called:
        assert cg_id is not None
        out_days[cg_id].add(start.astimezone(tz).date())

    return [
        caregiver_profile(c, by_cg[c.id], dict(visits[c.id]), frozenset(out_days[c.id]))
        for c in caregivers
    ]

"""Hard constraints. Each returns None if the caregiver passes, or a ConstraintFailure.

These are the rules a scheduler would get fired for breaking. They are enforced here, in code,
and never delegated to the LLM. Every check runs (no short-circuit) so the stored record shows
all the reasons a caregiver was excluded.
"""

from collections.abc import Callable
from zoneinfo import ZoneInfo

from .timeutil import last_local_day, local_segments, overlap_hours, weeks_touched
from .types import AgencyPolicy, CaregiverProfile, ConstraintFailure, ShiftRequest

Check = Callable[[CaregiverProfile, ShiftRequest, AgencyPolicy], ConstraintFailure | None]


def not_original_caregiver(
    cg: CaregiverProfile, shift: ShiftRequest, policy: AgencyPolicy
) -> ConstraintFailure | None:
    if shift.original_caregiver_id == cg.id:
        return ConstraintFailure("original_caregiver", "This caregiver called out of the shift")
    return None


def has_required_skills(
    cg: CaregiverProfile, shift: ShiftRequest, policy: AgencyPolicy
) -> ConstraintFailure | None:
    missing = sorted(shift.required_skills - cg.skills)
    if missing:
        return ConstraintFailure("missing_skills", "Missing: " + ", ".join(missing))
    return None


def not_on_do_not_send(
    cg: CaregiverProfile, shift: ShiftRequest, policy: AgencyPolicy
) -> ConstraintFailure | None:
    if cg.id in shift.client.do_not_send_ids:
        return ConstraintFailure("do_not_send", "On the client's do-not-send list")
    return None


def matches_gender_preference(
    cg: CaregiverProfile, shift: ShiftRequest, policy: AgencyPolicy
) -> ConstraintFailure | None:
    wanted = shift.client.gender_preference
    if wanted and cg.gender != wanted:
        return ConstraintFailure("gender", f"Client requires a {wanted} caregiver")
    return None


def speaks_required_language(
    cg: CaregiverProfile, shift: ShiftRequest, policy: AgencyPolicy
) -> ConstraintFailure | None:
    lang = shift.client.language_required
    if lang and lang not in cg.languages:
        return ConstraintFailure("language", f"Client requires {lang}")
    return None


def pet_allergy_ok(
    cg: CaregiverProfile, shift: ShiftRequest, policy: AgencyPolicy
) -> ConstraintFailure | None:
    if shift.client.has_pets and cg.pet_allergy:
        return ConstraintFailure("pet_allergy", "Client has pets and caregiver is allergic")
    return None


def credentials_valid(
    cg: CaregiverProfile, shift: ShiftRequest, policy: AgencyPolicy
) -> ConstraintFailure | None:
    # A credential expiring on date D is valid through the end of D (local time).
    # It must cover the whole shift, so compare against the shift's last local day.
    last_day = last_local_day(shift.end, ZoneInfo(policy.timezone))
    expired = []
    if cg.cpr_expires < last_day:
        expired.append(f"CPR expires {cg.cpr_expires.isoformat()}")
    if cg.tb_expires < last_day:
        expired.append(f"TB test expires {cg.tb_expires.isoformat()}")
    if expired:
        return ConstraintFailure("credentials", "; ".join(expired))
    return None


def available_for_window(
    cg: CaregiverProfile, shift: ShiftRequest, policy: AgencyPolicy
) -> ConstraintFailure | None:
    tz = ZoneInfo(policy.timezone)
    for day, start_min, end_min in local_segments(shift.start, shift.end, tz):
        windows = cg.availability.get(day.weekday(), ())
        if not any(w_start <= start_min and end_min <= w_end for w_start, w_end in windows):
            return ConstraintFailure(
                "availability",
                f"Not available {day.strftime('%a')} {_hhmm(start_min)}-{_hhmm(end_min)}",
            )
    return None


def no_overlapping_shift(
    cg: CaregiverProfile, shift: ShiftRequest, policy: AgencyPolicy
) -> ConstraintFailure | None:
    for other in cg.assigned_shifts:
        if other.shift_id == shift.shift_id:
            continue
        if other.start < shift.end and shift.start < other.end:
            return ConstraintFailure("overlap", f"Already booked on shift {other.shift_id}")
    return None


def within_weekly_hours(
    cg: CaregiverProfile, shift: ShiftRequest, policy: AgencyPolicy
) -> ConstraintFailure | None:
    if policy.allow_overtime:
        return None
    tz = ZoneInfo(policy.timezone)
    # A shift crossing Sunday midnight counts toward two weeks; check each week separately.
    for week_start, week_end in weeks_touched(shift.start, shift.end, tz):
        existing = sum(
            overlap_hours(s.start, s.end, week_start, week_end)
            for s in cg.assigned_shifts
            if s.shift_id != shift.shift_id
        )
        added = overlap_hours(shift.start, shift.end, week_start, week_end)
        if existing + added > policy.max_weekly_hours + 1e-9:
            return ConstraintFailure(
                "overtime",
                f"Would work {existing + added:.1f}h in week of "
                f"{week_start.astimezone(tz).date().isoformat()} "
                f"(limit {policy.max_weekly_hours:g}h)",
            )
    return None


def not_called_out_same_day(
    cg: CaregiverProfile, shift: ShiftRequest, policy: AgencyPolicy
) -> ConstraintFailure | None:
    """Someone who called out (often sick) should not be offered other work that day."""
    tz = ZoneInfo(policy.timezone)
    days = {shift.start.astimezone(tz).date(), last_local_day(shift.end, tz)}
    hit = sorted(days & cg.called_out_days)
    if hit:
        return ConstraintFailure("called_out_today", f"Called out of a shift on {hit[0]}")
    return None


ALL_CHECKS: tuple[Check, ...] = (
    not_original_caregiver,
    not_called_out_same_day,
    has_required_skills,
    not_on_do_not_send,
    matches_gender_preference,
    speaks_required_language,
    pet_allergy_ok,
    credentials_valid,
    available_for_window,
    no_overlapping_shift,
    within_weekly_hours,
)


def check_all(
    cg: CaregiverProfile, shift: ShiftRequest, policy: AgencyPolicy
) -> tuple[ConstraintFailure, ...]:
    failures = (check(cg, shift, policy) for check in ALL_CHECKS)
    return tuple(f for f in failures if f is not None)


def _hhmm(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"

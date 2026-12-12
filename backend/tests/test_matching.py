from dataclasses import replace
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pytest

from shiftcover.matching import (
    AgencyPolicy,
    AssignedShift,
    CaregiverProfile,
    ClientProfile,
    ShiftRequest,
    check_all,
    rank_candidates,
)
from shiftcover.matching.timeutil import hours_between, local_segments

CHI = ZoneInfo("America/Chicago")
POLICY = AgencyPolicy(timezone="America/Chicago")
ALL_DAY = {d: [(0, 1440)] for d in range(7)}


def local(y, m, d, hh, mm=0) -> datetime:
    """Chicago wall time -> aware UTC datetime."""
    return datetime(y, m, d, hh, mm, tzinfo=CHI).astimezone(UTC)


def cg(**kw) -> CaregiverProfile:
    base = dict(
        id=1,
        name="Test Caregiver",
        gender="female",
        languages=frozenset({"en"}),
        skills=frozenset({"transfers", "cooking", "dementia", "hoyer_lift"}),
        home_lat=41.90,
        home_lon=-87.65,
        availability=ALL_DAY,
        cpr_expires=date(2030, 1, 1),
        tb_expires=date(2030, 1, 1),
        pet_allergy=False,
        acceptance_rate=0.8,
        hire_date=date(2020, 1, 1),
    )
    base.update(kw)
    return CaregiverProfile(**base)


CLIENT = ClientProfile(id=100, lat=41.91, lon=-87.66)


def shift(start, end, **kw) -> ShiftRequest:
    base = dict(shift_id=500, client=CLIENT, start=start, end=end, required_skills=frozenset())
    base.update(kw)
    return ShiftRequest(**base)


def codes(caregiver, s, policy=POLICY) -> set[str]:
    return {f.code for f in check_all(caregiver, s, policy)}


# Tuesday 2026-03-03, 08:00-12:00 Chicago
TUE_MORNING = shift(local(2026, 3, 3, 8), local(2026, 3, 3, 12))


def test_baseline_caregiver_passes():
    assert codes(cg(), TUE_MORNING) == set()


# --- skills ---------------------------------------------------------------


def test_missing_skill_fails():
    s = replace(TUE_MORNING, required_skills=frozenset({"hoyer_lift", "dementia"}))
    failures = check_all(cg(skills=frozenset({"dementia"})), s, POLICY)
    assert [f.code for f in failures] == ["missing_skills"]
    assert "hoyer_lift" in failures[0].detail


def test_all_required_skills_present_passes():
    s = replace(TUE_MORNING, required_skills=frozenset({"hoyer_lift", "dementia"}))
    assert codes(cg(), s) == set()


# --- availability ---------------------------------------------------------


def test_available_inside_window():
    avail = {1: [(7 * 60, 13 * 60)]}  # Tuesday 07:00-13:00
    assert codes(cg(availability=avail), TUE_MORNING) == set()


def test_shift_extends_past_window_fails():
    avail = {1: [(7 * 60, 11 * 60)]}
    assert codes(cg(availability=avail), TUE_MORNING) == {"availability"}


def test_wrong_day_fails():
    avail = {0: [(0, 1440)]}  # Monday only
    assert codes(cg(availability=avail), TUE_MORNING) == {"availability"}


def test_shift_crossing_midnight_needs_both_days():
    overnight = shift(local(2026, 3, 3, 22), local(2026, 3, 4, 6))  # Tue 22:00 -> Wed 06:00
    both = {1: [(20 * 60, 1440)], 2: [(0, 8 * 60)]}
    tue_only = {1: [(20 * 60, 1440)]}
    assert codes(cg(availability=both), overnight) == set()
    assert codes(cg(availability=tue_only), overnight) == {"availability"}


def test_shift_ending_exactly_at_midnight_needs_only_first_day():
    evening = shift(local(2026, 3, 3, 18), local(2026, 3, 4, 0))
    assert codes(cg(availability={1: [(18 * 60, 1440)]}), evening) == set()


def test_availability_uses_local_time_after_spring_forward():
    # Sunday 2026-03-08 is the US spring-forward day. 08:00-12:00 CDT is 13:00-17:00 UTC.
    s = shift(local(2026, 3, 8, 8), local(2026, 3, 8, 12))
    assert s.start.hour == 13
    assert codes(cg(availability={6: [(8 * 60, 12 * 60)]}), s) == set()


def test_local_segments_split_overnight():
    pieces = local_segments(local(2026, 3, 3, 22), local(2026, 3, 4, 6), CHI)
    assert pieces == [(date(2026, 3, 3), 1320, 1440), (date(2026, 3, 4), 0, 360)]


# --- overlap --------------------------------------------------------------


def booked(shift_id, start, end, client_id=101):
    return AssignedShift(shift_id=shift_id, client_id=client_id, start=start, end=end)


def test_overlapping_shift_fails():
    other = booked(1, local(2026, 3, 3, 11), local(2026, 3, 3, 15))
    assert codes(cg(assigned_shifts=[other]), TUE_MORNING) == {"overlap"}


def test_back_to_back_shift_is_not_overlap():
    other = booked(1, local(2026, 3, 3, 12), local(2026, 3, 3, 16))
    assert codes(cg(assigned_shifts=[other]), TUE_MORNING) == set()


def test_overnight_shift_overlaps_next_morning():
    overnight = booked(1, local(2026, 3, 2, 22), local(2026, 3, 3, 9))
    assert codes(cg(assigned_shifts=[overnight]), TUE_MORNING) == {"overlap"}


def test_same_shift_id_is_ignored():
    same = booked(500, TUE_MORNING.start, TUE_MORNING.end)
    assert "overlap" not in codes(cg(assigned_shifts=[same]), TUE_MORNING)


# --- do-not-send, gender, language, pets ----------------------------------


def test_do_not_send_list():
    s = replace(TUE_MORNING, client=replace(CLIENT, do_not_send_ids=frozenset({1})))
    assert codes(cg(id=1), s) == {"do_not_send"}
    assert codes(cg(id=2), s) == set()


def test_gender_preference():
    s = replace(TUE_MORNING, client=replace(CLIENT, gender_preference="female"))
    assert codes(cg(gender="male"), s) == {"gender"}
    assert codes(cg(gender="female"), s) == set()


def test_language_requirement():
    s = replace(TUE_MORNING, client=replace(CLIENT, language_required="es"))
    assert codes(cg(languages=frozenset({"en"})), s) == {"language"}
    assert codes(cg(languages=frozenset({"en", "es"})), s) == set()


def test_pet_allergy_only_matters_when_client_has_pets():
    with_pets = replace(TUE_MORNING, client=replace(CLIENT, has_pets=True))
    assert codes(cg(pet_allergy=True), with_pets) == {"pet_allergy"}
    assert codes(cg(pet_allergy=True), TUE_MORNING) == set()
    assert codes(cg(pet_allergy=False), with_pets) == set()


def test_original_caregiver_excluded():
    s = replace(TUE_MORNING, original_caregiver_id=1)
    assert codes(cg(id=1), s) == {"original_caregiver"}


def test_called_out_same_day_excluded():
    # Shift is Tue 2026-03-03; a callout that day blocks it, one on Monday does not.
    assert codes(cg(called_out_days=frozenset({date(2026, 3, 3)})), TUE_MORNING) == {
        "called_out_today"
    }
    assert codes(cg(called_out_days=frozenset({date(2026, 3, 2)})), TUE_MORNING) == set()


def test_called_out_day_uses_local_date_for_overnight_shift():
    # Mon 22:00 to Tue 06:00 local touches both days.
    overnight = shift(local(2026, 3, 2, 22), local(2026, 3, 3, 6))
    assert "called_out_today" in codes(cg(called_out_days=frozenset({date(2026, 3, 3)})), overnight)


# --- credentials ----------------------------------------------------------


def test_credential_valid_through_expiry_day():
    assert codes(cg(cpr_expires=date(2026, 3, 3)), TUE_MORNING) == set()


def test_credential_expired_day_before():
    failures = check_all(cg(tb_expires=date(2026, 3, 2)), TUE_MORNING, POLICY)
    assert [f.code for f in failures] == ["credentials"]
    assert "TB" in failures[0].detail


def test_credential_expiring_mid_week():
    # CPR expires Tuesday. Monday and Tuesday shifts are fine, Wednesday is not.
    c = cg(cpr_expires=date(2026, 3, 3))
    monday = shift(local(2026, 3, 2, 8), local(2026, 3, 2, 12))
    wednesday = shift(local(2026, 3, 4, 8), local(2026, 3, 4, 12))
    assert codes(c, monday) == set()
    assert codes(c, TUE_MORNING) == set()
    assert codes(c, wednesday) == {"credentials"}


def test_credential_expiring_during_overnight_shift():
    c = cg(cpr_expires=date(2026, 3, 3))
    overnight = shift(local(2026, 3, 3, 22), local(2026, 3, 4, 6))
    to_midnight = shift(local(2026, 3, 3, 18), local(2026, 3, 4, 0))
    assert codes(c, overnight) == {"credentials"}
    assert codes(c, to_midnight) == set()


def test_both_credentials_reported():
    failures = check_all(
        cg(cpr_expires=date(2025, 1, 1), tb_expires=date(2025, 1, 1)), TUE_MORNING, POLICY
    )
    assert "CPR" in failures[0].detail and "TB" in failures[0].detail


# --- overtime -------------------------------------------------------------


def hours_block(first_id, hours, day=2):
    """Book `hours` hours in 8h daytime blocks starting on 2026-03-`day`.

    Blocks start at 08:00 so a block on Sunday 2026-03-08 is not shortened by the 02:00
    spring-forward jump.
    """
    blocks, remaining, d = [], hours, day
    while remaining > 0:
        h = min(8, remaining)
        blocks.append(
            booked(first_id + len(blocks), local(2026, 3, d, 8), local(2026, 3, d, 8 + h))
        )
        remaining -= h
        d += 1
    return blocks


def test_under_forty_hours_ok():
    c = cg(assigned_shifts=hours_block(1, 36, day=4))  # Wed-Sat, does not overlap Tue
    assert codes(c, TUE_MORNING) == set()  # 36 + 4 = 40


def test_over_forty_hours_fails():
    c = cg(assigned_shifts=hours_block(1, 37, day=4))
    failures = check_all(c, TUE_MORNING, POLICY)
    assert [f.code for f in failures] == ["overtime"]
    assert "41.0h" in failures[0].detail


def test_overtime_allowed_by_agency():
    c = cg(assigned_shifts=hours_block(1, 37, day=4))
    assert codes(c, TUE_MORNING, replace(POLICY, allow_overtime=True)) == set()


def test_previous_week_hours_do_not_count():
    last_week = [booked(1, local(2026, 2, 23, 0), local(2026, 2, 24, 16))]  # 40h last week
    assert codes(cg(assigned_shifts=last_week), TUE_MORNING) == set()


def test_shift_crossing_week_boundary_split_between_weeks():
    # Sunday 2026-03-01 20:00 -> Monday 2026-03-02 04:00: 4h in each week.
    sun_night = shift(local(2026, 3, 1, 20), local(2026, 3, 2, 4))
    week1_full = [
        booked(10 + i, local(2026, 2, 23 + i, 8), local(2026, 2, 23 + i, 16)) for i in range(4)
    ] + [booked(20, local(2026, 2, 27, 8), local(2026, 2, 27, 14))]
    # 38h in week 1 + 4h = 42h -> fail
    assert codes(cg(assigned_shifts=week1_full), sun_night) == {"overtime"}
    # 36h in week 2 (Tue-Sat) + 4h = 40h -> fine
    week2 = hours_block(30, 36, day=3)
    assert codes(cg(assigned_shifts=week2), sun_night) == set()


def test_fall_back_overnight_counts_real_hours():
    # 2026-11-01 is the US fall-back day. Sat 22:00 -> Sun 06:00 is 9 real hours, not 8.
    s = shift(local(2026, 10, 31, 22), local(2026, 11, 1, 6))
    assert hours_between(s.start, s.end) == 9
    week = [
        booked(1 + i, local(2026, 10, 26 + i, 8), local(2026, 10, 26 + i, 16)) for i in range(4)
    ]  # 32h Mon-Thu
    # 32 + 9 = 41 -> overtime. Wall-clock math would say 40 and wrongly allow it.
    assert codes(cg(assigned_shifts=week), s) == {"overtime"}


def test_spring_forward_overnight_counts_real_hours():
    # Sat 2026-03-07 22:00 -> Sun 06:00 is 7 real hours.
    s = shift(local(2026, 3, 7, 22), local(2026, 3, 8, 6))
    assert hours_between(s.start, s.end) == 7
    week = [
        booked(1 + i, local(2026, 3, 2 + i, 8), local(2026, 3, 2 + i, 16)) for i in range(4)
    ] + [booked(9, local(2026, 3, 6, 8), local(2026, 3, 6, 9))]
    # 33 + 7 = 40 -> allowed. Wall-clock math would say 41.
    assert codes(cg(assigned_shifts=week), s) == set()


# --- multiple failures and ranking ---------------------------------------


def test_every_failure_is_recorded():
    s = replace(
        TUE_MORNING,
        required_skills=frozenset({"hoyer_lift"}),
        client=replace(CLIENT, has_pets=True, gender_preference="male"),
    )
    c = cg(skills=frozenset(), pet_allergy=True, gender="female", tb_expires=date(2020, 1, 1))
    assert codes(c, s) == {"missing_skills", "pet_allergy", "gender", "credentials"}


def test_ranking_puts_eligible_first_and_orders_by_score():
    near = cg(id=1, home_lat=41.91, home_lon=-87.66)
    far = cg(id=2, home_lat=42.05, home_lon=-87.90)
    blocked = cg(id=3, pet_allergy=True)
    s = replace(TUE_MORNING, client=replace(CLIENT, has_pets=True))
    ranked = rank_candidates([far, blocked, near], s, POLICY)
    assert [(r.caregiver_id, r.rank) for r in ranked] == [(1, 1), (2, 2), (3, None)]
    assert ranked[0].score > ranked[1].score
    assert ranked[2].score == 0.0 and not ranked[2].eligible


def test_preferred_and_continuity_raise_score():
    plain = cg(id=1)
    favored = cg(id=2, past_visits_by_client={100: 5})
    s = replace(TUE_MORNING, client=replace(CLIENT, preferred_caregiver_ids=frozenset({2})))
    ranked = rank_candidates([plain, favored], s, POLICY)
    assert ranked[0].caregiver_id == 2
    comps = ranked[0].breakdown["components"]
    assert comps["preferred"]["points"] == pytest.approx(0.20)
    assert comps["continuity"]["points"] == pytest.approx(0.20)


def test_breakdown_total_matches_components():
    ranked = rank_candidates([cg()], TUE_MORNING, POLICY)
    b = ranked[0].breakdown
    assert b["total"] == pytest.approx(sum(c["points"] for c in b["components"].values()), abs=1e-3)


def test_seniority_order_for_baseline():
    senior = cg(id=5, hire_date=date(2015, 1, 1), home_lat=42.05)
    junior = cg(id=6, hire_date=date(2024, 1, 1))
    ranked = rank_candidates([junior, senior], TUE_MORNING, POLICY, order="seniority")
    assert [r.caregiver_id for r in ranked] == [5, 6]

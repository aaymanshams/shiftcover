import re
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from shiftcover.matching import check_all
from shiftcover.models import Agency, Caregiver, Client, Shift
from shiftcover.profiles import caregiver_profiles, policy_for, shift_request
from shiftcover.seed import seed, wipe

from .conftest import BASE_DATE

pytestmark = pytest.mark.db


def test_counts_and_fictional_phones(session):
    assert session.scalar(select(func.count(Caregiver.id))) == 40
    assert session.scalar(select(func.count(Client.id))) == 25
    assert session.scalar(select(func.count(Client.id)).where(Client.is_vip)) == 3
    phones = list(session.scalars(select(Caregiver.phone))) + list(
        session.scalars(select(Client.family_phone))
    )
    assert all(re.fullmatch(r"\+13125550\d\d\d", p) and 100 <= int(p[-4:]) <= 199 for p in phones)


def test_every_seeded_assignment_satisfies_hard_constraints(session):
    agency = session.scalar(select(Agency))
    policy = policy_for(agency)
    shifts = list(session.scalars(select(Shift).where(Shift.caregiver_id.is_not(None))))
    lo = min(s.start_at for s in shifts)
    hi = max(s.end_at for s in shifts)
    profiles = {p.id: p for p in caregiver_profiles(session, agency.id, lo, hi, now=lo)}
    for s in shifts:
        failures = check_all(profiles[s.caregiver_id], shift_request(s), policy)
        assert failures == (), (s.id, failures)


def test_seed_is_deterministic(make_session):
    def snapshot():
        with make_session() as s:
            wipe(s)
            seed(s, BASE_DATE)
            s.commit()
            return [
                (x.id, x.client_id, x.caregiver_id, x.start_at)
                for x in s.scalars(select(Shift).order_by(Shift.id))
            ]

    assert snapshot() == snapshot()


def test_shifts_cover_three_weeks(session):
    first = session.scalar(select(func.min(Shift.start_at)))
    last = session.scalar(select(func.max(Shift.start_at)))
    assert last - first >= timedelta(days=19)

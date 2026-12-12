"""Build evals/data/matching_scenarios.json from the seeded agency. Run once; the output is
committed so the eval does not depend on the seed staying the same.

    python -m evals.build_matching

Each scenario is a real shift from the two seeded weeks, treated as if its caregiver called out
six hours before it starts. The "scheduler pick" is NOT real scheduler data: there is none for a
fictional agency. It is the choice a written rule of thumb makes (see `scheduler_pick`), which is
how schedulers at small agencies tend to describe their decision. It was written before the
engine's scoring weights were looked at, and it uses the oracle's eligibility, not the engine's.
"""

import json
import math
import random
from dataclasses import asdict
from datetime import date, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from shiftcover.models import Agency, Base, Client, Shift
from shiftcover.profiles import caregiver_profiles, policy_for, shift_request
from shiftcover.seed import seed, wipe

from .common import DATA
from .oracle import violations

BASE = date(2026, 3, 2)
N = 50


def _jsonable(obj):
    if isinstance(obj, dict):
        return {str(k): _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, list | tuple | set | frozenset):
        items = [_jsonable(v) for v in obj]
        return sorted(items) if isinstance(obj, set | frozenset) else items
    if hasattr(obj, "isoformat"):
        return obj.isoformat()
    return obj


def _km(a_lat, a_lon, b_lat, b_lon) -> float:
    # equirectangular is fine at city scale, and deliberately not the engine's haversine
    x = math.radians(b_lon - a_lon) * math.cos(math.radians((a_lat + b_lat) / 2))
    y = math.radians(b_lat - a_lat)
    return 6371 * math.hypot(x, y)


def scheduler_pick(scn: dict) -> int | None:
    """Rule of thumb: someone the client asked for; else someone who knows the client; else
    the closest person who has not already worked a lot this week."""
    client = scn["shift"]["client"]
    eligible = [c for c in scn["caregivers"] if not violations(c, scn["shift"], scn["policy"])]
    if not eligible:
        return None
    preferred = [c for c in eligible if c["id"] in client["preferred_caregiver_ids"]]
    if preferred:
        return preferred[0]["id"]
    visits = {c["id"]: c["past_visits_by_client"].get(str(client["id"]), 0) for c in eligible}
    known = [c for c in eligible if visits[c["id"]] >= 2]
    if known:
        return max(known, key=lambda c: visits[c["id"]])["id"]

    def hours_this_week(c):
        return sum(
            (_parse(s["end"]) - _parse(s["start"])).total_seconds() / 3600
            for s in c["assigned_shifts"]
            if abs((_parse(s["start"]) - _parse(scn["shift"]["start"])).days) < 4
        )

    rested = [c for c in eligible if hours_this_week(c) < 30] or eligible
    return min(
        rested, key=lambda c: _km(c["home_lat"], c["home_lon"], client["lat"], client["lon"])
    )["id"]


def _parse(s: str):
    from datetime import datetime

    return datetime.fromisoformat(s)


def build(database_url: str) -> list[dict]:
    engine = create_engine(database_url)
    Base.metadata.create_all(engine)
    make = sessionmaker(engine)
    with make() as s:
        wipe(s)
        seed(s, BASE)
        s.commit()
        agency = s.scalar(select(Agency))
        assert agency is not None
        tz = ZoneInfo(agency.timezone)
        shifts = s.scalars(
            select(Shift)
            .join(Client)
            .where(Shift.caregiver_id.is_not(None))
            .order_by(Shift.start_at, Shift.id)
        ).all()
        shifts = [
            x for x in shifts if BASE <= x.start_at.astimezone(tz).date() < BASE + timedelta(14)
        ]
        rng = random.Random(11)
        overnight = [x for x in shifts if x.start_at.astimezone(tz).hour >= 20]
        dst = [
            x
            for x in shifts
            if date(2026, 3, 7) <= x.start_at.astimezone(tz).date() <= date(2026, 3, 9)
        ]
        late = [x for x in shifts if x.start_at.astimezone(tz).date() >= date(2026, 3, 11)]
        picked: dict[int, Shift] = {}
        for pool, k in ((overnight, 6), (dst, 8), (late, 8)):
            for x in rng.sample(pool, min(k, len(pool))):
                picked[x.id] = x
        rest = [x for x in shifts if x.id not in picked]
        for x in rng.sample(rest, N - len(picked)):
            picked[x.id] = x

        scenarios = []
        policy = policy_for(agency)
        for i, sh in enumerate(sorted(picked.values(), key=lambda x: x.start_at), 1):
            now = sh.start_at - timedelta(hours=6)
            req = shift_request(sh, sh.caregiver_id)
            profiles = caregiver_profiles(s, agency.id, sh.start_at, sh.end_at, now)
            scn = {
                "id": i,
                "shift_id": sh.id,
                "now": now.isoformat(),
                "policy": _jsonable(asdict(policy)),
                "shift": _jsonable(asdict(req)),
                "caregivers": [_jsonable(asdict(p)) for p in profiles],
            }
            scn["scheduler_pick"] = scheduler_pick(scn)
            scenarios.append(scn)
    return scenarios


if __name__ == "__main__":
    import os

    url = os.environ.get(
        "EVAL_DATABASE_URL",
        "postgresql+psycopg://shiftcover:shiftcover@localhost:5433/shiftcover_test",
    )
    data = build(url)
    (DATA / "matching_scenarios.json").write_text(json.dumps(data, separators=(",", ":")) + "\n")
    print(f"wrote {len(data)} scenarios")

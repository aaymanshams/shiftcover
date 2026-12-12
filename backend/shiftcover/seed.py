"""Deterministic fictional data for one agency in Chicago.

Everything here is made up: names, addresses (fictional street names), phone numbers (the
555-01xx range is reserved for fiction), care notes. Neighborhood coordinates are approximate
public map points so travel distances are realistic.

Usage:
    python -m shiftcover.seed               # wipe and reseed with today's date as the base
    python -m shiftcover.seed --if-empty    # only seed an empty database
    python -m shiftcover.seed --base-date 2026-03-02
"""

import argparse
import random
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from .matching import AssignedShift, ShiftRequest, rank_candidates
from .models import Agency, Caregiver, Client, Shift, SimClock
from .profiles import caregiver_profile, client_profile, policy_for

TZ_NAME = "America/Chicago"
TZ = ZoneInfo(TZ_NAME)

SKILLS = ["dementia_care", "hoyer_lift", "transfers", "cooking"]

NEIGHBORHOODS = [
    ("Lincoln Park", 41.9214, -87.6513),
    ("Logan Square", 41.9231, -87.7093),
    ("Pilsen", 41.8565, -87.6562),
    ("Hyde Park", 41.7943, -87.5907),
    ("Rogers Park", 42.0106, -87.6696),
    ("Albany Park", 41.9683, -87.7280),
    ("Bridgeport", 41.8381, -87.6511),
    ("Uptown", 41.9665, -87.6533),
    ("Little Village", 41.8445, -87.7134),
    ("Edgewater", 41.9837, -87.6602),
    ("Bronzeville", 41.8169, -87.6176),
    ("Portage Park", 41.9581, -87.7650),
    ("Humboldt Park", 41.9024, -87.7220),
    ("Beverly", 41.7181, -87.6715),
]

STREETS = [
    "Larkspur Ln",
    "Cinderwood Ave",
    "Marrowfield St",
    "Quillfeather Rd",
    "Bramblecourt Dr",
    "Tansy Row",
    "Hollowmere Ave",
    "Wickford Pl",
    "Ambergate St",
    "Fernhollow Ct",
]

FIRST_F = [
    "Maria",
    "Ashley",
    "Keisha",
    "Linh",
    "Rosa",
    "Tamika",
    "Grace",
    "Elena",
    "Shanice",
    "Priya",
    "Joy",
    "Carmen",
    "Nadia",
    "Bethany",
    "Lucia",
    "Monique",
    "Ana",
    "Ruth",
    "Destiny",
    "Yesenia",
    "Hannah",
    "Imani",
    "Teresa",
    "Olga",
    "Brianna",
    "Fatima",
    "Kelly",
    "Gloria",
    "Mei",
    "Patrice",
    "Diana",
    "Sofia",
]
FIRST_M = ["Marcus", "Luis", "Daniel", "Andre", "Javier", "Samuel", "Kevin", "Ernesto"]
LAST = [
    "Alvarez",
    "Brooks",
    "Castillo",
    "Dawson",
    "Ellison",
    "Flores",
    "Gaines",
    "Herrera",
    "Ibarra",
    "Jennings",
    "Kowalski",
    "Lambert",
    "Mendoza",
    "Nguyen",
    "Okafor",
    "Pruitt",
    "Quintero",
    "Ramsey",
    "Salgado",
    "Tran",
    "Underwood",
    "Vasquez",
    "Whitlock",
    "Yates",
    "Zamora",
    "Baptiste",
    "Coleman",
    "Delgado",
    "Esposito",
    "Fairbanks",
]
CLIENT_FIRST = [
    "Harold",
    "Dorothy",
    "Eugene",
    "Margaret",
    "Walter",
    "Evelyn",
    "Frank",
    "Ruth",
    "Albert",
    "Mildred",
    "Stanley",
    "Gloria",
    "Leonard",
    "Irene",
    "Ernest",
    "Beatrice",
    "Raymond",
    "Lucille",
    "Clarence",
    "Juanita",
    "Howard",
    "Esperanza",
    "Bernard",
    "Ofelia",
    "Vernon",
]

# Weekly availability templates: weekday -> minute windows (local time).
WEEKDAYS = range(5)
ALL_DAYS = range(7)
AVAILABILITY_TEMPLATES = {
    "weekday_days": {d: [(7 * 60, 19 * 60)] for d in WEEKDAYS},
    "mornings": {d: [(6 * 60, 14 * 60)] for d in ALL_DAYS},
    "evenings": {d: [(14 * 60, 24 * 60)] for d in ALL_DAYS},
    "overnight": {d: [(0, 8 * 60), (20 * 60, 24 * 60)] for d in ALL_DAYS},
    "flex": {d: [(6 * 60, 22 * 60)] for d in ALL_DAYS},
    "weekends_plus": {
        **{d: [(6 * 60, 22 * 60)] for d in (5, 6)},
        **{d: [(8 * 60, 16 * 60)] for d in (0, 2, 4)},
    },
}
AVAILABILITY_MIX = (
    ["weekday_days"] * 10
    + ["mornings"] * 7
    + ["evenings"] * 6
    + ["overnight"] * 5
    + ["flex"] * 8
    + ["weekends_plus"] * 4
)

# Weekly visit patterns: (weekdays, start "HH:MM", duration hours)
PATTERNS = {
    "weekday_mornings": (list(WEEKDAYS), "08:00", 4),
    "mwf_late_morning": ([0, 2, 4], "09:00", 4),
    "daily_days": (list(ALL_DAYS), "08:00", 6),
    "weekday_evenings": (list(WEEKDAYS), "16:00", 4),
    "overnight": (list(ALL_DAYS), "22:00", 8),
    "weekend_days": ([5, 6], "10:00", 6),
    "tue_thu_afternoon": ([1, 3], "13:00", 4),
}

CARE_NOTES = [
    "Moderate dementia, sundowning after 4 PM. Diabetic diet.",
    "Parkinson's; high fall risk. Uses walker.",
    "Post-stroke, left side weakness. Needs two-person transfer support.",
    "CHF, low-sodium meals, daily weight check.",
    "Early-stage Alzheimer's. Medication reminders at 9 AM.",
    "COPD, on home oxygen. No smoking anywhere near the home.",
    "Hip replacement recovery. Hoyer lift for bed to chair.",
    "Mild cognitive impairment. Lives alone, likes to cook together.",
]

PERSONAS = ["fast_responder", "typical", "never_replies", "counter_offer", "slow_decliner"]
PERSONA_WEIGHTS = [8, 17, 5, 3, 3]


def _phone(n: int) -> str:
    return f"+1312555{n:04d}"


def _jitter(rng: random.Random, lat: float, lon: float) -> tuple[float, float]:
    return round(lat + rng.uniform(-0.012, 0.012), 5), round(lon + rng.uniform(-0.012, 0.012), 5)


def _to_json_availability(avail: dict[int, list[tuple[int, int]]]) -> dict:
    return {str(d): [list(w) for w in ws] for d, ws in avail.items()}


def wipe(session: Session) -> None:
    session.execute(
        text(
            "TRUNCATE llm_usage, jobs, audit_events, messages, offers, candidates, callouts, "
            "shifts, clients, caregivers, agencies, sim_clock RESTART IDENTITY CASCADE"
        )
    )


def seed(session: Session, base_date: date, rng_seed: int = 7) -> Agency:
    """Create the agency. `base_date` is "today": one week of past shifts, two weeks ahead."""
    rng = random.Random(rng_seed)

    agency = Agency(
        name="Prairie Hearth Home Care (fictional)",
        city="Chicago, IL",
        timezone=TZ_NAME,
        auto_assign=True,
        allow_overtime=False,
        max_weekly_hours=40.0,
        wave_size=3,
        wave_interval_minutes=15,
        escalation_lead_minutes=60,
        oncall_name="Dana Whitfield",
        oncall_phone=_phone(199),
    )
    session.add(agency)
    session.flush()

    caregivers = _make_caregivers(rng, agency.id, base_date)
    session.add_all(caregivers)
    session.flush()

    clients = _make_clients(rng, agency.id, caregivers)
    session.add_all([c for c, _ in clients])
    session.flush()

    _make_shifts(rng, session, agency, caregivers, clients, base_date)

    start_sim = datetime.combine(base_date, time(5, 0), tzinfo=TZ).astimezone(UTC)
    session.add(SimClock(id=1, anchor_real=datetime.now(UTC), anchor_sim=start_sim, speed=1.0))
    session.flush()
    return agency


def _make_caregivers(rng: random.Random, agency_id: int, base_date: date) -> list[Caregiver]:
    out = []
    females, males = list(FIRST_F), list(FIRST_M)
    rng.shuffle(females)
    rng.shuffle(males)
    lasts = list(LAST)
    rng.shuffle(lasts)
    avail_mix = list(AVAILABILITY_MIX)
    rng.shuffle(avail_mix)

    for i in range(40):
        gender = "male" if i % 5 == 4 else "female"
        first = males.pop() if gender == "male" else females.pop()
        last = lasts[i % len(lasts)]
        hood, lat, lon = rng.choice(NEIGHBORHOODS)
        lat, lon = _jitter(rng, lat, lon)

        roll = rng.random()
        if roll < 0.08:
            languages, pref = ["es"], "es"
        elif roll < 0.35:
            languages, pref = ["en", "es"], ("es" if rng.random() < 0.4 else "en")
        else:
            languages, pref = ["en"], "en"

        skills = [s for s, p in zip(SKILLS, [0.4, 0.3, 0.65, 0.7], strict=True) if rng.random() < p]
        if not skills:
            skills = ["cooking"]

        cpr = base_date + timedelta(days=rng.randint(60, 600))
        tb = base_date + timedelta(days=rng.randint(60, 400))
        if i in (6, 17):  # expires mid-week next week
            cpr = base_date + timedelta(days=9)
        if i == 23:  # expires in a few days
            tb = base_date + timedelta(days=3)
        if i == 31:  # already expired; office has not caught it yet
            tb = base_date - timedelta(days=5)

        persona = "spanish_speaker" if pref == "es" else rng.choices(PERSONAS, PERSONA_WEIGHTS)[0]
        acceptance = round(rng.uniform(0.35, 0.95), 2)
        if persona == "never_replies":
            acceptance = round(rng.uniform(0.1, 0.3), 2)

        out.append(
            Caregiver(
                agency_id=agency_id,
                name=f"{first} {last}",
                phone=_phone(100 + i + 1),
                gender=gender,
                languages=languages,
                preferred_language=pref,
                skills=skills,
                neighborhood=hood,
                home_lat=lat,
                home_lon=lon,
                availability=_to_json_availability(AVAILABILITY_TEMPLATES[avail_mix[i]]),
                cpr_expires=cpr,
                tb_expires=tb,
                pet_allergy=rng.random() < 0.15,
                acceptance_rate=acceptance,
                hire_date=date(2014, 1, 1) + timedelta(days=rng.randint(0, 11 * 365)),
                persona=persona,
            )
        )
    # Caregiver 1 is the one the WhatsApp demo routes to: make them a reliable generalist.
    out[0].skills = list(SKILLS)
    out[0].availability = _to_json_availability(AVAILABILITY_TEMPLATES["flex"])
    out[0].persona = "typical"
    return out


def _make_clients(
    rng: random.Random, agency_id: int, caregivers: list[Caregiver]
) -> list[tuple[Client, str]]:
    patterns = (
        ["weekday_mornings"] * 7
        + ["mwf_late_morning"] * 4
        + ["daily_days"] * 2
        + ["weekday_evenings"] * 4
        + ["overnight"] * 2
        + ["weekend_days"] * 3
        + ["tue_thu_afternoon"] * 3
    )
    rng.shuffle(patterns)
    lasts = list(LAST)
    rng.shuffle(lasts)
    out = []
    for i in range(25):
        hood, lat, lon = rng.choice(NEIGHBORHOODS)
        lat, lon = _jitter(rng, lat, lon)
        pattern = patterns[i]
        needs = [s for s, p in zip(SKILLS, [0.25, 0.12, 0.4, 0.5], strict=True) if rng.random() < p]
        if pattern == "overnight" and "dementia_care" not in needs:
            needs.append("dementia_care")
        last = lasts[i]
        family_first = rng.choice(["Karen", "Michael", "Lisa", "David", "Angela", "Robert", "Rosa"])
        dns = rng.sample([c.id for c in caregivers], k=rng.choice([0, 0, 1, 1, 2]))
        client = Client(
            agency_id=agency_id,
            name=f"{CLIENT_FIRST[i]} {last}",
            address=f"{rng.randint(1000, 4999)} {rng.choice(STREETS)} (fictional)",
            neighborhood=hood,
            lat=lat,
            lon=lon,
            needs=needs,
            gender_preference="female" if rng.random() < 0.2 else None,
            language_required="es" if rng.random() < 0.15 else None,
            has_pets=rng.random() < 0.3,
            is_vip=i in (4, 13, 21),
            preferred_caregiver_ids=[],
            do_not_send_ids=dns,
            family_contact_name=f"{family_first} {last}",
            family_phone=_phone(150 + i),
            care_notes=rng.choice(CARE_NOTES),
        )
        out.append((client, pattern))
    return out


def _make_shifts(
    rng: random.Random,
    session: Session,
    agency: Agency,
    caregivers: list[Caregiver],
    clients: list[tuple[Client, str]],
    base_date: date,
) -> None:
    policy = policy_for(agency)
    booked: dict[int, list[AssignedShift]] = {c.id: [] for c in caregivers}
    shift_id = 0
    first_day = base_date - timedelta(days=7)
    days = [first_day + timedelta(days=n) for n in range(21)]

    for client, pattern in clients:
        weekdays, start_hhmm, hours = PATTERNS[pattern]
        hh, mm = (int(x) for x in start_hhmm.split(":"))
        cprof = client_profile(client)
        primary: int | None = None
        backup: int | None = None

        for day in days:
            if day.weekday() not in weekdays:
                continue
            start = datetime.combine(day, time(hh, mm), tzinfo=TZ).astimezone(UTC)
            end_local = datetime.combine(day, time(hh, mm)) + timedelta(hours=hours)
            end = end_local.replace(tzinfo=TZ).astimezone(UTC)
            shift_id += 1
            req = ShiftRequest(
                shift_id=shift_id,
                client=cprof,
                start=start,
                end=end,
                required_skills=frozenset(client.needs),
            )
            profiles = [caregiver_profile(c, booked[c.id], {}) for c in caregivers]
            ranked = [r for r in rank_candidates(profiles, req, policy) if r.eligible]
            chosen = None
            if ranked:
                ids = [r.caregiver_id for r in ranked]
                if primary in ids:
                    chosen = primary
                else:
                    # Some randomness so the same few caregivers do not take every client.
                    chosen = rng.choice(ids[:3])
                    if primary is None:
                        primary = chosen
                        others = [i for i in ids[:4] if i != chosen]
                        backup = others[0] if others else None
            if chosen is not None:
                booked[chosen].append(AssignedShift(shift_id, client.id, start, end))
            session.add(
                Shift(
                    id=shift_id,
                    client_id=client.id,
                    caregiver_id=chosen,
                    start_at=start,
                    end_at=end,
                    required_skills=list(client.needs),
                    status="scheduled" if chosen else "open",
                )
            )
        client.preferred_caregiver_ids = [i for i in (primary, backup) if i is not None]
    session.flush()
    # Shift ids were set explicitly; move the sequence past them.
    session.execute(text("SELECT setval('shifts_id_seq', (SELECT MAX(id) FROM shifts))"))


def main() -> None:
    from .db import session_scope

    parser = argparse.ArgumentParser()
    parser.add_argument("--if-empty", action="store_true")
    parser.add_argument("--base-date", type=date.fromisoformat)
    args = parser.parse_args()
    base = args.base_date or datetime.now(TZ).date()
    with session_scope() as session:
        if args.if_empty and session.scalar(select(Agency.id).limit(1)) is not None:
            print("Database already seeded")
            return
        wipe(session)
        seed(session, base)
    print(f"Seeded fictional agency with base date {base}")


if __name__ == "__main__":
    main()

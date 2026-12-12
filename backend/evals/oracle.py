"""An independent check of the hard constraints, used to grade the matching engine.

Written separately from `shiftcover/matching` and on purpose in a different style: instead of
splitting shifts at local midnight, it samples the shift every 5 minutes and asks "what local
time is it now?" for each sample. Slower, but hard to get wrong in the same way, which is the
point of an oracle. It reads the raw scenario JSON, not the engine's types.
"""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

STEP = timedelta(minutes=5)


def _dt(s: str) -> datetime:
    return datetime.fromisoformat(s)


def _samples(start: datetime, end: datetime):
    t = start
    while t < end:
        yield t
        t += STEP


def violations(cg: dict, shift: dict, policy: dict) -> list[str]:
    tz = ZoneInfo(policy["timezone"])
    start, end = _dt(shift["start"]), _dt(shift["end"])
    client = shift["client"]
    out = []

    if shift.get("original_caregiver_id") == cg["id"]:
        out.append("original_caregiver")
    if not set(shift["required_skills"]) <= set(cg["skills"]):
        out.append("missing_skills")
    if cg["id"] in client["do_not_send_ids"]:
        out.append("do_not_send")
    if client["gender_preference"] and client["gender_preference"] != cg["gender"]:
        out.append("gender")
    if client["language_required"] and client["language_required"] not in cg["languages"]:
        out.append("language")
    if client["has_pets"] and cg["pet_allergy"]:
        out.append("pet_allergy")

    last_minute_local = (end - timedelta(minutes=1)).astimezone(tz)
    last_day = last_minute_local.date()
    if (
        date.fromisoformat(cg["cpr_expires"]) < last_day
        or date.fromisoformat(cg["tb_expires"]) < last_day
    ):
        out.append("credentials")

    called = {date.fromisoformat(d) for d in cg["called_out_days"]}
    if start.astimezone(tz).date() in called or last_day in called:
        out.append("called_out_today")

    for t in _samples(start, end):
        local = t.astimezone(tz)
        minute = local.hour * 60 + local.minute
        windows = cg["availability"].get(str(local.weekday()), [])
        # a sample at minute m stands for [m, m+5); it must sit inside one window
        if not any(a <= minute and minute + 5 <= b for a, b in windows):
            out.append("availability")
            break

    others = [s for s in cg["assigned_shifts"] if s["shift_id"] != shift["shift_id"]]
    if any(_dt(s["start"]) < end and start < _dt(s["end"]) for s in others):
        out.append("overlap")

    if not policy["allow_overtime"]:
        minutes_by_week: dict[date, int] = {}
        for s in [*others, {"start": shift["start"], "end": shift["end"]}]:
            for t in _samples(_dt(s["start"]), _dt(s["end"])):
                local_day = t.astimezone(tz).date()
                monday = local_day - timedelta(days=local_day.weekday())
                minutes_by_week[monday] = minutes_by_week.get(monday, 0) + 5
        weeks_of_shift = {
            (t.astimezone(tz).date() - timedelta(days=t.astimezone(tz).weekday()))
            for t in _samples(start, end)
        }
        limit = policy["max_weekly_hours"] * 60
        if any(minutes_by_week[w] > limit for w in weeks_of_shift):
            out.append("overtime")
    return out

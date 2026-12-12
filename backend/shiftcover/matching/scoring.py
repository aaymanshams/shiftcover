"""Soft scoring. Every component is in [0, 1]; the total is a weighted sum, also in [0, 1].

The breakdown is stored with each candidate so a scheduler can see why someone ranked where
they did.
"""

import math
from zoneinfo import ZoneInfo

from .timeutil import overlap_hours, weeks_touched
from .types import AgencyPolicy, CaregiverProfile, ShiftRequest

CONTINUITY_FULL_AT = 5  # visits with this client for a full continuity score


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def hours_in_shift_week(cg: CaregiverProfile, shift: ShiftRequest, policy: AgencyPolicy) -> float:
    """Hours already booked in the agency week the shift starts in (excluding this shift)."""
    tz = ZoneInfo(policy.timezone)
    week_start, week_end = weeks_touched(shift.start, shift.end, tz)[0]
    return sum(
        overlap_hours(s.start, s.end, week_start, week_end)
        for s in cg.assigned_shifts
        if s.shift_id != shift.shift_id
    )


def score(cg: CaregiverProfile, shift: ShiftRequest, policy: AgencyPolicy) -> tuple[float, dict]:
    w = policy.weights
    client = shift.client

    distance_km = haversine_km(cg.home_lat, cg.home_lon, client.lat, client.lon)
    visits = cg.past_visits_by_client.get(client.id, 0)
    week_hours = hours_in_shift_week(cg, shift, policy)

    values = {
        "distance": max(0.0, 1 - distance_km / policy.max_distance_km),
        "preferred": 1.0 if cg.id in client.preferred_caregiver_ids else 0.0,
        "continuity": min(1.0, visits / CONTINUITY_FULL_AT),
        "reliability": max(0.0, min(1.0, cg.acceptance_rate)),
        "hours_balance": max(0.0, 1 - week_hours / policy.max_weekly_hours),
    }
    weights = {
        "distance": w.distance,
        "preferred": w.preferred,
        "continuity": w.continuity,
        "reliability": w.reliability,
        "hours_balance": w.hours_balance,
    }
    components = {
        name: {
            "value": round(values[name], 4),
            "weight": weights[name],
            "points": round(values[name] * weights[name], 4),
        }
        for name in values
    }
    total = round(sum(c["points"] for c in components.values()), 4)
    breakdown = {
        "total": total,
        "components": components,
        "facts": {
            "distance_km": round(distance_km, 2),
            "past_visits_with_client": visits,
            "hours_booked_this_week": round(week_hours, 2),
            "acceptance_rate": cg.acceptance_rate,
            "preferred_by_client": cg.id in client.preferred_caregiver_ids,
        },
    }
    return total, breakdown

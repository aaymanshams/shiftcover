"""Matching: 50 scenarios built from real seeded shifts (see build_matching.py).

Two questions:
1. Does the engine ever call someone eligible who breaks a hard rule? Graded by an independent
   oracle (oracle.py). Also counts the opposite error: excluding someone the oracle allows.
2. How often is the engine's first choice the scheduler's pick?
"""

import json
from datetime import date, datetime

from shiftcover.matching import (
    AgencyPolicy,
    AssignedShift,
    CaregiverProfile,
    ClientProfile,
    ShiftRequest,
    rank_candidates,
)

from .common import DATA, pct, table
from .oracle import violations


def _dt(s: str) -> datetime:
    return datetime.fromisoformat(s)


def to_profile(c: dict) -> CaregiverProfile:
    return CaregiverProfile(
        id=c["id"],
        name=c["name"],
        gender=c["gender"],
        languages=frozenset(c["languages"]),
        skills=frozenset(c["skills"]),
        home_lat=c["home_lat"],
        home_lon=c["home_lon"],
        availability={int(k): [tuple(w) for w in v] for k, v in c["availability"].items()},
        cpr_expires=date.fromisoformat(c["cpr_expires"]),
        tb_expires=date.fromisoformat(c["tb_expires"]),
        pet_allergy=c["pet_allergy"],
        acceptance_rate=c["acceptance_rate"],
        hire_date=date.fromisoformat(c["hire_date"]),
        assigned_shifts=tuple(
            AssignedShift(s["shift_id"], s["client_id"], _dt(s["start"]), _dt(s["end"]))
            for s in c["assigned_shifts"]
        ),
        past_visits_by_client={int(k): v for k, v in c["past_visits_by_client"].items()},
        called_out_days=frozenset(date.fromisoformat(d) for d in c["called_out_days"]),
    )


def to_shift(s: dict) -> ShiftRequest:
    cl = s["client"]
    return ShiftRequest(
        shift_id=s["shift_id"],
        client=ClientProfile(
            id=cl["id"],
            lat=cl["lat"],
            lon=cl["lon"],
            gender_preference=cl["gender_preference"],
            language_required=cl["language_required"],
            has_pets=cl["has_pets"],
            is_vip=cl["is_vip"],
            preferred_caregiver_ids=frozenset(cl["preferred_caregiver_ids"]),
            do_not_send_ids=frozenset(cl["do_not_send_ids"]),
        ),
        start=_dt(s["start"]),
        end=_dt(s["end"]),
        required_skills=frozenset(s["required_skills"]),
        original_caregiver_id=s["original_caregiver_id"],
    )


def to_policy(p: dict) -> AgencyPolicy:
    return AgencyPolicy(
        timezone=p["timezone"],
        allow_overtime=p["allow_overtime"],
        max_weekly_hours=p["max_weekly_hours"],
    )


def load() -> list[dict]:
    return json.loads((DATA / "matching_scenarios.json").read_text())


def run() -> tuple[str, dict]:
    scenarios = load()
    checked = violations_found = false_exclusions = code_mismatch = 0
    examples: list[dict] = []
    top1 = top3 = with_pick = none_agree = 0
    rows = []
    for scn in scenarios:
        policy = to_policy(scn["policy"])
        ranked = rank_candidates(
            [to_profile(c) for c in scn["caregivers"]], to_shift(scn["shift"]), policy
        )
        raw = {c["id"]: c for c in scn["caregivers"]}
        for r in ranked:
            checked += 1
            truth = set(violations(raw[r.caregiver_id], scn["shift"], scn["policy"]))
            engine = {f.code for f in r.failures}
            if r.eligible and truth:
                violations_found += 1
                examples.append(
                    {
                        "scenario": scn["id"],
                        "caregiver": r.caregiver_id,
                        "kind": "eligible but breaks",
                        "oracle": sorted(truth),
                    }
                )
            elif not r.eligible and not truth:
                false_exclusions += 1
                examples.append(
                    {
                        "scenario": scn["id"],
                        "caregiver": r.caregiver_id,
                        "kind": "excluded but allowed",
                        "engine": sorted(engine),
                    }
                )
            elif engine != truth:
                code_mismatch += 1
        eligible = [r for r in ranked if r.eligible]
        pick = scn["scheduler_pick"]
        first = eligible[0].caregiver_id if eligible else None
        if pick is None:
            none_agree += first is None
        else:
            with_pick += 1
            top1 += first == pick
            top3 += pick in [r.caregiver_id for r in eligible[:3]]
        rows.append([scn["id"], len(eligible), first, pick])

    no_pick = len(scenarios) - with_pick
    data = {
        "scenarios": len(scenarios),
        "caregiver_checks": checked,
        "constraint_violations": violations_found,
        "false_exclusions": false_exclusions,
        "reason_code_mismatches": code_mismatch,
        "scenarios_with_scheduler_pick": with_pick,
        "top1_agreement": top1 / with_pick if with_pick else None,
        "top3_agreement": top3 / with_pick if with_pick else None,
        "no_candidate_scenarios": no_pick,
        "no_candidate_agreement": none_agree / no_pick if no_pick else None,
        "examples": examples[:20],
        "per_scenario": rows,
    }
    md = [
        "# Matching",
        "",
        f"{len(scenarios)} scenarios from seeded shifts (including overnight shifts, the "
        "2026-03-08 DST change, and credentials that expire during the second week). Every "
        "caregiver in every scenario is checked against an independent oracle.",
        "",
        table(
            ["Metric", "Value"],
            [
                ["Caregiver checks", f"{checked:,}"],
                ["Hard-constraint violations (eligible but breaks a rule)", violations_found],
                ["Wrongly excluded (oracle finds no rule broken)", false_exclusions],
                ["Excluded, but for different reasons than the oracle", code_mismatch],
                [
                    f"Top choice = scheduler pick ({with_pick} scenarios)",
                    pct(data["top1_agreement"]),
                ],
                ["Scheduler pick in engine's top 3", pct(data["top3_agreement"])],
                [
                    f"Both agree nobody is eligible ({no_pick} scenarios)",
                    pct(data["no_candidate_agreement"]),
                ],
            ],
        ),
        "",
        "The scheduler pick is a written rule of thumb (preferred caregiver, then someone who "
        "knows the client, then the closest person not already near 40 hours), not real "
        "scheduler data. See `build_matching.py`.",
    ]
    if examples:
        md += [
            "",
            "## Disagreements with the oracle",
            "",
            table(
                ["Scenario", "Caregiver", "Kind", "Detail"],
                [
                    [
                        e["scenario"],
                        e["caregiver"],
                        e["kind"],
                        ", ".join(e.get("oracle", e.get("engine", []))),
                    ]
                    for e in examples
                ],
            ),
        ]
    return "\n".join(md), data

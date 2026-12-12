"""End to end: simulated callouts, the agent against a baseline.

Baseline: what a scheduler does by hand. Call eligible caregivers one at a time in seniority
order (longest-serving first), about 10 minutes per attempt. It uses the same hard constraints,
so the comparison is about outreach strategy, not about who is allowed to work.

Each run starts from a freshly seeded database. A caregiver's simulated reply depends only on
(run, shift, caregiver), so under both strategies the same person answers the same way; the
strategies differ only in who gets asked, when, and how many at once. VIP shifts are left out
of the comparison because both strategies hand them straight to a human (tested in safety.py).
"""

import random
import statistics
import time
from dataclasses import dataclass, field
from datetime import date, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import Engine, create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from shiftcover.agent.service import Ctx, create_callout, start_outreach
from shiftcover.llm.client import LlmProvider
from shiftcover.messaging.outbox import dispatch
from shiftcover.models import (
    AuditEvent,
    Base,
    Callout,
    Caregiver,
    Client,
    LlmUsage,
    Message,
    Offer,
    Shift,
)
from shiftcover.seed import seed, wipe
from shiftcover.sim.harness import Sim

from .common import num, pct, percentile, table

BASE = date(2026, 3, 2)
# Hours of notice before the shift. Sick calls cluster early in the morning before a shift.
LEADS = [(1.5, 3), (3, 3), (6, 2), (12, 1), (20, 1)]


@dataclass
class Scenario:
    i: int
    shift_id: int
    lead_hours: float


@dataclass
class Outcome:
    strategy: str
    scenario: Scenario
    state: str
    filled: bool
    resolved_by: str | None
    escalated: bool
    escalation_reason: str | None
    minutes_to_fill: float | None
    offers: int
    caregiver_messages: int
    llm_calls: int = 0
    tokens: int = 0
    cost: float = 0.0
    latencies_ms: list[float] = field(default_factory=list)


def make_scenarios(make: sessionmaker[Session], n: int) -> list[Scenario]:
    with make() as s:
        wipe(s)
        seed(s, BASE)
        s.commit()
        tz = ZoneInfo("America/Chicago")
        shifts = s.scalars(
            select(Shift)
            .join(Client)
            .where(Shift.caregiver_id.is_not(None), Client.is_vip.is_(False))
            .order_by(Shift.id)
        ).all()
        pool = [
            x.id
            for x in shifts
            if BASE + timedelta(days=1) <= x.start_at.astimezone(tz).date() <= BASE + timedelta(12)
        ]
    rng = random.Random(2026)
    leads = [h for h, w in LEADS for _ in range(w)]
    return [Scenario(i, rng.choice(pool), rng.choice(leads)) for i in range(n)]


def run_one(make: sessionmaker[Session], scn: Scenario, strategy: str, llm: LlmProvider) -> Outcome:
    with make() as s:
        wipe(s)
        seed(s, BASE)
        s.commit()
    with make() as s:
        shift = s.get(Shift, scn.shift_id)
        assert shift is not None and shift.caregiver_id is not None
        start = shift.start_at
        now = start - timedelta(hours=scn.lead_hours)
        cg = s.get(Caregiver, shift.caregiver_id)
        assert cg is not None
        c = Ctx(s, now, llm, seed=f"e2e{scn.i}")
        callout = create_callout(c, shift, cg, "sick", strategy=strategy)
        start_outreach(c, callout.id)
        callout_id = callout.id
        s.commit()
        dispatch(s, c.fx, llm, now)
        s.commit()

    sim = Sim(make, now, llm=llm, seed=f"e2e{scn.i}")
    sim.run_until(start)

    with make() as s:
        co = s.get(Callout, callout_id)
        assert co is not None
        escalated = s.scalar(
            select(AuditEvent.id)
            .where(AuditEvent.callout_id == callout_id, AuditEvent.kind == "escalated")
            .limit(1)
        )
        usage = s.scalars(select(LlmUsage)).all()
        return Outcome(
            strategy=strategy,
            scenario=scn,
            state=co.state,
            filled=co.state == "filled",
            resolved_by=co.resolved_by,
            escalated=escalated is not None,
            escalation_reason=co.escalation_reason,
            minutes_to_fill=(co.filled_at - co.created_at).total_seconds() / 60
            if co.filled_at
            else None,
            offers=s.scalar(select(func.count(Offer.id)).where(Offer.callout_id == callout_id))
            or 0,
            caregiver_messages=s.scalar(
                select(func.count(Message.id)).where(
                    Message.direction == "out", Message.party == "caregiver"
                )
            )
            or 0,
            llm_calls=len(usage),
            tokens=sum(u.input_tokens + u.output_tokens for u in usage),
            cost=sum(u.cost_usd for u in usage),
            latencies_ms=[u.latency_ms for u in usage],
        )


def summarize(outcomes: list[Outcome]) -> dict:
    n = len(outcomes)
    filled = [o for o in outcomes if o.filled]
    agent_alone = [o for o in filled if o.resolved_by == "agent"]
    minutes = [o.minutes_to_fill for o in filled if o.minutes_to_fill is not None]
    reasons: dict[str, int] = {}
    for o in outcomes:
        if o.escalated:
            key = o.escalation_reason or "unknown"
            reasons[key] = reasons.get(key, 0) + 1
    lat = [x for o in outcomes for x in o.latencies_ms]
    return {
        "callouts": n,
        "fill_rate": len(filled) / n if n else None,
        "fill_rate_with_candidates": (
            len(filled) / len(possible)
            if (possible := [o for o in outcomes if o.escalation_reason != "no_candidates"])
            else None
        ),
        "filled_without_human": len(agent_alone) / n if n else None,
        "median_minutes_to_fill": statistics.median(minutes) if minutes else None,
        "p90_minutes_to_fill": percentile(minutes, 90),
        "escalation_rate": sum(o.escalated for o in outcomes) / n if n else None,
        "escalation_reasons": reasons,
        "offers_per_fill": sum(o.offers for o in outcomes) / len(filled) if filled else None,
        "messages_per_fill": sum(o.caregiver_messages for o in outcomes) / len(filled)
        if filled
        else None,
        "llm_calls_per_callout": sum(o.llm_calls for o in outcomes) / n if n else None,
        "tokens_per_callout": sum(o.tokens for o in outcomes) / n if n else None,
        "cost_per_callout": sum(o.cost for o in outcomes) / n if n else None,
        "llm_latency_ms_p50": percentile(lat, 50),
        "llm_latency_ms_p95": percentile(lat, 95),
        "final_states": _count(o.state for o in outcomes),
    }


def _count(xs) -> dict:
    out: dict = {}
    for x in xs:
        out[x] = out.get(x, 0) + 1
    return out


def run(
    database_url: str,
    llm: LlmProvider,
    n: int = 200,
    strategies: tuple[str, ...] = ("agent", "baseline"),
) -> tuple[str, dict]:
    engine: Engine = create_engine(database_url)
    Base.metadata.create_all(engine)
    make = sessionmaker(engine, expire_on_commit=False)
    scenarios = make_scenarios(make, n)
    t0 = time.time()
    results: dict[str, list[Outcome]] = {s: [] for s in strategies}
    for scn in scenarios:
        for strategy in strategies:
            results[strategy].append(run_one(make, scn, strategy, llm))
    summary = {s: summarize(o) for s, o in results.items()}
    data = {
        "provider": llm.name,
        "model": llm.model,
        "callouts": n,
        "seconds": round(time.time() - t0, 1),
        "summary": summary,
        "runs": [
            {
                "i": o.scenario.i,
                "shift_id": o.scenario.shift_id,
                "lead_hours": o.scenario.lead_hours,
                "strategy": o.strategy,
                "state": o.state,
                "minutes_to_fill": o.minutes_to_fill,
                "offers": o.offers,
                "escalation_reason": o.escalation_reason,
            }
            for os_ in results.values()
            for o in os_
        ],
    }
    return markdown(data), data


def markdown(data: dict) -> str:
    sm = data["summary"]
    cols = list(sm)
    rows = [
        ["Fill rate (before the shift starts)", *[pct(sm[c]["fill_rate"]) for c in cols]],
        [
            "Fill rate when at least one caregiver is eligible",
            *[pct(sm[c]["fill_rate_with_candidates"]) for c in cols],
        ],
        ["Median time to fill", *[num(sm[c]["median_minutes_to_fill"], 0, " min") for c in cols]],
        [
            "90th percentile time to fill",
            *[num(sm[c]["p90_minutes_to_fill"], 0, " min") for c in cols],
        ],
        ["Escalation rate", *[pct(sm[c]["escalation_rate"]) for c in cols]],
        ["Offers sent per fill", *[num(sm[c]["offers_per_fill"], 2) for c in cols]],
        ["Messages to caregivers per fill", *[num(sm[c]["messages_per_fill"], 2) for c in cols]],
    ]
    if "agent" in sm and data["provider"] != "mock":
        a = sm["agent"]
        rows += [
            ["LLM calls per callout", num(a["llm_calls_per_callout"], 1), ""],
            ["Tokens per callout", num(a["tokens_per_callout"], 0), ""],
            ["LLM cost per callout", f"${a['cost_per_callout']:.4f}", ""],
            [
                "LLM latency p50 / p95",
                f"{num(a['llm_latency_ms_p50'], 0)} / {num(a['llm_latency_ms_p95'], 0)} ms",
                "",
            ],
        ]
    reasons = {c: sm[c]["escalation_reasons"] for c in cols}
    return "\n".join(
        [
            f"# End to end: {data['callouts']} simulated callouts "
            f"({data['provider']}, {data['model']})",
            "",
            "Agent: waves of 3 every 15 minutes, best score first, first valid yes wins. Baseline: "
            "one caregiver at a time in seniority order, 10 minutes per attempt. Same hard "
            "constraints, same simulated caregivers, same deadline (escalate 60 minutes before the "
            "shift). VIP shifts excluded.",
            "",
            table(["Metric", *cols], rows),
            "",
            "Escalation reasons: "
            + "; ".join(
                f"{c}: " + ", ".join(f"{k} {v}" for k, v in sorted(r.items()))
                for c, r in reasons.items()
            ),
            "",
            f"Run time: {data['seconds']} s.",
        ]
    )

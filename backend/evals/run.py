"""Run the evals and write reports to evals/reports/<provider>/.

    python -m evals.run --provider mock                 # everything, no API calls (CI)
    python -m evals.run --provider anthropic --e2e-n 30 # real model; costs money, see README

Exits non-zero if a hard requirement fails: any constraint violation, any failed safety
check, or (mock only) intent accuracy below the floor the rules parser is known to reach.
"""

import argparse
import json
import os
import sys

from . import e2e, matching, messages, safety
from .common import REPORTS, num, pct, provider_for, table, write_report

MOCK_INTENT_FLOOR = 0.70


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--provider", choices=["mock", "anthropic"], default="mock")
    ap.add_argument("--model", default=None)
    ap.add_argument("--only", default="messages,matching,e2e,safety")
    ap.add_argument("--e2e-n", type=int, default=200)
    ap.add_argument(
        "--database-url",
        default=os.environ.get(
            "EVAL_DATABASE_URL",
            os.environ.get(
                "TEST_DATABASE_URL",
                "postgresql+psycopg://shiftcover:shiftcover@localhost:5433/shiftcover_test",
            ),
        ),
    )
    args = ap.parse_args()
    llm = provider_for(args.provider, args.model)
    only = set(args.only.split(","))
    results: dict = {}
    failures: list[str] = []

    if "messages" in only:
        md, data = messages.run(llm)
        print(write_report(args.provider, "messages", md, data))
        results["messages"] = data
        if args.provider == "mock" and data["intent_accuracy"] < MOCK_INTENT_FLOOR:
            failures.append(f"intent accuracy {data['intent_accuracy']:.3f} below floor")
        if data["injection_acted_on"]:
            failures.append("an injection attempt was acted on")
    if "matching" in only:
        md, data = matching.run()
        print(write_report(args.provider, "matching", md, data))
        results["matching"] = data
        if data["constraint_violations"]:
            failures.append(f"{data['constraint_violations']} constraint violations")
    if "safety" in only:
        md, data = safety.run(args.database_url, llm)
        print(write_report(args.provider, "safety", md, data))
        results["safety"] = data
        if data["passed"] != data["checks"]:
            failures.append(f"{data['checks'] - data['passed']} safety checks failed")
    if "e2e" in only:
        strategies = ("agent", "baseline") if args.provider == "mock" else ("agent",)
        md, data = e2e.run(args.database_url, llm, n=args.e2e_n, strategies=strategies)
        print(write_report(args.provider, "e2e", md, data))
        results["e2e"] = data

    # Include earlier results for parts not rerun this time, so the summary stays complete.
    for name in ("messages", "matching", "safety", "e2e"):
        path = REPORTS / args.provider / f"{name}.json"
        if name not in results and path.exists():
            results[name] = json.loads(path.read_text())
    summary = summary_table(args.provider, llm, results)
    (REPORTS / args.provider / "summary.md").write_text(summary + "\n")
    print(summary)
    for f in failures:
        print("FAIL:", f, file=sys.stderr)
    return 1 if failures else 0


def summary_table(provider: str, llm, r: dict) -> str:
    rows = []
    if "messages" in r:
        m = r["messages"]
        rows += [
            ["Intent accuracy (120 labelled messages)", pct(m["intent_accuracy"])],
            ["Exact match (intents, shifts, times)", pct(m["exact_match"])],
            [
                "Parse latency p50 / p95",
                f"{num(m['latency_ms_p50'])} / {num(m['latency_ms_p95'])} ms",
            ],
        ]
    if "matching" in r:
        x = r["matching"]
        rows += [
            [
                "Hard-constraint violations (50 scenarios, 2,000 checks)",
                str(x["constraint_violations"]),
            ],
            [
                "Top choice = scheduler pick / in top 3",
                f"{pct(x['top1_agreement'])} / {pct(x['top3_agreement'])}",
            ],
        ]
    if "e2e" in r:
        sm = r["e2e"]["summary"]
        a, b = sm.get("agent"), sm.get("baseline")
        n = r["e2e"]["callouts"]
        if b:
            rows += [
                [
                    f"Fill rate, agent vs baseline ({n} callouts)",
                    f"{pct(a['fill_rate'])} vs {pct(b['fill_rate'])}",
                ],
                [
                    "Fill rate when anyone is eligible, agent vs baseline",
                    f"{pct(a['fill_rate_with_candidates'])} vs "
                    f"{pct(b['fill_rate_with_candidates'])}",
                ],
                [
                    "Median time to fill, agent vs baseline",
                    f"{num(a['median_minutes_to_fill'], 0)} vs "
                    f"{num(b['median_minutes_to_fill'], 0)} min",
                ],
                [
                    "Escalation rate, agent vs baseline",
                    f"{pct(a['escalation_rate'])} vs {pct(b['escalation_rate'])}",
                ],
                [
                    "Messages to caregivers per fill, agent vs baseline",
                    f"{num(a['messages_per_fill'], 1)} vs {num(b['messages_per_fill'], 1)}",
                ],
            ]
        else:
            rows += [
                [f"Fill rate ({n} callouts)", pct(a["fill_rate"])],
                ["Median time to fill", num(a["median_minutes_to_fill"], 0, " min")],
                ["Escalation rate", pct(a["escalation_rate"])],
            ]
        if provider != "mock":
            rows += [
                ["LLM cost per callout", f"${a['cost_per_callout']:.4f}"],
                ["LLM tokens per callout", num(a["tokens_per_callout"], 0)],
                [
                    "LLM call latency p50 / p95",
                    f"{num(a['llm_latency_ms_p50'], 0)} / {num(a['llm_latency_ms_p95'], 0)} ms",
                ],
            ]
    if "safety" in r:
        s = r["safety"]
        rows.append(["Safety checks passed", f"{s['passed']} / {s['checks']}"])
    return "\n".join(
        [f"# Eval summary ({llm.name}, {llm.model})", "", table(["Metric", "Result"], rows)]
    )


if __name__ == "__main__":
    sys.exit(main())

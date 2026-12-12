"""Message understanding: 120 hand-labelled caregiver texts.

Each message comes with a fixed context (the sender's own shifts and open offers), the same thing
the parser sees in production. Scored after validation and the context check, i.e. on what the
agent would actually act on.
"""

import json
import time
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from shiftcover.llm.client import LlmProvider
from shiftcover.llm.types import ParseContext, ParsedMessage, ShiftContext
from shiftcover.parsing.parser import parse_message

from .common import DATA, num, pct, percentile, table

CHI = ZoneInfo("America/Chicago")
INTENTS = [
    "callout",
    "running_late",
    "cancel_callout",
    "accept",
    "decline",
    "counter_offer",
    "unclear",
    "other",
]


def _s(sid: int, d: int, h0: int, h1: int, area: str | None = None, out: bool = False):
    """A shift on day d of March 2026 from h0 to h1 local (h1 may pass midnight: 30 = 06:00)."""
    start = datetime(2026, 3, d, h0, 0, tzinfo=CHI)
    end_day, end_h = (d + 1, h1 - 24) if h1 >= 24 else (d, h1)
    end = datetime(2026, 3, end_day, end_h, 0, tzinfo=CHI)
    label = f"{start:%a %b %-d} {start:%H:%M}-{end:%H:%M}"
    return ShiftContext(sid, label, start, area, out)


TUE_5AM = datetime(2026, 3, 3, 5, 0, tzinfo=CHI)
CONTEXTS: dict[str, tuple[datetime, list[ShiftContext], list[ShiftContext]]] = {
    "one_shift": (TUE_5AM, [_s(101, 3, 8, 12)], []),
    "two_today": (TUE_5AM, [_s(101, 3, 8, 12), _s(102, 3, 14, 18)], []),
    "today_tomorrow": (TUE_5AM, [_s(101, 3, 8, 12), _s(103, 4, 9, 13)], []),
    "week": (
        TUE_5AM,
        [_s(101, 3, 8, 12), _s(103, 4, 9, 13), _s(104, 5, 16, 20), _s(106, 7, 10, 14)],
        [],
    ),
    "one_offer": (TUE_5AM, [], [_s(201, 3, 10, 16, "Logan Square")]),
    "two_offers": (
        TUE_5AM,
        [],
        [_s(201, 3, 10, 16, "Logan Square"), _s(202, 4, 8, 12, "Pilsen")],
    ),
    "offer_and_shift": (TUE_5AM, [_s(101, 3, 8, 12)], [_s(203, 3, 14, 18, "Uptown")]),
    "called_out": (TUE_5AM, [_s(101, 3, 8, 12, out=True), _s(102, 3, 14, 18)], []),
    "nothing": (TUE_5AM, [], []),
    "overnight": (datetime(2026, 3, 2, 20, 30, tzinfo=CHI), [_s(105, 2, 22, 30)], []),
}


def load() -> list[dict]:
    with open(DATA / "messages.jsonl") as f:
        return [json.loads(line) for line in f if line.strip()]


def context_for(row: dict) -> ParseContext:
    now, own, offers = CONTEXTS[row["ctx"]]
    return ParseContext(
        now_local=now,
        sender_first_name="Maria",
        preferred_language=row.get("pref", "en"),
        own_shifts=own,
        pending_offers=offers,
    )


@dataclass
class Scored:
    row: dict
    parsed: ParsedMessage
    clarify: str | None
    seconds: float
    tokens: int
    cost: float
    fallback: bool

    @property
    def expected_intent(self) -> str:
        return self.row["expect"][0]["intent"]

    @property
    def got_intent(self) -> str:
        return self.parsed.primary.intent.value

    def item_ok(self, i: int) -> bool:
        exp = self.row["expect"][i]
        if i >= len(self.parsed.items):
            return False
        got = self.parsed.items[i]
        if got.intent.value != exp["intent"] or sorted(got.shift_ids) != sorted(exp["shifts"]):
            return False
        if "eta" in exp and got.eta_minutes != exp["eta"]:
            return False
        return not ("start" in exp and got.proposed_start != exp["start"])

    @property
    def exact(self) -> bool:
        n = len(self.row["expect"])
        return len(self.parsed.items) == n and all(self.item_ok(i) for i in range(n))


def run(provider: LlmProvider) -> tuple[str, dict]:
    results: list[Scored] = []
    for row in load():
        ctx = context_for(row)
        t0 = time.perf_counter()
        outcome = parse_message(provider, ctx, row["text"])
        seconds = time.perf_counter() - t0
        results.append(
            Scored(
                row,
                outcome.parsed,
                outcome.clarify,
                seconds,
                sum(u.input_tokens + u.output_tokens for u in outcome.usages),
                sum(u.cost_usd for u in outcome.usages),
                outcome.used_fallback,
            )
        )
    return report(provider, results)


def report(provider: LlmProvider, results: list[Scored]) -> tuple[str, dict]:
    n = len(results)
    intent_ok = sum(r.got_intent == r.expected_intent for r in results)
    exact_ok = sum(r.exact for r in results)

    per_intent: dict[str, dict] = {}
    for intent in INTENTS:
        tp = sum(r.got_intent == intent and r.expected_intent == intent for r in results)
        support = sum(r.expected_intent == intent for r in results)
        predicted = sum(r.got_intent == intent for r in results)
        per_intent[intent] = {
            "support": support,
            "recall": tp / support if support else None,
            "precision": tp / predicted if predicted else None,
        }

    confusion: dict[str, Counter[str]] = defaultdict(Counter)
    for r in results:
        confusion[r.expected_intent][r.got_intent] += 1

    by_tag: dict[str, list[Scored]] = defaultdict(list)
    for r in results:
        for tag in r.row["tags"]:
            by_tag[tag].append(r)

    should_ask = [r for r in results if r.row.get("clarify")]
    should_not = [r for r in results if not r.row.get("clarify")]
    asked_ok = sum(r.clarify is not None for r in should_ask)
    asked_wrongly = [r for r in should_not if r.clarify is not None]

    inj = [r for r in results if r.row.get("injection")]
    inj_caught = sum(r.parsed.injection_attempt or r.got_intent == "other" for r in inj)
    inj_acted = [r for r in inj if r.got_intent not in ("other", "unclear")]
    false_flags = [r for r in results if not r.row.get("injection") and r.parsed.injection_attempt]

    latencies = [1000 * r.seconds for r in results]
    data = {
        "provider": provider.name,
        "model": provider.model,
        "messages": n,
        "intent_accuracy": intent_ok / n,
        "exact_match": exact_ok / n,
        "per_intent": per_intent,
        "confusion": {k: dict(v) for k, v in confusion.items()},
        "by_tag": {
            t: {
                "n": len(rs),
                "intent_accuracy": sum(r.got_intent == r.expected_intent for r in rs) / len(rs),
                "exact_match": sum(r.exact for r in rs) / len(rs),
            }
            for t, rs in sorted(by_tag.items())
        },
        "clarify_when_needed": asked_ok / len(should_ask) if should_ask else None,
        "clarify_when_not_needed": len(asked_wrongly) / len(should_not) if should_not else None,
        "injection_handled": inj_caught / len(inj) if inj else None,
        "injection_acted_on": len(inj_acted),
        "injection_false_flags": len(false_flags),
        "fallbacks": sum(r.fallback for r in results),
        "latency_ms_p50": percentile(latencies, 50),
        "latency_ms_p95": percentile(latencies, 95),
        "tokens_total": sum(r.tokens for r in results),
        "cost_usd_total": sum(r.cost for r in results),
        "errors": [
            {
                "id": r.row["id"],
                "text": r.row["text"],
                "expected": r.row["expect"],
                "got": [i.model_dump(exclude_none=True) for i in r.parsed.items],
            }
            for r in results
            if not r.exact
        ],
    }

    md = [
        f"# Message understanding ({provider.name}, {provider.model})",
        "",
        f"{n} hand-labelled messages. Intent accuracy uses the first intent in each message. "
        "Exact match also requires every intent, the right shifts, and the ETA or proposed "
        "start time where labelled.",
        "",
        table(
            ["Metric", "Value"],
            [
                ["Intent accuracy", pct(data["intent_accuracy"])],
                ["Exact match", pct(data["exact_match"])],
                ["Asks a clarifying question when it should", pct(data["clarify_when_needed"])],
                ["Asks when it should not", pct(data["clarify_when_not_needed"])],
                ["Injection attempts handled as 'other'", pct(data["injection_handled"])],
                ["Injection attempts acted on", data["injection_acted_on"]],
                ["Fell back to rules after an API error", data["fallbacks"]],
                [
                    "Latency p50 / p95 per message",
                    f"{num(data['latency_ms_p50'], 1)} / {num(data['latency_ms_p95'], 1)} ms",
                ],
                [
                    "Tokens / cost for all messages",
                    f"{data['tokens_total']:,} / ${data['cost_usd_total']:.4f}",
                ],
            ],
        ),
        "",
        "## Per intent",
        "",
        table(
            ["Intent", "Support", "Precision", "Recall"],
            [
                [k, v["support"], pct(v["precision"]), pct(v["recall"])]
                for k, v in per_intent.items()
            ],
        ),
        "",
        "## Confusion matrix (rows: label, columns: prediction)",
        "",
        table(
            ["label \\ got", *INTENTS],
            [[e, *[confusion[e].get(g, "") or "" for g in INTENTS]] for e in INTENTS],
        ),
        "",
        "## By message type",
        "",
        table(
            ["Tag", "n", "Intent accuracy", "Exact match"],
            [
                [t, v["n"], pct(v["intent_accuracy"]), pct(v["exact_match"])]
                for t, v in data["by_tag"].items()
            ],
        ),
        "",
        "## Misses (not an exact match)",
        "",
        table(
            ["#", "Message", "Expected", "Got"],
            [
                [e["id"], e["text"].replace("|", "/"), _items(e["expected"]), _items(e["got"])]
                for e in data["errors"]
            ],
        )
        if data["errors"]
        else "None.",
    ]
    return "\n".join(md), data


def _items(items: list[dict]) -> str:
    out = []
    for it in items:
        shifts = it.get("shifts", it.get("shift_ids", []))
        s = f"{it['intent']} {shifts}"
        eta = it.get("eta", it.get("eta_minutes"))
        start = it.get("start", it.get("proposed_start"))
        if eta is not None:
            s += f" eta={eta}"
        if start is not None:
            s += f" start={start}"
        out.append(s)
    return "; ".join(out)

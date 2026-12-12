"""Small helpers shared by the eval runners."""

import json
import math
from pathlib import Path
from typing import Any

from shiftcover.llm.anthropic_provider import AnthropicProvider
from shiftcover.llm.client import LlmProvider
from shiftcover.llm.mock_provider import MockProvider

ROOT = Path(__file__).parent
DATA = ROOT / "data"
REPORTS = ROOT / "reports"


def provider_for(name: str, model: str | None = None) -> LlmProvider:
    if name == "mock":
        return MockProvider()
    if name == "anthropic":
        from shiftcover.config import get_settings

        s = get_settings()
        return AnthropicProvider(model or s.llm_model, s.llm_effort, s.anthropic_api_key)
    raise ValueError(f"unknown provider {name}")


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    xs = sorted(values)
    k = (len(xs) - 1) * p / 100
    lo, hi = math.floor(k), math.ceil(k)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


def pct(x: float | None) -> str:
    return "n/a" if x is None else f"{100 * x:.1f}%"


def num(x: float | None, digits: int = 1, unit: str = "") -> str:
    return "n/a" if x is None else f"{x:.{digits}f}{unit}"


def table(headers: list[str], rows: list[list[Any]]) -> str:
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    out += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return "\n".join(out)


def write_report(provider: str, name: str, markdown: str, data: dict) -> Path:
    folder = REPORTS / provider
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.md").write_text(markdown.rstrip() + "\n")
    (folder / f"{name}.json").write_text(json.dumps(data, indent=2, default=str) + "\n")
    return folder / f"{name}.md"

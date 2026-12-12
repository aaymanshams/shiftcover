"""Mock provider: rule-based parsing and template wording. No network, no cost."""

import time

from .mock_rules import mock_parse
from .types import ComposeRequest, ParseContext, Usage


class MockProvider:
    name = "mock"
    model = "mock-rules-v1"

    def parse(
        self, ctx: ParseContext, text: str, retry_note: str | None = None
    ) -> tuple[str, Usage]:
        started = time.perf_counter()
        result = mock_parse(ctx, text).model_dump_json()
        latency = (time.perf_counter() - started) * 1000
        return result, Usage(self.name, self.model, "parse", latency_ms=latency)

    def compose(self, req: ComposeRequest) -> tuple[str, Usage]:
        return req.fallback_text, Usage(self.name, self.model, f"compose:{req.kind}")

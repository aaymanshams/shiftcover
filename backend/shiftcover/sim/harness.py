"""Discrete-event driver for tests and evals: jump the clock straight to the next due job.

The demo uses the DB clock and the worker thread instead. Both call the same agent code.
"""

from datetime import datetime, timedelta

from sqlalchemy.orm import Session, sessionmaker

from ..agent.inbound import InboundResult
from ..agent.jobs import next_due_at
from ..agent.runner import process_due_jobs, process_inbound
from ..clock import ManualClock
from ..llm.client import LlmProvider
from ..llm.mock_provider import MockProvider


class Sim:
    def __init__(
        self,
        make_session: sessionmaker[Session],
        start: datetime,
        llm: LlmProvider | None = None,
        seed: str = "sim",
    ):
        self.make_session = make_session
        self.clock = ManualClock(start)
        self.llm: LlmProvider = llm or MockProvider()
        self.seed = seed

    @property
    def now(self) -> datetime:
        return self.clock.now()

    def text(self, caregiver_id: int, body: str) -> InboundResult:
        with self.make_session() as session:
            return process_inbound(session, caregiver_id, body, self.now, self.llm, seed=self.seed)

    def run_until(self, until: datetime) -> int:
        ran = 0
        while True:
            with self.make_session() as session:
                due = next_due_at(session)
            if due is None or due > until:
                break
            self.clock.set(max(self.now, due))
            ran += process_due_jobs(
                self.make_session, lambda s: self.now, lambda s: self.llm, seed=self.seed
            )
        self.clock.set(max(self.now, until))
        return ran

    def run_for(self, minutes: float) -> int:
        return self.run_until(self.now + timedelta(minutes=minutes))

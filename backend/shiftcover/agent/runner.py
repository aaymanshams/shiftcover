"""Entry points that own the transaction boundaries: inbound texts and due jobs.

Pattern for both: decide and change state inside one transaction, commit (releasing row locks),
then word and store outgoing messages in a second transaction.
"""

import logging
from collections.abc import Callable
from datetime import datetime

from sqlalchemy.orm import Session, sessionmaker

from ..llm.client import LlmProvider
from ..messaging.outbox import dispatch
from ..models import Caregiver, Job
from .inbound import InboundResult, handle_inbound
from .jobs import claim_due_job
from .service import Ctx, get_agency, on_deadline, on_wave_timeout

log = logging.getLogger(__name__)


def process_inbound(
    session: Session,
    caregiver_id: int,
    text: str,
    now: datetime,
    llm: LlmProvider,
    channel: str = "sim",
    seed: str = "demo",
) -> InboundResult:
    cg = session.get(Caregiver, caregiver_id)
    if cg is None:
        raise ValueError(f"unknown caregiver {caregiver_id}")
    c = Ctx(session, now, llm, seed=seed)
    result = handle_inbound(c, cg, text, channel)
    session.commit()
    dispatch(session, c.fx, llm, now)
    session.commit()
    return result


def run_job(c: Ctx, job: Job) -> None:
    if job.kind == "wave_timeout":
        assert job.callout_id is not None
        on_wave_timeout(c, job.callout_id, int(job.payload["wave"]))
    elif job.kind == "deadline":
        assert job.callout_id is not None
        on_deadline(c, job.callout_id)
    elif job.kind == "simulated_text":
        agency = get_agency(c.session)
        if not agency.personas_enabled and not job.payload.get("scripted"):
            return
        cg = c.session.get(Caregiver, int(job.payload["caregiver_id"]))
        assert cg is not None
        handle_inbound(c, cg, str(job.payload["text"]), channel="sim")
    elif job.kind == "scripted_reply":
        from ..demo import run_scripted_reply

        run_scripted_reply(c, job.payload)
    elif job.kind == "demo_end":
        from ..demo import end_guided_demo

        end_guided_demo(c)
    else:
        raise ValueError(f"unknown job kind {job.kind}")


def process_due_jobs(
    make_session: sessionmaker[Session],
    now_fn: Callable[[Session], datetime],
    llm_fn: Callable[[Session], LlmProvider],
    seed: str = "demo",
    max_jobs: int = 200,
) -> int:
    done = 0
    while done < max_jobs:
        with make_session() as session:
            now = now_fn(session)
            job = claim_due_job(session, now)
            if job is None:
                return done
            llm = llm_fn(session)
            c = Ctx(session, now, llm, seed=seed)
            job_id = job.id
            try:
                run_job(c, job)
                job.status = "done"
                session.commit()
            except Exception as exc:
                session.rollback()
                log.exception("job %s failed", job_id)
                failed = session.get(Job, job_id)
                if failed is not None:
                    failed.attempts += 1
                    failed.last_error = str(exc)[:500]
                    failed.status = "failed" if failed.attempts >= 3 else "pending"
                    session.commit()
                done += 1
                continue
            dispatch(session, c.fx, llm, now)
            session.commit()
        done += 1
    return done

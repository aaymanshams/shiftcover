"""Background worker: runs due jobs against the simulated clock.

Run standalone with `python -m shiftcover.worker`, or as a thread inside the API process
(RUN_WORKER_IN_PROCESS=true) on hosting where a separate worker costs extra.
"""

import logging
import threading
import time

from .agent.runner import process_due_jobs
from .clock import sim_now
from .config import get_settings
from .db import session_factory
from .llm.client import get_provider
from .logging_setup import setup_logging

log = logging.getLogger(__name__)


def run_forever(stop: threading.Event | None = None) -> None:
    settings = get_settings()
    make_session = session_factory()
    log.info("worker started", extra={"poll_seconds": settings.worker_poll_seconds})
    while stop is None or not stop.is_set():
        try:
            n = process_due_jobs(make_session, sim_now, get_provider)
            if n:
                log.info("ran jobs", extra={"count": n})
        except Exception:
            log.exception("worker loop error")
        time.sleep(settings.worker_poll_seconds)


def start_in_thread() -> threading.Event:
    stop = threading.Event()
    threading.Thread(target=run_forever, args=(stop,), daemon=True, name="worker").start()
    return stop


if __name__ == "__main__":
    setup_logging()
    run_forever()

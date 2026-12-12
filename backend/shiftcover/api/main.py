import logging
import time
from collections.abc import Iterator
from contextlib import asynccontextmanager
from datetime import timedelta

from fastapi import Depends, FastAPI, Form, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from .. import clock, demo
from ..agent import scheduler
from ..agent.runner import process_inbound
from ..agent.service import Ctx, get_agency
from ..config import get_settings
from ..db import session_factory
from ..llm.client import get_provider, spent_today
from ..logging_setup import setup_logging
from ..messaging.outbox import dispatch
from ..messaging.twilio import valid_signature
from ..metrics import compute_metrics
from ..models import AuditEvent, Callout, Caregiver, Message
from . import views
from .ratelimit import RateLimitMiddleware

log = logging.getLogger("shiftcover.api")
settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging()
    if not hasattr(app.state, "sessionmaker"):
        app.state.sessionmaker = session_factory()
    stop = None
    if settings.run_worker_in_process and not getattr(app.state, "testing", False):
        from ..worker import start_in_thread

        stop = start_in_thread()
    yield
    if stop is not None:
        stop.set()


app = FastAPI(title="shiftcover", version="0.1.0", lifespan=lifespan)
app.add_middleware(RateLimitMiddleware, per_minute=settings.rate_limit_per_minute)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
    allow_methods=["*"],
    allow_headers=["*"],
)


def get_db(request: Request) -> Iterator[Session]:
    with request.app.state.sessionmaker() as session:
        yield session


def require_admin(x_admin_token: str | None = Header(default=None)) -> None:
    if x_admin_token != settings.admin_token:
        raise HTTPException(401, "admin token required")


def _act(session: Session, fn, *args, **kwargs) -> dict:
    """Run a scheduler action with the same commit-then-dispatch pattern as the agent."""
    now = clock.sim_now(session)
    llm = get_provider(session)
    c = Ctx(session, now, llm)
    try:
        fn(c, *args, **kwargs)
    except scheduler.ActionError as exc:
        session.rollback()
        raise HTTPException(409, {"message": str(exc), "failures": exc.failures}) from exc
    session.commit()
    dispatch(session, c.fx, llm, now)
    session.commit()
    return {"ok": True}


# --- health and state ----------------------------------------------------------


@app.get("/api/health")
def health(db: Session = Depends(get_db)) -> dict:
    db.execute(text("SELECT 1"))
    return {"status": "ok"}


@app.get("/api/state")
def state(db: Session = Depends(get_db)) -> dict:
    agency = get_agency(db)
    llm = get_provider(db)
    data = {
        "clock": clock.clock_state(db),
        "agency": views.agency(agency),
        "llm": {
            "provider": llm.name,
            "model": llm.model,
            "configured": settings.llm_provider,
            "spent_today_usd": round(spent_today(db), 4),
            "daily_budget_usd": settings.llm_daily_budget_usd,
        },
        "whatsapp_enabled": bool(settings.twilio_enabled and settings.demo_whatsapp_to),
        "whatsapp_caregiver_id": settings.demo_whatsapp_caregiver_id,
    }
    db.commit()  # the clock row may have been created
    return data


class AdvanceBody(BaseModel):
    minutes: float = Field(gt=0, le=24 * 60)


@app.post("/api/clock/advance")
def advance(body: AdvanceBody, db: Session = Depends(get_db)) -> dict:
    clock.advance(db, timedelta(minutes=body.minutes))
    db.commit()
    return clock.clock_state(db)


class SpeedBody(BaseModel):
    speed: float = Field(ge=0, le=120)


@app.post("/api/clock/speed")
def speed(body: SpeedBody, db: Session = Depends(get_db)) -> dict:
    clock.set_speed(db, body.speed)
    db.commit()
    return clock.clock_state(db)


class SettingsBody(BaseModel):
    auto_assign: bool | None = None
    allow_overtime: bool | None = None
    personas_enabled: bool | None = None


@app.put("/api/settings")
def update_settings(body: SettingsBody, db: Session = Depends(get_db)) -> dict:
    agency = get_agency(db)
    for key, value in body.model_dump(exclude_none=True).items():
        setattr(agency, key, value)
    db.add(
        AuditEvent(
            sim_time=clock.sim_now(db),
            kind="settings_changed",
            reason="Agency settings changed",
            data=body.model_dump(exclude_none=True),
        )
    )
    db.commit()
    return views.agency(agency)


# --- callouts ---------------------------------------------------------------


@app.get("/api/callouts")
def list_callouts(limit: int = 100, db: Session = Depends(get_db)) -> list[dict]:
    rows = db.scalars(select(Callout).order_by(Callout.id.desc()).limit(min(limit, 500))).all()
    agency = get_agency(db)
    return [views.callout_summary(db, agency, c) for c in rows]


@app.get("/api/callouts/{callout_id}")
def get_callout(callout_id: int, db: Session = Depends(get_db)) -> dict:
    c = db.get(Callout, callout_id)
    if c is None:
        raise HTTPException(404, "no such callout")
    return views.callout_detail(db, get_agency(db), c)


class AssignBody(BaseModel):
    caregiver_id: int
    override_reason: str = ""


class NoteBody(BaseModel):
    note: str = ""


class CounterBody(BaseModel):
    offer_id: int


@app.post("/api/callouts/{callout_id}/approve")
def approve(callout_id: int, db: Session = Depends(get_db)) -> dict:
    return _act(db, scheduler.approve, callout_id)


@app.post("/api/callouts/{callout_id}/reject")
def reject(callout_id: int, body: NoteBody, db: Session = Depends(get_db)) -> dict:
    return _act(db, scheduler.reject, callout_id, note=body.note)


@app.post("/api/callouts/{callout_id}/assign")
def assign(callout_id: int, body: AssignBody, db: Session = Depends(get_db)) -> dict:
    return _act(
        db, scheduler.assign, callout_id, body.caregiver_id, override_reason=body.override_reason
    )


@app.post("/api/callouts/{callout_id}/accept-counter")
def accept_counter(callout_id: int, body: CounterBody, db: Session = Depends(get_db)) -> dict:
    return _act(db, scheduler.accept_counter, callout_id, body.offer_id)


@app.post("/api/callouts/{callout_id}/cancel")
def cancel(callout_id: int, body: NoteBody, db: Session = Depends(get_db)) -> dict:
    return _act(db, scheduler.cancel, callout_id, note=body.note)


@app.post("/api/callouts/{callout_id}/resume")
def resume(callout_id: int, db: Session = Depends(get_db)) -> dict:
    return _act(db, scheduler.resume, callout_id)


@app.get("/api/approvals")
def approvals(db: Session = Depends(get_db)) -> list[dict]:
    rows = db.scalars(
        select(Callout)
        .where(Callout.state.in_(["pending_approval", "escalated"]))
        .order_by(Callout.id.desc())
    ).all()
    agency = get_agency(db)
    return [views.callout_summary(db, agency, c) for c in rows]


@app.get("/api/audit")
def audit_log(
    limit: int = 200, callout_id: int | None = None, db: Session = Depends(get_db)
) -> list[dict]:
    q = select(AuditEvent).order_by(AuditEvent.id.desc()).limit(min(limit, 1000))
    if callout_id is not None:
        q = q.where(AuditEvent.callout_id == callout_id)
    return [views.audit_event(e) for e in db.scalars(q)]


@app.get("/api/metrics")
def metrics(db: Session = Depends(get_db)) -> dict:
    return compute_metrics(db)


# --- phone simulator ----------------------------------------------------------


@app.get("/api/caregivers")
def caregivers(db: Session = Depends(get_db)) -> list[dict]:
    return views.caregiver_list(db)


@app.get("/api/caregivers/{caregiver_id}/messages")
def caregiver_messages(caregiver_id: int, db: Session = Depends(get_db)) -> list[dict]:
    rows = db.scalars(
        select(Message).where(Message.caregiver_id == caregiver_id).order_by(Message.id)
    ).all()
    return [views.message(m) for m in rows]


class ReplyBody(BaseModel):
    text: str = Field(min_length=1, max_length=500)


@app.post("/api/caregivers/{caregiver_id}/reply")
def reply(caregiver_id: int, body: ReplyBody, db: Session = Depends(get_db)) -> dict:
    if db.get(Caregiver, caregiver_id) is None:
        raise HTTPException(404, "no such caregiver")
    now = clock.sim_now(db)
    result = process_inbound(db, caregiver_id, body.text, now, get_provider(db))
    return {"intents": result.intents, "actions": result.actions, "clarify": result.clarify}


@app.get("/api/scheduler/messages")
def scheduler_messages(db: Session = Depends(get_db)) -> list[dict]:
    agency = get_agency(db)
    rows = db.scalars(
        select(Message).where(Message.phone == agency.oncall_phone).order_by(Message.id)
    ).all()
    return [views.message(m) for m in rows]


# --- demo controls --------------------------------------------------------------


_last_reset = {"at": 0.0}
RESET_COOLDOWN_SECONDS = 20


def _reset_cooldown() -> None:
    """Resets wipe shared data, so allow at most one every few seconds across all visitors."""
    now = time.monotonic()
    if now - _last_reset["at"] < RESET_COOLDOWN_SECONDS:
        raise HTTPException(429, "Someone just reset the demo. Try again in a few seconds.")
    _last_reset["at"] = now


@app.post("/api/demo/random-callout")
def random_callout(db: Session = Depends(get_db)) -> dict:
    out = demo.trigger_random_callout(db)
    db.commit()
    return out


@app.post("/api/demo/guided")
def guided(db: Session = Depends(get_db)) -> dict:
    _reset_cooldown()
    out = demo.start_guided_demo(db)
    db.commit()
    return out


@app.post("/api/demo/reset")
def reset(db: Session = Depends(get_db)) -> dict:
    _reset_cooldown()
    demo.reset_demo(db)
    db.commit()
    return {"ok": True}


@app.post("/api/admin/reset", dependencies=[Depends(require_admin)])
def admin_reset(db: Session = Depends(get_db)) -> dict:
    """Called by the nightly scheduled job."""
    demo.reset_demo(db)
    db.commit()
    log.info("nightly reset done")
    return {"ok": True}


# --- optional WhatsApp sandbox ----------------------------------------------------


@app.post("/api/twilio/whatsapp")
async def whatsapp_inbound(
    request: Request,
    From: str = Form(...),  # noqa: N803 - Twilio's field names
    Body: str = Form(...),  # noqa: N803
    x_twilio_signature: str = Header(default=""),
) -> Response:
    if not settings.twilio_enabled:
        raise HTTPException(404, "WhatsApp is not enabled")
    form = {k: str(v) for k, v in (await request.form()).items()}
    url = (settings.public_base_url or str(request.base_url)).rstrip("/") + request.url.path
    if not valid_signature(url, form, x_twilio_signature):
        raise HTTPException(403, "bad signature")
    if From != settings.demo_whatsapp_to:
        raise HTTPException(403, "unknown sender")
    with request.app.state.sessionmaker() as db:
        now = clock.sim_now(db)
        process_inbound(
            db,
            settings.demo_whatsapp_caregiver_id,
            Body[:500],
            now,
            get_provider(db),
            channel="whatsapp",
        )
    # Replies go out through the REST API, so answer Twilio with an empty TwiML document.
    return Response("<Response></Response>", media_type="application/xml")

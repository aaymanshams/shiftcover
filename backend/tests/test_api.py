import json
from datetime import timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from shiftcover.agent.runner import process_due_jobs
from shiftcover.api import main
from shiftcover.api.ratelimit import RateLimitMiddleware
from shiftcover.clock import sim_now
from shiftcover.llm.mock_provider import MockProvider
from shiftcover.models import Agency, Callout, Client

pytestmark = pytest.mark.db


@pytest.fixture
def client(seeded):
    main.app.state.sessionmaker = seeded
    main.app.state.testing = True
    main._last_reset["at"] = 0.0
    with TestClient(main.app) as c:
        yield c


def drive(make_session, minutes: float, step: float = 0.5) -> None:
    """Run due jobs while stepping simulated time forward from the DB clock."""
    with make_session() as s:
        start = sim_now(s)
    t = 0.0
    while t <= minutes:
        now = start + timedelta(minutes=t)
        process_due_jobs(make_session, lambda s, now=now: now, lambda s: MockProvider())
        t += step


def test_health_and_state(client):
    assert client.get("/api/health").json() == {"status": "ok"}
    state = client.get("/api/state").json()
    assert state["agency"]["timezone"] == "America/Chicago"
    assert state["llm"]["provider"] == "mock"


def test_guided_demo_plays_the_full_story(client, seeded):
    out = client.post("/api/demo/guided").json()
    assert out["ok"], out
    drive(seeded, 13)
    callouts = client.get("/api/callouts").json()
    assert len(callouts) == 1
    detail = client.get(f"/api/callouts/{callouts[0]['id']}").json()
    statuses = [o["status"] for o in detail["offers_list"]]
    assert statuses[:3] == ["declined", "declined", "superseded"]  # the counter lost to a yes
    assert "accepted" in statuses
    assert detail["state"] == "filled"
    kinds = [a["kind"] for a in detail["audit"]]
    assert "counter_offer" in kinds and kinds.count("wave_sent") == 2
    with seeded() as s:
        assert sim_now(s) is not None


def test_detail_never_exposes_address_or_care_notes(client, seeded):
    client.post("/api/demo/random-callout")
    drive(seeded, 1)
    detail = client.get(f"/api/callouts/{client.get('/api/callouts').json()[0]['id']}").json()
    blob = json.dumps(detail)
    with seeded() as s:
        for c in s.scalars(select(Client)):
            assert c.address not in blob
            assert c.care_notes not in blob


def test_reply_without_offer(client):
    r = client.post("/api/caregivers/5/reply", json={"text": "yes"}).json()
    assert r["actions"] == ["no_open_offer"]
    thread = client.get("/api/caregivers/5/messages").json()
    assert [m["direction"] for m in thread] == ["in", "out"]


def test_assign_failing_constraints_returns_409_with_reasons(client, seeded):
    client.post("/api/demo/random-callout")
    drive(seeded, 1)
    with seeded() as s:
        callout = s.scalar(select(Callout))
        original = callout.original_caregiver_id
    r = client.post(f"/api/callouts/{callout.id}/assign", json={"caregiver_id": original})
    assert r.status_code == 409
    assert any(f["code"] == "original_caregiver" for f in r.json()["detail"]["failures"])


def test_settings_and_metrics(client):
    r = client.put("/api/settings", json={"auto_assign": False}).json()
    assert r["auto_assign"] is False
    m = client.get("/api/metrics").json()
    assert m["callouts"] == 0 and m["fill_rate"] is None


def test_admin_reset_needs_token(client):
    assert client.post("/api/admin/reset").status_code == 401
    ok = client.post("/api/admin/reset", headers={"x-admin-token": main.settings.admin_token})
    assert ok.status_code == 200


def test_reset_cooldown(client):
    assert client.post("/api/demo/reset").status_code == 200
    assert client.post("/api/demo/reset").status_code == 429


def test_whatsapp_webhook_off_by_default(client):
    r = client.post("/api/twilio/whatsapp", data={"From": "whatsapp:+1", "Body": "yes"})
    assert r.status_code == 404


def test_rate_limit_middleware():
    app = FastAPI()
    app.add_middleware(RateLimitMiddleware, per_minute=3)

    @app.post("/x")
    def x() -> dict:
        return {}

    with TestClient(app) as c:
        codes = [c.post("/x").status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]


def test_personas_toggle_is_audited(client, seeded):
    client.put("/api/settings", json={"personas_enabled": False})
    with seeded() as s:
        assert s.scalar(select(Agency)).personas_enabled is False
    audit = client.get("/api/audit").json()
    assert audit[0]["kind"] == "settings_changed"

"""Actions a human scheduler takes from the dashboard. Same locks and checks as the agent."""

from dataclasses import replace

from ..matching import check_all
from ..models import Caregiver, Offer
from ..profiles import caregiver_profiles, policy_for, shift_request
from .jobs import cancel_jobs, schedule
from .service import (
    Ctx,
    _lock_caregiver,
    _withdraw_offers,
    advance_outreach,
    fill,
    get_agency,
    latest_offer,
    lock_callout,
    say,
    when,
)
from .state import ACTIVE, State, audit, transition


class ActionError(Exception):
    def __init__(self, message: str, failures: list[dict] | None = None):
        super().__init__(message)
        self.failures = failures or []


def _failures(c: Ctx, callout, cg_id: int, start=None) -> list[dict]:
    agency = get_agency(c.session)
    shift = callout.shift
    req = shift_request(shift, callout.original_caregiver_id)
    if start is not None:
        req = replace(req, start=start)
    prof = caregiver_profiles(c.session, agency.id, req.start, req.end, c.now, [cg_id])[0]
    return [{"code": f.code, "detail": f.detail} for f in check_all(prof, req, policy_for(agency))]


def approve(c: Ctx, callout_id: int, by: str = "scheduler") -> None:
    callout = lock_callout(c.session, callout_id)
    if callout.state != State.PENDING_APPROVAL.value or callout.pending_caregiver_id is None:
        raise ActionError("Nothing is waiting for approval on this callout")
    cg = _lock_caregiver(c.session, callout.pending_caregiver_id)
    failures = _failures(c, callout, cg.id)
    if failures:
        raise ActionError("Caregiver no longer passes the hard constraints", failures)
    audit(c.session, c.now, "approved", f"{by} approved {cg.name}", callout.id, caregiver_id=cg.id)
    fill(c, callout, cg, resolved_by="human")


def reject(c: Ctx, callout_id: int, by: str = "scheduler", note: str = "") -> None:
    callout = lock_callout(c.session, callout_id)
    if callout.state != State.PENDING_APPROVAL.value or callout.pending_caregiver_id is None:
        raise ActionError("Nothing is waiting for approval on this callout")
    agency = get_agency(c.session)
    cg = c.session.get(Caregiver, callout.pending_caregiver_id)
    assert cg is not None
    offer = latest_offer(c.session, callout.id, cg.id)
    if offer is not None:
        offer.status = "withdrawn"
    callout.pending_caregiver_id = None
    say(
        c,
        cg,
        "no_longer_needed",
        callout.id,
        when=when(agency, callout.shift, cg.preferred_language),
    )
    transition(c.session, callout, State.OUTREACH, c.now, f"{by} rejected {cg.name}: {note}")
    advance_outreach(c, callout, "timeout")


def assign(
    c: Ctx, callout_id: int, caregiver_id: int, by: str = "scheduler", override_reason: str = ""
) -> None:
    callout = lock_callout(c.session, callout_id)
    if State(callout.state) not in ACTIVE:
        raise ActionError(f"Callout is {callout.state}")
    cg = _lock_caregiver(c.session, caregiver_id)
    failures = _failures(c, callout, cg.id)
    if failures and not override_reason.strip():
        raise ActionError("Caregiver fails hard constraints; give a reason to override", failures)
    audit(
        c.session,
        c.now,
        "manual_assign",
        f"{by} assigned {cg.name}" + (f" overriding rules: {override_reason}" if failures else ""),
        callout.id,
        caregiver_id=cg.id,
        overridden=failures,
    )
    fill(c, callout, cg, resolved_by="human")


def accept_counter(c: Ctx, callout_id: int, offer_id: int, by: str = "scheduler") -> None:
    callout = lock_callout(c.session, callout_id)
    if State(callout.state) not in ACTIVE:
        raise ActionError(f"Callout is {callout.state}")
    offer = c.session.get(Offer, offer_id)
    if offer is None or offer.callout_id != callout.id or offer.status != "counter":
        raise ActionError("That counter-offer is not open")
    cg = _lock_caregiver(c.session, offer.caregiver_id)
    failures = _failures(c, callout, cg.id, start=offer.counter_start)
    if failures:
        raise ActionError("Caregiver no longer passes the hard constraints", failures)
    audit(
        c.session,
        c.now,
        "counter_accepted",
        f"{by} accepted {cg.name}'s later start",
        callout.id,
        caregiver_id=cg.id,
        counter_start=str(offer.counter_start),
    )
    fill(c, callout, cg, resolved_by="human", counter_offer=offer)


def cancel(c: Ctx, callout_id: int, by: str = "scheduler", note: str = "") -> None:
    """E.g. the family will cover the visit themselves."""
    callout = lock_callout(c.session, callout_id)
    if State(callout.state) not in ACTIVE:
        raise ActionError(f"Callout is {callout.state}")
    agency = get_agency(c.session)
    _withdraw_offers(c, callout, agency)
    callout.shift.status = "cancelled"
    callout.resolved_by = "human"
    transition(c.session, callout, State.CANCELLED, c.now, f"{by} cancelled the visit: {note}")
    cancel_jobs(c.session, callout.id)


def resume(c: Ctx, callout_id: int, by: str = "scheduler") -> None:
    """Let the agent keep contacting caregivers after an escalation (e.g. for a VIP client).
    Any acceptance on a VIP shift still comes back for approval."""
    callout = lock_callout(c.session, callout_id)
    if callout.state != State.ESCALATED.value:
        raise ActionError("Only escalated callouts can resume outreach")
    transition(c.session, callout, State.OUTREACH, c.now, f"{by} resumed outreach")
    if c.now < callout.deadline_at:
        schedule(c.session, "deadline", callout.deadline_at, callout.id)
    advance_outreach(c, callout, "timeout")


__all__ = ["ActionError", "accept_counter", "approve", "assign", "cancel", "reject", "resume"]

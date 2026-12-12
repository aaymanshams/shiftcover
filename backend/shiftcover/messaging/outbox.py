"""Outgoing messages.

Agent code decides *what* to say inside the database transaction and appends an Outgoing to an
Effects list. After the transaction commits (and any row locks are released), dispatch() turns
each one into text (LLM draft checked by the safety filter, or the template) and stores it.
Keeping LLM wording calls outside the transaction means a slow API call never holds a lock.
"""

from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..agent.state import audit
from ..llm.anthropic_provider import LlmError
from ..llm.client import LlmProvider, record_usage
from ..llm.types import ComposeRequest
from ..models import Caregiver, Client, Message
from .safety import SafetyContext, check_outbound
from .templates import render
from .twilio import maybe_send_whatsapp

# Message kinds worth an LLM draft. Short acknowledgements use templates.
LLM_KINDS = {"offer", "confirm_assignment", "family_filled", "thank_original"}


@dataclass
class Outgoing:
    party: str  # caregiver | family | scheduler
    phone: str
    kind: str
    language: str
    facts: dict[str, str]
    callout_id: int | None = None
    caregiver_id: int | None = None
    client_id: int | None = None
    allowed_names: set[str] = field(default_factory=set)
    allowed_phones: set[str] = field(default_factory=set)


@dataclass
class Effects:
    outgoing: list[Outgoing] = field(default_factory=list)

    def add(self, out: Outgoing) -> None:
        self.outgoing.append(out)


def known_names(session: Session) -> set[str]:
    names: set[str] = set()
    rows = list(session.execute(select(Caregiver.name))) + list(
        session.execute(select(Client.name))
    )
    rows += list(session.execute(select(Client.family_contact_name)))
    for (full,) in rows:
        names.add(full)
        names.update(full.split())
    return names


def dispatch(session: Session, fx: Effects, llm: LlmProvider, now: datetime) -> list[Message]:
    if not fx.outgoing:
        return []
    names = known_names(session)
    drafts: dict[tuple, str] = {}
    sent = []
    for out in fx.outgoing:
        text = render(out.kind, out.language, out.facts)
        source = "template"
        safety = SafetyContext(
            allowed_names=out.allowed_names,
            known_names=set() if out.party == "scheduler" else names,
            allowed_phones=out.allowed_phones,
        )
        if out.kind in LLM_KINDS and llm.name != "mock":
            draft = _llm_draft(session, llm, out, text, drafts, now)
            if draft is not None:
                problems = check_outbound(draft, safety)
                if problems:
                    audit(
                        session,
                        now,
                        "safety_block",
                        "LLM draft failed the outbound check; sent the template instead",
                        out.callout_id,
                        message_kind=out.kind,
                        problems=problems,
                    )
                else:
                    text, source = draft, "llm"
        problems = check_outbound(text, safety)
        if problems:  # should never happen for templates; logged so a test can catch it
            audit(
                session,
                now,
                "safety_warning",
                "template failed outbound check",
                out.callout_id,
                message_kind=out.kind,
                problems=problems,
            )
        msg = Message(
            sim_time=now,
            direction="out",
            party=out.party,
            caregiver_id=out.caregiver_id,
            client_id=out.client_id,
            phone=out.phone,
            body=text,
            callout_id=out.callout_id,
            meta={"kind": out.kind, "source": source},
        )
        session.add(msg)
        if (
            out.party == "caregiver"
            and out.caregiver_id is not None
            and maybe_send_whatsapp(out.caregiver_id, text)
        ):
            msg.channel = "whatsapp"
        sent.append(msg)
    session.flush()
    return sent


def _llm_draft(
    session: Session,
    llm: LlmProvider,
    out: Outgoing,
    template_text: str,
    cache: dict[tuple, str],
    now: datetime,
) -> str | None:
    # One draft per wave and language: the greeting with the first name is added by code, so
    # three offers in a wave cost one LLM call, not three.
    facts = {k: v for k, v in out.facts.items() if k != "first_name"}
    key = (out.kind, out.language, tuple(sorted(facts.items())))
    if key not in cache:
        req = ComposeRequest(
            kind=out.kind,
            language=out.language,
            facts=facts,
            fallback_text=render(out.kind, out.language, {**out.facts, "first_name": "there"}),
        )
        try:
            body, usage = llm.compose(req)
            record_usage(session, usage, out.callout_id)
        except LlmError as exc:
            if exc.usage:
                record_usage(session, exc.usage, out.callout_id)
            audit(session, now, "llm_error", str(exc), out.callout_id, message_kind=out.kind)
            return None
        cache[key] = body
    body = cache[key]
    first = out.facts.get("first_name")
    if first and out.party == "caregiver":
        greeting = "Hola" if out.language == "es" else "Hi"
        return f"{greeting} {first}, {_strip_greeting(body)}"
    return body


def _strip_greeting(body: str) -> str:
    for prefix in ("Hi there, ", "Hi there! ", "Hola, ", "Hola! ", "Hi, ", "Hello, "):
        if body.startswith(prefix):
            return body[len(prefix) :]
    return body

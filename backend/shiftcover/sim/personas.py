"""Simulated caregivers that reply to offers on their own, for the demo and the evals.

Each persona decides whether to reply, how long it takes, and what it says. Replies are plain
text and go through the same parser as a human's reply would.
"""

import random
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

ACCEPT_EN = [
    "yes I can take it",
    "Yes!",
    "sure, I'll do it",
    "ok I can cover that",
    "yep count me in",
]
DECLINE_EN = [
    "sorry can't today",
    "no, I have another client then",
    "can't, sorry",
    "not today, my kid is home sick",
    "No sorry",
]
ACCEPT_ES = ["si, lo tomo", "claro que si", "si puedo", "Sí, yo lo cubro"]
DECLINE_ES = ["no puedo, lo siento", "hoy no puedo", "lo siento, estoy con otro cliente"]


@dataclass(frozen=True)
class Persona:
    reply_prob: float
    delay_minutes: tuple[int, int]
    accept_floor: float = 0.0  # minimum acceptance probability
    accept_cap: float = 1.0
    counters: bool = False
    spanish: bool = False


PERSONAS = {
    "fast_responder": Persona(0.95, (1, 4), accept_floor=0.5),
    "typical": Persona(0.8, (3, 20)),
    "never_replies": Persona(0.0, (0, 0)),
    "spanish_speaker": Persona(0.85, (2, 15), spanish=True),
    "counter_offer": Persona(0.9, (2, 10), counters=True),
    "slow_decliner": Persona(0.9, (20, 45), accept_cap=0.15),
}


@dataclass(frozen=True)
class PlannedReply:
    delay: timedelta
    text: str


def plan_reply(
    persona_name: str,
    acceptance_rate: float,
    shift_start: datetime,
    tz_name: str,
    seed: str,
) -> PlannedReply | None:
    persona = PERSONAS.get(persona_name, PERSONAS["typical"])
    rng = random.Random(seed)
    if rng.random() >= persona.reply_prob:
        return None
    delay = timedelta(minutes=rng.randint(*persona.delay_minutes))
    p_accept = min(persona.accept_cap, max(persona.accept_floor, acceptance_rate))

    if persona.counters:
        start = shift_start.astimezone(ZoneInfo(tz_name))
        later = start + timedelta(hours=1)
        t = later.strftime("%-I") if later.minute == 0 else later.strftime("%-I:%M")
        s = start.strftime("%-I") if start.minute == 0 else start.strftime("%-I:%M")
        text = rng.choice([f"I can do {t} instead of {s}", f"can't at {s} but could start at {t}"])
        return PlannedReply(delay, text)

    accepts = rng.random() < p_accept
    if persona.spanish:
        pool = ACCEPT_ES if accepts else DECLINE_ES
    else:
        pool = ACCEPT_EN if accepts else DECLINE_EN
    return PlannedReply(delay, rng.choice(pool))


CALLOUT_TEXTS_EN = [
    "sick, can't make my {t} shift",
    "Hi, I woke up with a fever. Can't come in for my {t} today, sorry",
    "my car broke down, can't make it to my {t} shift",
    "family emergency, I can't work my {t} shift",
    "throwing up all night, need to call out of my {t}",
]
CALLOUT_TEXTS_ES = [
    "no puedo ir a mi turno de las {t}, estoy enferma",
    "tengo una emergencia familiar, no voy a poder ir a las {t}",
]


def callout_text(language: str, start_local: datetime, rng: random.Random) -> str:
    if language == "es":
        return rng.choice(CALLOUT_TEXTS_ES).format(t=start_local.strftime("%-I"))
    return rng.choice(CALLOUT_TEXTS_EN).format(t=start_local.strftime("%-I %p"))

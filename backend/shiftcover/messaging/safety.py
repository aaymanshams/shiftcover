"""Checks every outbound SMS before it is sent.

SMS is not a private channel: phones get shared, lock screens show previews. So outbound texts
must not carry health details, street addresses, or anyone's name or number except the ones the
message is meant to contain. If an LLM-written draft fails, the composer sends the template.
"""

import re
from dataclasses import dataclass, field

MEDICAL_TERMS = [
    "dementia",
    "alzheimer",
    "parkinson",
    "diabet",
    "insulin",
    "oxygen",
    "stroke",
    "chf",
    "copd",
    "heart failure",
    "medication",
    "meds",
    "catheter",
    "wound",
    "hospice",
    "fall risk",
    "hoyer",
    "lift",
    "transfer",
    "incontinen",
    "seizure",
    "cancer",
    "chemo",
    "dialysis",
    "sundown",
    "cognitive",
    "hip replacement",
    "walker",
    "diagnos",
    "demencia",
    "medicamento",
]

ADDRESS = re.compile(
    r"\b\d{2,5}\s+(?:[NSEW]\.?\s+)?[A-Za-z]+(?:\s+[A-Za-z]+)?\s+"
    r"(?:st|street|ave|avenue|rd|road|ln|lane|dr|drive|ct|court|pl|place|row|blvd|way)\b",
    re.IGNORECASE,
)
PHONE = re.compile(r"\+?\d[\d\-\s().]{8,}\d")
MAX_LENGTH = 480


@dataclass
class SafetyContext:
    allowed_names: set[str] = field(default_factory=set)  # e.g. recipient first name
    known_names: set[str] = field(default_factory=set)  # every person in the agency
    allowed_phones: set[str] = field(default_factory=set)


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s)


def check_outbound(text: str, ctx: SafetyContext) -> list[str]:
    problems = []
    lower = text.lower()
    for term in MEDICAL_TERMS:
        if re.search(r"\b" + re.escape(term), lower):
            problems.append(f"medical term: {term}")
    if ADDRESS.search(text):
        problems.append("street address")
    allowed_digits = {_digits(p)[-10:] for p in ctx.allowed_phones}
    for m in PHONE.finditer(text):
        if _digits(m.group())[-10:] not in allowed_digits:
            problems.append("phone number")
    allowed_lower = {n.lower() for n in ctx.allowed_names}
    for name in ctx.known_names:
        n = name.lower()
        if n in allowed_lower or len(n) < 3:
            continue
        if re.search(r"\b" + re.escape(n) + r"\b", lower):
            problems.append(f"name not allowed: {name}")
    if len(text) > MAX_LENGTH:
        problems.append("too long")
    if not text.strip():
        problems.append("empty")
    return problems

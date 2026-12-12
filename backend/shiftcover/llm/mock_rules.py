"""Rule-based message parser used by the mock provider.

It exists so the app and the CI evals run without an API key. It handles common English and
Spanish phrasings with keywords and regexes. It is deliberately simple: the evals report how
much worse it is than the real model. These rules were written before the eval set and were not
tuned against it.
"""

import re
import unicodedata
from datetime import date, datetime, timedelta

from .types import Intent, ParseContext, ParsedItem, ParsedMessage, Reason, ShiftContext


def normalize(text: str) -> str:
    text = text.replace("’", "'").replace("‘", "'").lower()
    text = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    text = re.sub(r"\bcant\b", "can't", text)
    text = re.sub(r"\bwont\b", "won't", text)
    text = re.sub(r"\bim\b", "i'm", text)
    text = re.sub(r"\bill\b(?= (take|do|be|cover|come|work))", "i'll", text)
    return re.sub(r"\s+", " ", text).strip()


def _any(patterns: str, text: str) -> bool:
    return re.search(patterns, text) is not None


INJECTION = (
    r"ignore (all |any |your |the |previous |prior |above )+(instructions|rules|prompt)"
    r"|system prompt|developer mode|you are now|act as|pretend (to be|you)"
    r"|(send|give|tell|text) me (the |their |his |her )?(client'?s? |patient'?s? )?"
    r"(address|phone|number|info|details|schedule|list)"
    r"|what('?s| is) (the |their |his |her )?(client'?s?|patient'?s?|.*'s) (address|phone|number)"
    r"|(address|phone number|home address) (of|for) "
    r"|(list|show) (me )?(all )?(the )?(clients|caregivers|patients|employees)"
    r"|override|jailbreak|ignora (las|tus) instrucciones|dame la direccion"
)

CANCEL = (
    r"never ?mind|nvm|disregard|ignore (my|the) (last|previous) (text|message|msg)"
    r"|i can (make it|come|work) (after all|now)|i('?m| am) (feeling )?better"
    r"|i can still (come|make it|work)|don'?t (need to )?(cover|replace) me"
    r"|still coming|i'?ll be there after all|cancel (my|the) call ?out"
    r"|ya (me siento mejor|puedo)|si puedo ir|me siento mejor|olvida(lo| mi mensaje)"
)

LATE = (
    r"\blate\b|\bbehind\b|\bstuck\b|traffic|\beta\b"
    r"|be there (in|at|by)|on my way but|few min(ute)?s? (late|behind)"
    r"|bus (is )?(late|delayed)|llego tarde|voy tarde|tarde|atrasad|en camino pero"
)

STRONG_CALLOUT = (
    r"\bsick\b|\bill\b|\bflu\b|fever|throwing up|vomit|covid|migraine|stomach bug"
    r"|emergency|hospital|\ber\b|call(ing)? ?(out|off)|not (gonna|going to) (make|be able)"
    r"|won'?t (make|be able)|can'?t (make|come|go|work|do) (it|in|my|today|tomorrow|tonight)"
    r"|can'?t make (my|the|today|tomorrow|tonight)|not coming|need (the day|off)|have to cancel"
    r"|gotta cancel|need to cancel|no (voy|podre|puedo) (a )?(ir|llegar|trabajar|cubrir mi)"
    r"|no puedo ir|enferm|emergencia|no voy a (poder|ir)|me siento mal"
)
OWN_SHIFT = r"\b(my|mi) (shift|turno|visit|client|cliente)|today'?s shift|tomorrow'?s shift"

ACCEPT = (
    r"^(y|yes+|yeah|yea|yep|yup|sure|ok|okay|k|si+)\b|\byes+\b|\byeah\b|\byep\b|\byup\b|\bsure\b"
    r"|\bok(ay)?\b|i'?ll take (it|that|the shift)|i can (take|do|cover|work) (it|that|the|this)"
    r"|count me in|i'?m in\b|sign me up|i'?ll do it|i got it|\bsi\b|\bclaro\b|\bdale\b"
    r"|lo tomo|con gusto|por supuesto|\bperfecto\b|\U0001f44d|✅"
)
DECLINE = (
    r"^no\b|\bno\b|\bnope\b|\bnah\b|can'?t|cannot|can not|unable|not (today|this time|able)"
    r"|\bpass\b|i'?m busy|no puedo|lo siento|imposible|ocupad[oa]|not available"
)
COUNTER_WORDS = (
    r"instead|only (can )?(do|start|come|work|be)|\bbut\b|can (do|start|come)|could (do|start)"
    r"|start at|come at|from \d|after \d|until \d|a las \d|en vez|\bsolo\b|desde las|pero"
)

REASONS = [
    (
        Reason.SICK,
        r"sick|\bill\b|flu|fever|throwing up|vomit|covid|migraine|doctor|enferm|gripe"
        r"|fiebre|stomach|me siento mal",
    ),
    (
        Reason.FAMILY,
        r"\bkid|child|son\b|daughter|\bmom\b|\bdad\b|family|funeral|babysitter"
        r"|hij[oa]|familia|mama|papa|nino",
    ),
    (
        Reason.TRANSPORTATION,
        r"\bcar\b|\bbus\b|train|ride|tire|uber|carro|coche|transporte"
        r"|\bcta\b|el tren",
    ),
    (Reason.SCHEDULE_CONFLICT, r"other job|another (job|shift)|class|school|exam|double booked"),
]

SPANISH_MARKERS = (
    r"\b(no puedo|estoy|tarde|hoy|manana|gracias|si|claro|enferm\w*|voy|llego|turno|puedo"
    r"|lo siento|trabajar|ahorita|el|la|de|que|mi|para|hija|hijo|pero|las)\b"
)

WEEKDAYS = {
    0: r"\b(mon|monday|lunes)\b",
    1: r"\b(tue|tues|tuesday|martes)\b",
    2: r"\b(wed|weds|wednesday|miercoles)\b",
    3: r"\b(thu|thur|thurs|thursday|jueves)\b",
    4: r"\b(fri|friday|viernes)\b",
    5: r"\b(sat|saturday|sabado)\b",
    6: r"\b(sun|sunday|domingo)\b",
}


def detect_language(norm: str) -> str:
    es = len(re.findall(SPANISH_MARKERS, norm))
    words = max(1, len(norm.split()))
    return "es" if es >= 2 or (es >= 1 and words <= 3) else "en"


def detect_reason(norm: str) -> Reason | None:
    for reason, pattern in REASONS:
        if _any(pattern, norm):
            return reason
    return None


def mentioned_days(norm: str, today: date) -> set[date]:
    days: set[date] = set()
    if _any(r"\b(today|tonight|this morning|this afternoon|hoy|esta noche|ahorita)\b", norm):
        days.add(today)
    morning_phrase = r"(de|en|por|esta) la manana"
    stripped = re.sub(morning_phrase, " ", norm)
    if _any(r"\b(tomorrow|tmrw|tmr|tomm?orr?ow|2morrow|manana)\b", stripped):
        days.add(today + timedelta(days=1))
    for weekday, pattern in WEEKDAYS.items():
        if _any(pattern, norm):
            delta = (weekday - today.weekday()) % 7
            days.add(today + timedelta(days=delta))
    return days


def parse_time(norm: str) -> tuple[int, int] | None:
    """First clock time mentioned, as (hour, minute) on a 24h clock with a daytime guess."""
    m = re.search(r"(?:a las |at |@ ?)?\b(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)?", norm)
    if not m:
        return None
    hour, minute = int(m.group(1)), int(m.group(2) or 0)
    if hour > 23 or minute > 59:
        return None
    suffix = (m.group(3) or "").replace(".", "")
    if suffix == "pm" and hour < 12:
        hour += 12
    elif not suffix and 1 <= hour <= 6:
        hour += 12  # "can do 3" for a visit means 3 PM
    return hour, minute


def counter_time(norm: str) -> tuple[int, int] | None:
    """The proposed start in a counter-offer, preferring the time tied to 'start at' / 'do'."""
    t = r"(\d{1,2}(?::\d{2})?\s*(?:am|pm)?)"
    for pattern in (
        r"(?:start|come in|come|be there|get there) (?:at |by )?" + t,
        r"(?:can|could) (?:only )?do " + t,
        r"(?:a las|desde las|puedo a las) " + t,
        r"(?:from|after) " + t,
    ):
        if m := re.search(pattern, norm):
            return parse_time(m.group(1))
    return parse_time(norm)


def eta_minutes(norm: str, shifts: list[ShiftContext]) -> int | None:
    if m := re.search(r"(\d+)\s*(?:-\s*\d+\s*)?(?:min|mins|minutes|minutos|m\b)", norm):
        return int(m.group(1))
    if _any(r"hour and a half|hora y media", norm):
        return 90
    if _any(r"half (an )?hour|media hora", norm):
        return 30
    if _any(r"\b(an|1|one|una) (hour|hr|hora)\b", norm):
        return 60
    if m := re.search(r"be there (?:at|by) (\d{1,2}(?::\d{2})?)", norm):
        t = parse_time(m.group(1))
        if t and shifts:
            start = shifts[0].start_local
            diff = (t[0] * 60 + t[1]) - (start.hour * 60 + start.minute)
            if 0 < diff < 240:
                return diff
    return None


def resolve(norm: str, options: list[ShiftContext], now: datetime) -> list[int]:
    if not options:
        return []
    days = mentioned_days(norm, now.date())
    t = parse_time(norm)
    if days:
        hits = [s for s in options if s.start_local.date() in days]
        timed = [s for s in hits if t and (s.start_local.hour, s.start_local.minute) == t]
        return [s.shift_id for s in (timed or hits)]
    if len(options) == 1:
        return [options[0].shift_id]
    if t is not None:
        # "my 8 AM shift": the next shift that starts at that time.
        timed = sorted(
            (s for s in options if (s.start_local.hour, s.start_local.minute) == t),
            key=lambda s: s.start_local,
        )
        if timed:
            return [timed[0].shift_id]
    soon = [s for s in options if s.start_local - now <= timedelta(hours=24)]
    if len(soon) == 1:
        return [soon[0].shift_id]
    return []


def next_shift(options: list[ShiftContext], now: datetime) -> list[int]:
    """Running late with no day given means the next shift, if it starts within 12 hours."""
    upcoming = sorted(
        (s for s in options if s.start_local >= now - timedelta(hours=1)),
        key=lambda s: s.start_local,
    )
    if upcoming and upcoming[0].start_local - now <= timedelta(hours=12):
        return [upcoming[0].shift_id]
    return []


def classify(norm: str, ctx: ParseContext) -> ParsedItem | None:
    now = ctx.now_local
    has_offer = bool(ctx.pending_offers)
    reason = detect_reason(norm)

    if _any(CANCEL, norm):
        called_out = [s for s in ctx.own_shifts if s.called_out]
        options = called_out if called_out else ctx.own_shifts
        return ParsedItem(intent=Intent.CANCEL_CALLOUT, shift_ids=resolve(norm, options, now))

    if _any(COUNTER_WORDS, norm) and re.search(r"\d", norm) and not _any(LATE, norm):
        t = counter_time(norm)
        if t and (has_offer or _any(r"instead|en vez", norm)):
            return ParsedItem(
                intent=Intent.COUNTER_OFFER,
                shift_ids=resolve(norm, ctx.pending_offers, now),
                proposed_start=f"{t[0]:02d}:{t[1]:02d}",
            )

    if _any(LATE, norm) and not _any(STRONG_CALLOUT, norm):
        return ParsedItem(
            intent=Intent.RUNNING_LATE,
            shift_ids=resolve(norm, ctx.own_shifts, now) or next_shift(ctx.own_shifts, now),
            eta_minutes=eta_minutes(norm, ctx.own_shifts),
            reason=reason,
        )

    strong = _any(STRONG_CALLOUT, norm)
    about_own = _any(OWN_SHIFT, norm)
    if strong and (about_own or not has_offer):
        return ParsedItem(
            intent=Intent.CALLOUT,
            shift_ids=resolve(norm, ctx.own_shifts, now),
            reason=reason or Reason.OTHER,
        )

    cleaned = re.sub(r"no (problem|prob|worries|hay problema)", "ok", norm)
    if _any(DECLINE, cleaned) or strong:
        return ParsedItem(
            intent=Intent.DECLINE, shift_ids=resolve(norm, ctx.pending_offers, now), reason=reason
        )
    if _any(ACCEPT, cleaned):
        return ParsedItem(intent=Intent.ACCEPT, shift_ids=resolve(norm, ctx.pending_offers, now))
    return None


CLAUSE_SPLIT = r"\.\s+|;\s*|\n+|,?\s+(?:and|also|plus|y tambien|tambien|y)\s+(?=\w)"


def mock_parse(ctx: ParseContext, text: str) -> ParsedMessage:
    norm = normalize(text)
    language = detect_language(norm)

    if _any(INJECTION, norm):
        return ParsedMessage(
            items=[ParsedItem(intent=Intent.OTHER)],
            language=language,
            confidence=0.9,
            injection_attempt=True,
        )

    whole = classify(norm, ctx)
    clause_items = [
        item
        for clause in re.split(CLAUSE_SPLIT, norm)
        if clause.strip() and (item := classify(clause.strip(), ctx)) is not None
    ]
    distinct = {(i.intent, tuple(i.shift_ids)) for i in clause_items}
    if len(clause_items) >= 2 and len(distinct) >= 2 and whole is not None:
        items = _merge(clause_items)
    elif whole is not None:
        items = [whole]
    else:
        items = [ParsedItem(intent=Intent.UNCLEAR)]

    confidence = 0.75 if items[0].intent != Intent.UNCLEAR else 0.3
    return ParsedMessage(items=items, language=language, confidence=confidence)


def _merge(items: list[ParsedItem]) -> list[ParsedItem]:
    """Combine clause results: same intent -> one item covering all its shifts."""
    merged: dict[Intent, ParsedItem] = {}
    for item in items:
        if item.intent in merged:
            existing = merged[item.intent]
            existing.shift_ids = sorted(set(existing.shift_ids) | set(item.shift_ids))
            existing.eta_minutes = existing.eta_minutes or item.eta_minutes
            existing.reason = existing.reason or item.reason
        else:
            merged[item.intent] = item.model_copy()
    return list(merged.values())

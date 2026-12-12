"""Human-readable shift labels in the agency's time zone."""

from datetime import datetime
from zoneinfo import ZoneInfo

ES_DAYS = ["lun", "mar", "mie", "jue", "vie", "sab", "dom"]
ES_MONTHS = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]


def _clock(dt: datetime) -> str:
    return dt.strftime("%-I:%M %p").replace(":00 ", " ")


def shift_label(start: datetime, end: datetime, tz_name: str, language: str = "en") -> str:
    tz = ZoneInfo(tz_name)
    s, e = start.astimezone(tz), end.astimezone(tz)
    if language == "es":
        day = f"{ES_DAYS[s.weekday()]} {s.day} {ES_MONTHS[s.month - 1]}"
        return f"{day}, {s:%H:%M}-{e:%H:%M}"
    return f"{s:%a %b %-d}, {_clock(s)}-{_clock(e)}"


def date_label(moment: datetime, tz_name: str, language: str = "en") -> str:
    d = moment.astimezone(ZoneInfo(tz_name))
    if language == "es":
        return f"{ES_DAYS[d.weekday()]} {d.day} {ES_MONTHS[d.month - 1]}"
    return f"{d:%a %b %-d}"


def time_label(moment: datetime, tz_name: str) -> str:
    return _clock(moment.astimezone(ZoneInfo(tz_name)))


def first_name(full: str) -> str:
    return full.split()[0]


def short_name(full: str) -> str:
    """'Maria Lopez' -> 'Maria L.'"""
    parts = full.split()
    return parts[0] if len(parts) == 1 else f"{parts[0]} {parts[-1][0]}."

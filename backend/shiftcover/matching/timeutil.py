"""Time helpers. All inputs are aware datetimes; durations are always computed in UTC.

Python compares and subtracts aware datetimes that share a tzinfo by wall-clock time, which is
wrong across a DST change. So: wall-clock values are used only for "what local time is it",
never for "how long is it".
"""

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo


def hours_between(start: datetime, end: datetime) -> float:
    return (end.astimezone(UTC) - start.astimezone(UTC)).total_seconds() / 3600


def overlap_hours(a_start: datetime, a_end: datetime, b_start: datetime, b_end: datetime) -> float:
    start = max(a_start.astimezone(UTC), b_start.astimezone(UTC))
    end = min(a_end.astimezone(UTC), b_end.astimezone(UTC))
    return max(0.0, (end - start).total_seconds() / 3600)


def local_midnight_utc(day: date, tz: ZoneInfo) -> datetime:
    """UTC instant of local midnight at the start of `day`."""
    return datetime.combine(day, time(0), tzinfo=tz).astimezone(UTC)


def local_segments(start: datetime, end: datetime, tz: ZoneInfo) -> list[tuple[date, int, int]]:
    """Split a shift into (local_date, start_minute, end_minute) pieces, one per local day.

    end_minute is 1440 when the piece runs to midnight. A 22:00-06:00 shift gives two pieces.
    """
    pieces: list[tuple[date, int, int]] = []
    cursor = start.astimezone(UTC)
    end_utc = end.astimezone(UTC)
    while cursor < end_utc:
        local = cursor.astimezone(tz)
        next_midnight = local_midnight_utc(local.date() + timedelta(days=1), tz)
        piece_end = min(end_utc, next_midnight)
        start_min = local.hour * 60 + local.minute
        if piece_end == next_midnight:
            end_min = 1440
        else:
            local_end = piece_end.astimezone(tz)
            end_min = local_end.hour * 60 + local_end.minute
        pieces.append((local.date(), start_min, end_min))
        cursor = piece_end
    return pieces


def week_start_utc(moment: datetime, tz: ZoneInfo) -> datetime:
    """UTC instant of Monday 00:00 local for the agency week containing `moment`."""
    local_day = moment.astimezone(tz).date()
    monday = local_day - timedelta(days=local_day.weekday())
    return local_midnight_utc(monday, tz)


def weeks_touched(start: datetime, end: datetime, tz: ZoneInfo) -> list[tuple[datetime, datetime]]:
    """(week_start_utc, week_end_utc) for every agency week the interval touches."""
    weeks = []
    ws = week_start_utc(start, tz)
    end_utc = end.astimezone(UTC)
    while ws < end_utc:
        monday_local = ws.astimezone(tz).date()
        we = local_midnight_utc(monday_local + timedelta(days=7), tz)
        weeks.append((ws, we))
        ws = we
    return weeks


def last_local_day(end: datetime, tz: ZoneInfo) -> date:
    """Local calendar date of the last moment of a shift (a shift ending at 00:00 ends the day before)."""
    return (end.astimezone(tz) - timedelta(microseconds=1)).date()

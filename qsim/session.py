"""Globex trading-day assignment from UTC event timestamps.

A trading day opens at 17:00 Central Time on the prior evening and
closes at 16:00 Central Time on the trading date. The daily break
from 16:00 to 16:45 Central Time sits inside the trading day, so
timestamps in the break belong to the closing trading day and the
next trading day starts at the 17:00 Central Time open.

Every timestamp boundary stays in UTC. The session open instant is
17:00 Central Time converted to UTC, which is 22:00 UTC in daylight
time and 23:00 UTC in standard time. Only the grouping of an event
into a trading day uses that converted boundary.
"""

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

CHICAGO = ZoneInfo("America/Chicago")
SESSION_OPEN_CT = time(17, 0)
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def _utc_datetime(timestamp_ns: int) -> datetime:
    seconds, rem_ns = divmod(int(timestamp_ns), 1_000_000_000)
    return datetime.fromtimestamp(seconds, tz=timezone.utc) + timedelta(
        microseconds=rem_ns // 1000
    )


def _ct_datetime(timestamp_ns: int) -> datetime:
    return _utc_datetime(timestamp_ns).astimezone(CHICAGO)


def session_open_utc_ns(ct_date: date) -> int:
    """UTC nanoseconds of the 17:00 Central Time open on a CT date."""
    local = datetime.combine(ct_date, SESSION_OPEN_CT, tzinfo=CHICAGO)
    delta = local.astimezone(timezone.utc) - _EPOCH
    return (
        (delta.days * 86400 + delta.seconds) * 1_000_000_000
        + delta.microseconds * 1000
    )


def trading_day(timestamp_ns: int) -> date | None:
    """Trading-day date for one UTC event timestamp in nanoseconds.

    Events at or after the 17:00 Central Time open belong to the
    next calendar date. All other events belong to their Central
    Time calendar date. Events in the 16:00 to 17:00 Central Time
    break therefore belong to the trading day that closed at 16:00.
    Sunday pre-open order entry has no trading-day partition.
    """
    ct_date = _ct_datetime(timestamp_ns).date()
    if int(timestamp_ns) >= session_open_utc_ns(ct_date):
        return ct_date + timedelta(days=1)
    return None if ct_date.weekday() == 6 else ct_date


def trading_day_key(timestamp_ns: int) -> int | None:
    """Trading day as a sortable YYYYMMDD integer key."""
    day = trading_day(timestamp_ns)
    return None if day is None else day.year * 10000 + day.month * 100 + day.day


def is_sunday_evening(timestamp_ns: int) -> bool:
    """True during the Sunday-evening opening segment of Monday.

    The segment starts at the Sunday 17:00 Central Time open and
    ends at Central Time midnight. The test uses the Central Time
    clock of the UTC timestamp, never the UTC date.
    """
    ct = _ct_datetime(timestamp_ns)
    return ct.weekday() == 6 and ct.time() >= SESSION_OPEN_CT


def crosses_weekend_gap(previous_ns: int, current_ns: int) -> bool:
    """True when replay jumps from Friday or earlier to Sunday or later.

    Sunday pre-open order entry already needs the weekly snapshot.
    Use the Central calendar so DST and UTC midnight do not split it.
    """
    current = _ct_datetime(current_ns).date()
    sunday = current - timedelta(days=(current.weekday() + 1) % 7)
    return _ct_datetime(previous_ns).date() <= sunday - timedelta(days=2)

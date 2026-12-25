from datetime import date, timedelta
from functools import lru_cache
import exchange_calendars as xc

def as_date(value):
    if isinstance(value, str):
        return date.fromisoformat(value)
    return value

@lru_cache(maxsize=32)
def sessions(start, end):
    start = as_date(start)
    end = as_date(end)

    if start > end:
        raise ValueError("Invalid date range")

    cal = xc.get_calendar(
        "XTAI",
        start=str(start - timedelta(days=40)),
        end=str(end + timedelta(days=40))
    )

    return tuple(
        day.date()
        for day in cal.sessions
        if start <= day.date() <= end
    )

def previous_session(day):
    day = as_date(day)
    span = 40

    while True:
        result = sessions(
            day - timedelta(days=span),
            day - timedelta(days=1)
        )
        if result:
            return result[-1]
        span *= 2

def next_session(day):
    day = as_date(day)
    span = 40

    while True:
        result = sessions(
            day + timedelta(days=1),
            day + timedelta(days=span)
        )
        if result:
            return result[0]
        span *= 2

def lookback(end, count):
    end = as_date(end)

    if count < 1:
        raise ValueError("Count must be positive")

    span = max(40, count * 2)

    while True:
        result = sessions(
            end - timedelta(days=span), end
        )
        if len(result) >= count:
            return result[-count:]
        span *= 2

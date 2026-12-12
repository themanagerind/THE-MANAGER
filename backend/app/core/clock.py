"""India Standard Time "today"/"now" — the app is India-only, and a
server running in UTC would otherwise treat 00:00–05:30 IST as the
previous day when checking dates a Resident picked."""
from datetime import date, datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30), "IST")


def now_ist() -> datetime:
    return datetime.now(IST)


def today_ist() -> date:
    return now_ist().date()

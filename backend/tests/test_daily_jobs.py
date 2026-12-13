"""scripts/daily_jobs.py — the once-a-day runner (user-requested: the
three periodic scripts existed but nothing in production ran them)."""
from datetime import datetime

import pytest

from app.core import clock
from scripts import daily_jobs

pytestmark = pytest.mark.asyncio


def test_next_run_is_today_if_still_ahead_else_tomorrow():
    morning = datetime(2026, 12, 13, 1, 0, tzinfo=clock.IST)
    assert daily_jobs.seconds_until("02:30", morning) == 90 * 60
    afternoon = datetime(2026, 12, 13, 15, 0, tzinfo=clock.IST)
    assert daily_jobs.seconds_until("02:30", afternoon) == (11.5 * 60) * 60
    exactly = datetime(2026, 12, 13, 2, 30, tzinfo=clock.IST)
    assert daily_jobs.seconds_until("02:30", exactly) == 24 * 3600


def test_bad_time_is_refused():
    with pytest.raises(ValueError):
        daily_jobs.seconds_until("25:00", datetime(2026, 12, 13, 1, 0, tzinfo=clock.IST))


async def test_one_failing_job_does_not_stop_the_others(monkeypatch):
    ran: list[str] = []

    async def ok_first():
        ran.append("first")

    async def broken():
        ran.append("broken")
        raise RuntimeError("database down")

    async def ok_last():
        ran.append("last")

    monkeypatch.setattr(daily_jobs, "JOBS", [("first", ok_first), ("broken", broken), ("last", ok_last)])
    assert await daily_jobs.run_all() == ["broken"]
    assert ran == ["first", "broken", "last"]


async def test_real_jobs_run_against_the_test_database(_engine, monkeypatch, tmp_path):
    """All three real jobs complete in one event loop (separate
    asyncio.run() calls per job would break the shared DB engine)."""
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from scripts import (
        cleanup_orphan_proofs,
        generate_overdue_notifications,
        purge_deleted_accounts,
    )

    sessions = async_sessionmaker(bind=_engine, expire_on_commit=False)
    for module in (cleanup_orphan_proofs, generate_overdue_notifications, purge_deleted_accounts):
        monkeypatch.setattr(module, "AsyncSessionLocal", sessions)
    monkeypatch.setattr(cleanup_orphan_proofs.settings, "upload_dir", str(tmp_path))
    assert await daily_jobs.run_all() == []

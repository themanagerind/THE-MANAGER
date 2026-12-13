"""
The app's once-a-day jobs, run together (user-requested: before this,
each one was a separate cron script that nothing in production ever
scheduled, so they never ran):

  1. overdue maintenance reminders   (scripts.generate_overdue_notifications)
  2. purge deleted accounts' personal data after the 120-day window the
     Privacy Policy promises        (scripts.purge_deleted_accounts)
  3. delete payment-proof photos no payment uses, older than 24 h
                                     (scripts.cleanup_orphan_proofs)

One event loop for all three (the database engine is bound to the loop
it first ran on, so three separate asyncio.run() calls in one process
would fail). A job that fails is reported and the others still run; the
exit code is 1 if any failed, so cron / ECS / EventBridge can alert.

Every job is safe to run twice in a day (reminders are once per bill,
purge and cleanup only act on what's still due), so a retried or
doubled run does no harm.

Job 3 reads the uploads folder, so run this where the backend's uploads
volume is mounted (same image, same volume / EFS mount).

Usage (from backend/, or the backend image):
    python -m scripts.daily_jobs          # run all jobs once, then exit
    python -m scripts.daily_jobs --loop   # stay running, run daily at DAILY_JOBS_AT (IST)

DAILY_JOBS_AT is "HH:MM" India time, default 02:30.
"""
import argparse
import asyncio
import logging
import os
import sys
import time
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta

from app.core import clock

logger = logging.getLogger("daily_jobs")


async def _overdue_reminders() -> None:
    from scripts.generate_overdue_notifications import _run

    await _run()


async def _purge_deleted_accounts() -> None:
    from scripts.purge_deleted_accounts import _run

    await _run()


async def _cleanup_orphan_proofs() -> None:
    from scripts.cleanup_orphan_proofs import _cleanup

    await _cleanup(min_age_hours=24.0, dry_run=False)


JOBS: list[tuple[str, Callable[[], Awaitable[None]]]] = [
    ("overdue reminders", _overdue_reminders),
    ("purge deleted accounts", _purge_deleted_accounts),
    ("clean up unused payment photos", _cleanup_orphan_proofs),
]


async def run_all() -> list[str]:
    """Runs every job; returns the names of the ones that failed."""
    failed: list[str] = []
    for name, job in JOBS:
        started = time.monotonic()
        try:
            await job()
        except Exception:  # one job's failure must not stop the others
            logger.exception("daily job FAILED: %s", name)
            failed.append(name)
        else:
            logger.info("daily job ok: %s (%.1fs)", name, time.monotonic() - started)
    return failed


def seconds_until(at: str, now: datetime) -> float:
    """Seconds from `now` (IST) until the next HH:MM IST — today if still
    ahead, otherwise tomorrow."""
    hour, minute = (int(part) for part in at.split(":"))
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return (target - now).total_seconds()


async def _loop(at: str) -> None:
    while True:
        wait = seconds_until(at, clock.now_ist())
        logger.info("next daily jobs run in %.0f min (at %s IST)", wait / 60, at)
        await asyncio.sleep(wait)
        failed = await run_all()
        if failed:
            logger.error("daily jobs finished with failures: %s", ", ".join(failed))


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the app's daily jobs.")
    parser.add_argument("--loop", action="store_true", help="stay running and repeat every day")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    at = os.environ.get("DAILY_JOBS_AT", "02:30")
    seconds_until(at, clock.now_ist())  # fail fast on a bad DAILY_JOBS_AT
    if args.loop:
        asyncio.run(_loop(at))
        return
    failed = asyncio.run(run_all())
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()

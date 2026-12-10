"""
DPDP Act, 2023 Right to Erasure — stage 2 of Delete Account
(user_service.delete_own_account). A self-deleted account is locked out
immediately, but its real PII is kept on record for
user_service.DELETION_RETENTION_DAYS (120 days by default — matches the
society's own record-keeping expectations under its governing
Co-operative Societies Act/bye-laws). This script anonymizes every
account whose retention window has now passed.

This is a periodic **ops task** (cron), not an API endpoint or in-app
scheduler — same reasoning as scripts/cleanup_orphan_proofs.py: there's
no background-job runner in this app to hang a periodic task off of.
Schedule it to run once daily, e.g.:

    0 3 * * * cd /path/to/backend && venv/bin/python -m scripts.purge_deleted_accounts

Usage:
    python -m scripts.purge_deleted_accounts
"""
import asyncio

from app.core.db import AsyncSessionLocal
from app.services import user_service


async def _run() -> None:
    async with AsyncSessionLocal() as db:
        purged_ids = await user_service.purge_overdue_deleted_accounts(db)
        print(f"{len(purged_ids)} deleted account(s) past their retention window, personal data now purged")
        for user_id in purged_ids:
            print(f"  - {user_id}")


def main() -> None:
    asyncio.run(_run())


if __name__ == "__main__":
    main()

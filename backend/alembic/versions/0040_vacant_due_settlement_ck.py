"""account_entries: CHECK constraints for the new VACANT_DUE_SETTLEMENT
source value and related_maintenance_due_id column

Revision ID: 0040_vacant_due_settlement_ck
Revises: 0039_vacant_due_settlement
Create Date: 2026-12-11

Split from 0039 — Postgres refuses to let a brand-new enum value be used,
even inside a CHECK constraint expression, within the same transaction
that added it (same reasoning as migrations 0033/0034's RAZORPAY split).
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0040_vacant_due_settlement_ck"
down_revision: Union[str, None] = "0039_vacant_due_settlement"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_constraint("ck_account_entries_amount_sign", "account_entries", type_="check")
    op.create_check_constraint(
        "ck_account_entries_amount_sign",
        "account_entries",
        "(source IN ('MANUAL','MAINTENANCE_PAYMENT','EXPENSE_BILL','VACANT_DUE_SETTLEMENT') "
        "AND amount > 0) OR source = 'ADJUSTMENT'",
    )

    op.drop_constraint("ck_account_entries_maintenance_payment_shape", "account_entries", type_="check")
    op.create_check_constraint(
        "ck_account_entries_maintenance_payment_shape",
        "account_entries",
        "source != 'MAINTENANCE_PAYMENT' OR "
        "(entry_type = 'INCOME' AND related_payment_id IS NOT NULL "
        "AND related_expense_bill_id IS NULL AND related_maintenance_due_id IS NULL)",
    )

    op.drop_constraint("ck_account_entries_expense_bill_shape", "account_entries", type_="check")
    op.create_check_constraint(
        "ck_account_entries_expense_bill_shape",
        "account_entries",
        "source != 'EXPENSE_BILL' OR "
        "(entry_type = 'EXPENSE' AND related_expense_bill_id IS NOT NULL "
        "AND related_payment_id IS NULL AND related_maintenance_due_id IS NULL)",
    )

    op.drop_constraint("ck_account_entries_manual_shape", "account_entries", type_="check")
    op.create_check_constraint(
        "ck_account_entries_manual_shape",
        "account_entries",
        "source != 'MANUAL' OR "
        "(related_payment_id IS NULL AND related_expense_bill_id IS NULL AND related_maintenance_due_id IS NULL)",
    )

    op.create_check_constraint(
        "ck_account_entries_vacant_due_settlement_shape",
        "account_entries",
        "source != 'VACANT_DUE_SETTLEMENT' OR "
        "(entry_type = 'INCOME' AND related_maintenance_due_id IS NOT NULL "
        "AND related_payment_id IS NULL AND related_expense_bill_id IS NULL)",
    )

    # ledger exactly-once (same reasoning as ux_account_entries_payment_once) —
    # the WHERE predicate names the new enum value, so this index must wait
    # for 0040 too, not join the column add in 0039.
    op.execute(
        "CREATE UNIQUE INDEX ux_account_entries_maintenance_due_once "
        "ON account_entries (related_maintenance_due_id) "
        "WHERE source = 'VACANT_DUE_SETTLEMENT'"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ux_account_entries_maintenance_due_once")

    op.drop_constraint("ck_account_entries_vacant_due_settlement_shape", "account_entries", type_="check")

    op.drop_constraint("ck_account_entries_manual_shape", "account_entries", type_="check")
    op.create_check_constraint(
        "ck_account_entries_manual_shape",
        "account_entries",
        "source != 'MANUAL' OR "
        "(related_payment_id IS NULL AND related_expense_bill_id IS NULL)",
    )

    op.drop_constraint("ck_account_entries_expense_bill_shape", "account_entries", type_="check")
    op.create_check_constraint(
        "ck_account_entries_expense_bill_shape",
        "account_entries",
        "source != 'EXPENSE_BILL' OR "
        "(entry_type = 'EXPENSE' AND related_expense_bill_id IS NOT NULL "
        "AND related_payment_id IS NULL)",
    )

    op.drop_constraint("ck_account_entries_maintenance_payment_shape", "account_entries", type_="check")
    op.create_check_constraint(
        "ck_account_entries_maintenance_payment_shape",
        "account_entries",
        "source != 'MAINTENANCE_PAYMENT' OR "
        "(entry_type = 'INCOME' AND related_payment_id IS NOT NULL "
        "AND related_expense_bill_id IS NULL)",
    )

    op.drop_constraint("ck_account_entries_amount_sign", "account_entries", type_="check")
    op.create_check_constraint(
        "ck_account_entries_amount_sign",
        "account_entries",
        "(source IN ('MANUAL','MAINTENANCE_PAYMENT','EXPENSE_BILL') "
        "AND amount > 0) OR source = 'ADJUSTMENT'",
    )

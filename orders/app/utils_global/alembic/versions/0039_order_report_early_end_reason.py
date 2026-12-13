"""replace late end reason with early end reason

Revision ID: 0039
Revises: 0038
Create Date: 2026-07-18
"""

from alembic import op


revision = "0039"
down_revision = "0038"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("ck_order_reports_late_end_reason", "order_reports", type_="check")
    op.alter_column("order_reports", "late_end_reason", new_column_name="early_end_reason")
    op.execute("UPDATE order_reports SET early_end_reason = NULL WHERE work_end_time >= TIME '19:50'")
    op.create_check_constraint(
        "ck_order_reports_early_end_reason",
        "order_reports",
        "work_end_time >= TIME '19:50' OR NULLIF(BTRIM(early_end_reason), '') IS NOT NULL",
    )


def downgrade() -> None:
    op.drop_constraint("ck_order_reports_early_end_reason", "order_reports", type_="check")
    op.alter_column("order_reports", "early_end_reason", new_column_name="late_end_reason")
    op.execute("UPDATE order_reports SET late_end_reason = NULL WHERE work_end_time <= TIME '20:00'")
    op.create_check_constraint(
        "ck_order_reports_late_end_reason",
        "order_reports",
        "work_end_time <= TIME '20:00' OR NULLIF(BTRIM(late_end_reason), '') IS NOT NULL",
    )

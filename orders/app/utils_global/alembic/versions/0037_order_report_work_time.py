"""add work time to order reports

Revision ID: 0037
Revises: 0036
Create Date: 2026-07-18
"""

from alembic import op
import sqlalchemy as sa


revision = "0037"
down_revision = "0036"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "order_reports",
        sa.Column("work_start_time", sa.Time(), server_default=sa.text("'10:00:00'::time"), nullable=False),
    )
    op.add_column(
        "order_reports",
        sa.Column("work_end_time", sa.Time(), server_default=sa.text("'20:00:00'::time"), nullable=False),
    )
    op.add_column("order_reports", sa.Column("late_start_reason", sa.Text(), nullable=True))
    op.create_check_constraint(
        "ck_order_reports_work_time_range",
        "order_reports",
        "work_start_time >= TIME '10:00' AND work_end_time <= TIME '22:00' AND work_end_time > work_start_time",
    )
    op.create_check_constraint(
        "ck_order_reports_work_time_step",
        "order_reports",
        "EXTRACT(MINUTE FROM work_start_time)::int % 10 = 0 AND EXTRACT(SECOND FROM work_start_time) = 0 "
        "AND EXTRACT(MINUTE FROM work_end_time)::int % 10 = 0 AND EXTRACT(SECOND FROM work_end_time) = 0",
    )
    op.create_check_constraint(
        "ck_order_reports_late_start_reason",
        "order_reports",
        "work_start_time <= TIME '11:00' OR NULLIF(BTRIM(late_start_reason), '') IS NOT NULL",
    )


def downgrade() -> None:
    op.drop_constraint("ck_order_reports_late_start_reason", "order_reports", type_="check")
    op.drop_constraint("ck_order_reports_work_time_step", "order_reports", type_="check")
    op.drop_constraint("ck_order_reports_work_time_range", "order_reports", type_="check")
    op.drop_column("order_reports", "late_start_reason")
    op.drop_column("order_reports", "work_end_time")
    op.drop_column("order_reports", "work_start_time")

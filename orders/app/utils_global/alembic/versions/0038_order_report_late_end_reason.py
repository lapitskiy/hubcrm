"""add late end reason to order reports

Revision ID: 0038
Revises: 0037
Create Date: 2026-07-18
"""

from alembic import op
import sqlalchemy as sa


revision = "0038"
down_revision = "0037"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("order_reports", sa.Column("late_end_reason", sa.Text(), nullable=True))
    op.create_check_constraint(
        "ck_order_reports_late_end_reason",
        "order_reports",
        "work_end_time <= TIME '20:00' OR NULLIF(BTRIM(late_end_reason), '') IS NOT NULL",
    )


def downgrade() -> None:
    op.drop_constraint("ck_order_reports_late_end_reason", "order_reports", type_="check")
    op.drop_column("order_reports", "late_end_reason")

"""store reported payment ledger entries

Revision ID: 0036
Revises: 0035
Create Date: 2026-07-17
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0036"
down_revision = "0035"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("order_report_lines", sa.Column("paid_revenue", sa.Numeric(), nullable=True))
    op.add_column(
        "order_report_lines",
        sa.Column(
            "payment_ledger_entry_ids",
            postgresql.ARRAY(postgresql.UUID(as_uuid=True)),
            server_default=sa.text("'{}'::uuid[]"),
            nullable=False,
        ),
    )
    op.execute("UPDATE order_report_lines SET paid_revenue = revenue WHERE paid_revenue IS NULL")
    op.alter_column("order_report_lines", "paid_revenue", nullable=False, server_default=sa.text("0"))


def downgrade() -> None:
    op.drop_column("order_report_lines", "payment_ledger_entry_ids")
    op.drop_column("order_report_lines", "paid_revenue")

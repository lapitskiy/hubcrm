"""order report line prepayment

Revision ID: 0045
Revises: 0044
Create Date: 2026-10-31
"""

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "0045"
down_revision = "0044"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "order_report_lines",
        sa.Column("prepayment", sa.Numeric(), nullable=False, server_default=sa.text("0")),
    )


def downgrade() -> None:
    op.drop_column("order_report_lines", "prepayment")

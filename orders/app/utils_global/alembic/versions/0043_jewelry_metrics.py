"""add requires_jewelry_metrics flag to service_categories, weight/ugar to orders

Revision ID: 0043
Revises: 0042
Create Date: 2026-10-10
"""

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "0043"
down_revision = "0042"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "service_categories",
        sa.Column("requires_jewelry_metrics", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column("orders", sa.Column("weight", sa.Numeric(10, 3), nullable=True))
    op.add_column("orders", sa.Column("ugar", sa.Numeric(10, 3), nullable=True))


def downgrade() -> None:
    op.drop_column("orders", "ugar")
    op.drop_column("orders", "weight")
    op.drop_column("service_categories", "requires_jewelry_metrics")

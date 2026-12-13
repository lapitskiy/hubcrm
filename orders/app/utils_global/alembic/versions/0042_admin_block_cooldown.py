"""separate block cooldown for admin/superadmin

Revision ID: 0042
Revises: 0041
Create Date: 2026-10-09
"""

from alembic import op
import sqlalchemy as sa

revision = "0042"
down_revision = "0041"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "orders_problem_settings",
        sa.Column("admin_block_cooldown_minutes", sa.Integer(), nullable=False, server_default="5"),
    )


def downgrade() -> None:
    op.drop_column("orders_problem_settings", "admin_block_cooldown_minutes")

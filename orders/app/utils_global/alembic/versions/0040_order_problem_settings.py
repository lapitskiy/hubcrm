"""order problem settings and per-user block cooldown state

Revision ID: 0040
Revises: 0039
Create Date: 2026-10-08
"""

from alembic import op
import sqlalchemy as sa

revision = "0040"
down_revision = "0039"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "orders_problem_settings",
        sa.Column("singleton", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("auto_problem_after_days", sa.Integer(), nullable=False, server_default="4"),
        sa.Column("order_block_after_days", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("report_block_after_days", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("block_cooldown_minutes", sa.Integer(), nullable=False, server_default="60"),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("singleton", name="ck_orders_problem_settings_singleton"),
        sa.PrimaryKeyConstraint("singleton"),
    )
    op.execute("INSERT INTO orders_problem_settings (singleton) VALUES (TRUE)")

    op.create_table(
        "orders_problem_block_state",
        sa.Column("user_uuid", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("last_cleared_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("kind IN ('order', 'report')", name="ck_orders_problem_block_state_kind"),
        sa.PrimaryKeyConstraint("user_uuid", "kind"),
    )


def downgrade() -> None:
    op.drop_table("orders_problem_block_state")
    op.drop_table("orders_problem_settings")

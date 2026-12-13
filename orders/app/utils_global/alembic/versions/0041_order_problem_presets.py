"""order problem presets (standard reasons for problem comments)

Revision ID: 0041
Revises: 0040
Create Date: 2026-10-08
"""

from alembic import op
import sqlalchemy as sa

revision = "0041"
down_revision = "0040"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "orders_problem_presets",
        sa.Column("id", sa.dialects.postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "idx_orders_problem_presets_tenant_sort",
        "orders_problem_presets",
        ["tenant_id", "sort_order"],
    )


def downgrade() -> None:
    op.drop_index("idx_orders_problem_presets_tenant_sort", table_name="orders_problem_presets")
    op.drop_table("orders_problem_presets")

"""add order feed notification reads

Revision ID: 0034
Revises: 0033
Create Date: 2026-07-02
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = "0034"
down_revision = "0033"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("order_status_history", sa.Column("created_by_uuid", sa.Text(), nullable=True))
    op.create_index(
        "idx_order_status_history_tenant_actor",
        "order_status_history",
        ["tenant_id", "created_by_uuid"],
        unique=False,
    )
    op.create_table(
        "order_feed_notification_reads",
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("recipient_user_uuid", sa.Text(), nullable=False),
        sa.Column("event_key", sa.Text(), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "recipient_user_uuid", "event_key", name="uq_order_feed_notification_reads_event"),
    )
    op.create_index(
        "idx_order_feed_notification_reads_recipient",
        "order_feed_notification_reads",
        ["tenant_id", "recipient_user_uuid", "read_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("idx_order_feed_notification_reads_recipient", table_name="order_feed_notification_reads")
    op.drop_table("order_feed_notification_reads")
    op.drop_index("idx_order_status_history_tenant_actor", table_name="order_status_history")
    op.drop_column("order_status_history", "created_by_uuid")

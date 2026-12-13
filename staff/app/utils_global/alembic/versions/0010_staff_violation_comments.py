"""staff violation comments

Revision ID: 0010
Revises: 0009
Create Date: 2026-08-08
"""

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS staff_violation_comments (
            id UUID PRIMARY KEY,
            violation_id UUID NOT NULL REFERENCES staff_violations(id) ON DELETE CASCADE,
            user_uuid TEXT NOT NULL,
            comment TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_staff_violation_comments_violation "
        "ON staff_violation_comments(violation_id, created_at);"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS staff_violation_comments;")

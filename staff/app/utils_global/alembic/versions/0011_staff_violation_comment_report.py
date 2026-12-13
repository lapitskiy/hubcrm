"""link staff violation comments to reports

Revision ID: 0011
Revises: 0010
Create Date: 2026-08-08
"""

from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE staff_violation_comments ADD COLUMN IF NOT EXISTS report_id UUID NULL;")
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_staff_violation_comments_report "
        "ON staff_violation_comments(report_id);"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS idx_staff_violation_comments_report;")
    op.execute("ALTER TABLE staff_violation_comments DROP COLUMN IF EXISTS report_id;")

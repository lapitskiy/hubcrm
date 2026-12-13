"""staff violation closed status

Revision ID: 0012
Revises: 0011
Create Date: 2026-08-08
"""

from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE staff_violations DROP CONSTRAINT IF EXISTS chk_staff_violations_status;")
    op.execute(
        """
        ALTER TABLE staff_violations
        ADD CONSTRAINT chk_staff_violations_status
        CHECK (status IN ('pending', 'confirmed', 'rejected', 'closed'));
        """
    )


def downgrade() -> None:
    op.execute("UPDATE staff_violations SET status = 'confirmed' WHERE status = 'closed';")
    op.execute("ALTER TABLE staff_violations DROP CONSTRAINT IF EXISTS chk_staff_violations_status;")
    op.execute(
        """
        ALTER TABLE staff_violations
        ADD CONSTRAINT chk_staff_violations_status
        CHECK (status IN ('pending', 'confirmed', 'rejected'));
        """
    )

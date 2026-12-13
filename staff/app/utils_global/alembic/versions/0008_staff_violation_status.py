"""staff violation status

Revision ID: 0008
Revises: 0007
Create Date: 2026-06-26
"""

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE staff_violations ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'pending';")
    op.execute("ALTER TABLE staff_violations ADD COLUMN IF NOT EXISTS reviewed_by_uuid TEXT NULL;")
    op.execute("ALTER TABLE staff_violations ADD COLUMN IF NOT EXISTS reviewed_at TIMESTAMPTZ NULL;")
    op.execute(
        """
        DO $$
        BEGIN
          IF NOT EXISTS (
            SELECT 1 FROM pg_constraint WHERE conname = 'chk_staff_violations_status'
          ) THEN
            ALTER TABLE staff_violations
            ADD CONSTRAINT chk_staff_violations_status
            CHECK (status IN ('pending', 'confirmed', 'rejected'));
          END IF;
        END $$;
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS idx_staff_violations_status ON staff_violations(status);")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS idx_staff_violations_status;")
    op.execute("ALTER TABLE staff_violations DROP CONSTRAINT IF EXISTS chk_staff_violations_status;")
    op.execute("ALTER TABLE staff_violations DROP COLUMN IF EXISTS reviewed_at;")
    op.execute("ALTER TABLE staff_violations DROP COLUMN IF EXISTS reviewed_by_uuid;")
    op.execute("ALTER TABLE staff_violations DROP COLUMN IF EXISTS status;")

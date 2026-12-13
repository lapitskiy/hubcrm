"""multiple KPK points per staff violation

Revision ID: 0009
Revises: 0008
Create Date: 2026-07-25
"""

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS staff_violation_kpk_points (
            violation_id UUID NOT NULL REFERENCES staff_violations(id) ON DELETE CASCADE,
            kpk_point_id UUID NOT NULL REFERENCES staff_kpk_points(id) ON DELETE CASCADE,
            PRIMARY KEY (violation_id, kpk_point_id)
        );
        """
    )
    op.execute(
        """
        INSERT INTO staff_violation_kpk_points (violation_id, kpk_point_id)
        SELECT id, kpk_point_id FROM staff_violations WHERE kpk_point_id IS NOT NULL
        ON CONFLICT DO NOTHING;
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_staff_violation_kpk_points_point "
        "ON staff_violation_kpk_points(kpk_point_id);"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS staff_violation_kpk_points;")

"""add print scenario bindings table

Revision ID: 0011_print_scen_bind
Revises: 0010_ord_rep_sal_revenue
Create Date: 2026-09-27
"""

from typing import Sequence, Union

from alembic import op

revision: str = "0011_print_scen_bind"
down_revision: Union[str, None] = "0010_ord_rep_sal_revenue"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS print_scenario_bindings (
          scenario_key TEXT PRIMARY KEY,
          form_id UUID NOT NULL REFERENCES print_forms(id) ON DELETE CASCADE,
          updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS print_scenario_bindings;")

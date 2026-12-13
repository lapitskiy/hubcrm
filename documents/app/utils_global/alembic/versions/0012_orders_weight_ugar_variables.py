"""add orders weight/ugar print variables

Revision ID: 0012_ord_weight_ugar
Revises: 0011_print_scen_bind
Create Date: 2026-10-11
"""

from typing import Sequence, Union

from alembic import op

revision: str = "0012_ord_weight_ugar"
down_revision: Union[str, None] = "0011_print_scen_bind"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        INSERT INTO print_variable_defs (module_name, var_key, label)
        VALUES
          ('orders', 'weight', 'Вес, г'),
          ('orders', 'ugar', 'Угар, г')
        ON CONFLICT (module_name, var_key) DO NOTHING;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DELETE FROM print_variable_defs
        WHERE module_name = 'orders'
          AND var_key IN ('weight', 'ugar');
        """
    )

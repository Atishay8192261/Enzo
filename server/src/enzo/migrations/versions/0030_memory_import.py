"""memories imported from another assistant (ADR 0064)

Revision ID: 0030
Revises: 0029
Create Date: 2026-12-06 08:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0030"
down_revision: str | Sequence[str] | None = "0029"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("memories", sa.Column("imported_from", sa.Text(), nullable=True))
    op.add_column("person_facts", sa.Column("imported_from", sa.Text(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("person_facts", "imported_from")
    op.drop_column("memories", "imported_from")

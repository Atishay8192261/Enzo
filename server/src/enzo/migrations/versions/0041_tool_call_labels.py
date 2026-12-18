"""a step keeps the words it was shown with, so a reopened chat still says them after its tool
is gone (a connector removed)

Revision ID: 0041
Revises: 0040
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0041"
down_revision: str | Sequence[str] | None = "0040"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("tool_calls", sa.Column("label", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("tool_calls", "label")

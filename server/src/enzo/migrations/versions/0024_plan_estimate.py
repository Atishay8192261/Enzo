"""plan estimate: what a ChatGPT-plan call would have cost on an API key (#92)

Revision ID: 0024
Revises: 0023
Create Date: 2026-12-03 13:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0024"
down_revision: str | Sequence[str] | None = "0023"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "brain_calls",
        sa.Column("api_cost_usd", sa.Numeric(precision=14, scale=8), nullable=True),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("brain_calls", "api_cost_usd")

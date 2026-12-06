"""temporary chats (ADR 0065)

Revision ID: 0031
Revises: 0030
Create Date: 2026-12-06 09:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0031"
down_revision: str | Sequence[str] | None = "0030"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "conversations",
        sa.Column("temporary", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.add_column(
        "conversations",
        sa.Column(
            "active_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("conversations", "active_at")
    op.drop_column("conversations", "temporary")

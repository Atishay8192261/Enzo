"""files a deleted chat left to remove, retried until they are gone (ADR 0018)

Revision ID: 0043
Revises: 0042
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0043"
down_revision: str | Sequence[str] | None = "0042"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "pending_removals",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("target", sa.Text(), nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("not_before", sa.DateTime(timezone=True), server_default="epoch", nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("kind IN ('folder', 'image')", name=op.f("ck_pending_removals_kind")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pending_removals")),
        sa.UniqueConstraint("kind", "target", name=op.f("uq_pending_removals_kind")),
    )


def downgrade() -> None:
    op.drop_table("pending_removals")

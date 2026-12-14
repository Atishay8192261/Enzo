"""chat pieces searched by words without Enzo's speaker labels (ADR 0070 #6)

Revision ID: 0032
Revises: 0031
Create Date: 2026-12-14 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0032"
down_revision: str | Sequence[str] | None = "0031"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: A past exchange is stored as "User: …" / "Scheduled task: …" / "Enzo: …" lines (for the
#: brain and the preview); the words searched leave those labels out.
WITHOUT_LABELS = (
    "to_tsvector('english', CASE WHEN source = 'turn' "
    "THEN regexp_replace(text, '^(User|Scheduled task|Enzo): ', '', 'gn') ELSE text END)"
)
WITH_LABELS = "to_tsvector('english', text)"


def _search(expression: str) -> None:
    op.drop_index(op.f("ix_chunks_search"), table_name="chunks", postgresql_using="gin")
    op.drop_column("chunks", "search")
    op.add_column(
        "chunks",
        sa.Column(
            "search",
            postgresql.TSVECTOR(),
            sa.Computed(expression, persisted=True),
            nullable=False,
        ),
    )
    op.create_index(
        op.f("ix_chunks_search"), "chunks", ["search"], unique=False, postgresql_using="gin"
    )


def upgrade() -> None:
    """Upgrade schema."""
    _search(WITHOUT_LABELS)


def downgrade() -> None:
    """Downgrade schema."""
    _search(WITH_LABELS)

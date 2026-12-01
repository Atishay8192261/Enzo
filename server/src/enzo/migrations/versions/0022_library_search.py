"""library search: Library documents chunked for search by meaning (ADR 0047)

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-01 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0022"
down_revision: str | Sequence[str] | None = "0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

BEFORE = "'memory', 'goal', 'turn', 'stored', 'person', 'tracked'"
AFTER = f"{BEFORE}, 'library'"


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("library_items", sa.Column("file_digest", sa.Text(), nullable=True))
    op.add_column("library_items", sa.Column("file_stamp", sa.Text(), nullable=True))
    op.add_column(
        "library_items", sa.Column("indexed_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("chunks", sa.Column("library_id", sa.BigInteger(), nullable=True))
    op.create_index(op.f("ix_chunks_library_id"), "chunks", ["library_id"], unique=False)
    op.create_foreign_key(
        op.f("fk_chunks_library_id_library_items"),
        "chunks",
        "library_items",
        ["library_id"],
        ["id"],
        ondelete="CASCADE",
    )
    _sources(AFTER)


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DELETE FROM chunks WHERE source = 'library'")
    _sources(BEFORE)
    op.drop_constraint(op.f("fk_chunks_library_id_library_items"), "chunks", type_="foreignkey")
    op.drop_index(op.f("ix_chunks_library_id"), table_name="chunks")
    op.drop_column("chunks", "library_id")
    op.drop_column("library_items", "indexed_at")
    op.drop_column("library_items", "file_stamp")
    op.drop_column("library_items", "file_digest")


def _sources(sources: str) -> None:
    op.drop_constraint(op.f("ck_chunks_source"), "chunks", type_="check")
    op.create_check_constraint(op.f("ck_chunks_source"), "chunks", f"source IN ({sources})")

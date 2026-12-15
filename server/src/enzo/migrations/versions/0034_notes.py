"""read-only note folder grants and their search chunks

Revision ID: 0034
Revises: 0033
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0034"
down_revision: str | Sequence[str] | None = "0033"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SOURCES = "'memory', 'goal', 'turn', 'stored', 'person', 'tracked', 'library'"


def upgrade() -> None:
    op.create_table(
        "note_folders",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("path", sa.Text(), nullable=False, unique=True),
    )
    op.create_table(
        "note_files",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "folder_id",
            sa.BigInteger(),
            sa.ForeignKey("note_folders.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("path", sa.Text(), nullable=False),
        sa.Column("file_stamp", sa.Text(), nullable=False),
        sa.Column("file_digest", sa.Text(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("indexed_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("folder_id", "path"),
    )
    op.add_column("chunks", sa.Column("note_id", sa.BigInteger(), nullable=True))
    op.create_foreign_key(
        op.f("fk_chunks_note_id_note_files"),
        "chunks",
        "note_files",
        ["note_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index(op.f("ix_chunks_note_id"), "chunks", ["note_id"])
    _sources(f"{SOURCES}, 'note'")


def downgrade() -> None:
    op.execute("DELETE FROM chunks WHERE source = 'note'")
    _sources(SOURCES)
    op.drop_index(op.f("ix_chunks_note_id"), table_name="chunks")
    op.drop_constraint(op.f("fk_chunks_note_id_note_files"), "chunks", type_="foreignkey")
    op.drop_column("chunks", "note_id")
    op.drop_table("note_files")
    op.drop_table("note_folders")


def _sources(sources: str) -> None:
    op.drop_constraint(op.f("ck_chunks_source"), "chunks", type_="check")
    op.create_check_constraint(op.f("ck_chunks_source"), "chunks", f"source IN ({sources})")

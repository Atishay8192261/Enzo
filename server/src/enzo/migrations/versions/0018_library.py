"""library: documents, sheets, decks and web pages the user keeps

Revision ID: 0018
Revises: 0017
Create Date: 2026-11-30 10:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0018"
down_revision: str | Sequence[str] | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SEARCH = "to_tsvector('english', title || ' ' || replace(path, '/', ' ') || ' ' || text)"


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "library_items",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("path", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("origin", sa.Text(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=True),
        sa.Column("text", sa.Text(), server_default="", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "search",
            postgresql.TSVECTOR(),
            sa.Computed(SEARCH, persisted=True),
            nullable=True,
        ),
        sa.CheckConstraint(
            "kind IN ('document', 'sheet', 'deck', 'web_page', 'other')",
            name=op.f("ck_library_items_kind"),
        ),
        sa.CheckConstraint(
            "origin IN ('delivered', 'marked')", name=op.f("ck_library_items_origin")
        ),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["conversations.id"],
            name=op.f("fk_library_items_conversation_id_conversations"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_library_items")),
    )
    op.create_index(
        "ux_library_items_path",
        "library_items",
        ["path"],
        unique=True,
        postgresql_where=sa.text("removed_at IS NULL"),
    )
    op.create_index(
        op.f("ix_library_items_search"),
        "library_items",
        ["search"],
        unique=False,
        postgresql_using="gin",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(
        op.f("ix_library_items_search"), table_name="library_items", postgresql_using="gin"
    )
    op.drop_index(
        "ux_library_items_path",
        table_name="library_items",
        postgresql_where=sa.text("removed_at IS NULL"),
    )
    op.drop_table("library_items")

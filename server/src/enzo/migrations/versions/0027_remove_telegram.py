"""telegram removed: its bot and group tables are dropped (Atishay, 2026-12-05)

Chats that talked through the bot stay, as ordinary chats.

Revision ID: 0027
Revises: 0026
Create Date: 2026-12-05 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0027"
down_revision: str | Sequence[str] | None = "0026"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.drop_index(op.f("ix_telegram_chats_conversation_id"), table_name="telegram_chats")
    op.drop_table("telegram_chats")
    op.drop_table("telegram_bots")


def downgrade() -> None:
    """Downgrade schema: the empty tables of migration 0020."""
    op.create_table(
        "telegram_bots",
        sa.Column("bot_id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("username", sa.Text(), nullable=True),
        sa.Column("update_offset", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("owner_user_id", sa.BigInteger(), nullable=True),
        sa.Column("owner_chat_id", sa.BigInteger(), nullable=True),
        sa.Column("owner_name", sa.Text(), nullable=True),
        sa.Column("paired_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("timezone", sa.Text(), nullable=True),
        sa.Column("deliver", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=True),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["conversations.id"],
            name=op.f("fk_telegram_bots_conversation_id_conversations"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("bot_id", name=op.f("pk_telegram_bots")),
    )
    op.create_table(
        "telegram_chats",
        sa.Column("bot_id", sa.BigInteger(), nullable=False),
        sa.Column("chat_id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["bot_id"],
            ["telegram_bots.bot_id"],
            name=op.f("fk_telegram_chats_bot_id_telegram_bots"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["conversations.id"],
            name=op.f("fk_telegram_chats_conversation_id_conversations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("bot_id", "chat_id", name=op.f("pk_telegram_chats")),
    )
    op.create_index(
        op.f("ix_telegram_chats_conversation_id"),
        "telegram_chats",
        ["conversation_id"],
        unique=False,
    )

"""what recall put in each message's prompt, to show under the reply

Revision ID: 0035
Revises: 0034
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0035"
down_revision: str | Sequence[str] | None = "0034"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "reply_recalls",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "conversation_id",
            sa.Uuid(),
            sa.ForeignKey("conversations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("message_seq", sa.Integer(), nullable=False),
        sa.Column("memory_id", sa.BigInteger(), nullable=True),
        sa.Column(
            "chat_id",
            sa.Uuid(),
            sa.ForeignKey("conversations.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.CheckConstraint("(memory_id IS NULL) <> (chat_id IS NULL)", name="one_thing"),
    )
    op.create_index(
        op.f("ix_reply_recalls_conversation_id"),
        "reply_recalls",
        ["conversation_id", "message_seq"],
    )


def downgrade() -> None:
    op.drop_table("reply_recalls")

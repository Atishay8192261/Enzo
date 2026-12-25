"""a step is on record before it runs, and a reply while it is written (ADR 0116)

Revision ID: 0044
Revises: 0043
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0044"
down_revision: str | Sequence[str] | None = "0043"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("conversations", sa.Column("reply_so_far", sa.Text(), nullable=True))
    op.create_table(
        "started_calls",
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("call_id", sa.Text(), nullable=False),
        sa.Column("approval_id", sa.Text(), nullable=True),
        sa.Column("words", sa.Text(), nullable=False),
        sa.Column("reads", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["conversations.id"],
            name=op.f("fk_started_calls_conversation_id_conversations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("conversation_id", "call_id", name=op.f("pk_started_calls")),
    )
    # Before this, a crash left no trace of whether an approved call had run. A chat that ends in
    # one, with no result saved, is read as "nobody knows", never run again and never as undone.
    op.execute(
        """
        INSERT INTO started_calls (conversation_id, call_id, approval_id, words)
        SELECT DISTINCT ON (a.conversation_id, a.call_id)
               a.conversation_id, a.call_id, a.id, coalesce(a.summary, 'an action')
        FROM approvals AS a
        JOIN messages AS m ON m.conversation_id = a.conversation_id
        WHERE a.approved AND a.call_id IS NOT NULL AND m.role = 'assistant'
          AND m.seq = (SELECT max(l.seq) FROM messages AS l
                       WHERE l.conversation_id = a.conversation_id)
          AND m.body->'parts' @> jsonb_build_array(
                jsonb_build_object('type', 'tool_call', 'id', a.call_id))
        ORDER BY a.conversation_id, a.call_id, a.requested_at DESC
        """
    )


def downgrade() -> None:
    op.drop_table("started_calls")
    op.drop_column("conversations", "reply_so_far")

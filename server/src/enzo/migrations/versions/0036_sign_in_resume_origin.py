"""a message run again after a sign-in is marked as such

Revision ID: 0036
Revises: 0035
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0036"
down_revision: str | Sequence[str] | None = "0035"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint(op.f("ck_messages_origin"), "messages", type_="check")
    op.create_check_constraint(
        op.f("ck_messages_origin"),
        "messages",
        "origin IN ('user', 'schedule', 'brief', 'handoff', 'watch', 'signin')",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_messages_origin"), "messages", type_="check")
    op.execute("UPDATE messages SET origin = 'user' WHERE origin = 'signin'")
    op.create_check_constraint(
        op.f("ck_messages_origin"),
        "messages",
        "origin IN ('user', 'schedule', 'brief', 'handoff', 'watch')",
    )

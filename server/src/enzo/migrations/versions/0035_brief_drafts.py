"""daily brief draft consent and one attempt per Gmail message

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
    op.add_column("jobs", sa.Column("brief_drafts_subject", sa.Text()))
    op.add_column("jobs", sa.Column("brief_drafts_until", sa.DateTime(timezone=True)))
    op.create_table(
        "brief_draft_attempts",
        sa.Column("subject", sa.Text(), primary_key=True),
        sa.Column("message_id", sa.Text(), primary_key=True),
    )


def downgrade() -> None:
    op.drop_table("brief_draft_attempts")
    op.drop_column("jobs", "brief_drafts_until")
    op.drop_column("jobs", "brief_drafts_subject")

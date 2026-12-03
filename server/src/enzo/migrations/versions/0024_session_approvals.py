"""session approvals: what "Approve for this session" covers, and how each was decided (ADR 0049)

Revision ID: 0024
Revises: 0022
Create Date: 2026-12-03 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0024"
down_revision: str | Sequence[str] | None = "0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "approvals", sa.Column("session", postgresql.JSONB(astext_type=sa.Text()), nullable=True)
    )
    op.add_column("approvals", sa.Column("scope", sa.Text(), nullable=True))
    op.add_column("approvals", sa.Column("granted_by", sa.Text(), nullable=True))
    op.create_check_constraint(
        op.f("ck_approvals_scope"), "approvals", "scope IN ('once', 'session', 'rule')"
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint(op.f("ck_approvals_scope"), "approvals", type_="check")
    op.drop_column("approvals", "granted_by")
    op.drop_column("approvals", "scope")
    op.drop_column("approvals", "session")

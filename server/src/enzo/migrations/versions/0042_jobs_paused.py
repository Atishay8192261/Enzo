"""a reminder or scheduled task can be paused and resumed (ADR 0108)

Revision ID: 0042
Revises: 0041
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0042"
down_revision: str | Sequence[str] | None = "0041"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint(op.f("ck_jobs_status"), "jobs", type_="check")
    op.create_check_constraint(
        op.f("ck_jobs_status"), "jobs", "status IN ('active', 'paused', 'done', 'cancelled')"
    )


def downgrade() -> None:
    """A paused one comes back on: going back must not lose what the user set."""
    op.drop_constraint(op.f("ck_jobs_status"), "jobs", type_="check")
    op.execute("UPDATE jobs SET status = 'active' WHERE status = 'paused'")
    op.create_check_constraint(
        op.f("ck_jobs_status"), "jobs", "status IN ('active', 'done', 'cancelled')"
    )

"""a workflow's "waiting" line names the step whose card it is about (ADR 0072 #6)

Revision ID: 0033
Revises: 0032
Create Date: 2026-12-14 21:30:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0033"
down_revision: str | Sequence[str] | None = "0032"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("workflow_notices", sa.Column("step_id", sa.BigInteger(), nullable=True))
    op.create_foreign_key(
        op.f("fk_workflow_notices_step_id_workflow_steps"),
        "workflow_notices",
        "workflow_steps",
        ["step_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("fk_workflow_notices_step_id_workflow_steps"), "workflow_notices", type_="foreignkey"
    )
    op.drop_column("workflow_notices", "step_id")

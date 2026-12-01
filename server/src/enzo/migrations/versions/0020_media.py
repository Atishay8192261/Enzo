"""media: images and videos made with the user's accounts, and the daily limit

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-01 00:30:19.458516

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0020"
down_revision: str | Sequence[str] | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "media_limits",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("daily_usd", sa.Numeric(precision=14, scale=4), nullable=True),
        sa.Column(
            "set_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.CheckConstraint("id = 1", name=op.f("ck_media_limits_one_row")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_media_limits")),
    )
    op.create_table(
        "media_generations",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=True),
        sa.Column("turn_id", sa.Text(), nullable=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("maker", sa.Text(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("revised_prompt", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("latency_ms", sa.Double(), nullable=False),
        sa.Column("outcome", sa.Text(), nullable=False),
        sa.Column("estimated_usd", sa.Numeric(precision=14, scale=8), nullable=True),
        sa.Column("cost_usd", sa.Numeric(precision=14, scale=8), nullable=True),
        sa.Column("path", sa.Text(), nullable=True),
        sa.Column("image_id", sa.Text(), nullable=True),
        sa.Column("seconds", sa.Integer(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.CheckConstraint("kind IN ('image', 'video')", name=op.f("ck_media_generations_kind")),
        sa.CheckConstraint(
            "outcome IN ('made', 'blocked', 'failed')", name=op.f("ck_media_generations_outcome")
        ),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["conversations.id"],
            name=op.f("fk_media_generations_conversation_id_conversations"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_media_generations")),
    )
    op.create_index(
        op.f("ix_media_generations_conversation_id"),
        "media_generations",
        ["conversation_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_media_generations_started_at"), "media_generations", ["started_at"], unique=False
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f("ix_media_generations_started_at"), table_name="media_generations")
    op.drop_index(op.f("ix_media_generations_conversation_id"), table_name="media_generations")
    op.drop_table("media_generations")
    op.drop_table("media_limits")

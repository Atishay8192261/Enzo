"""facts that come with every message: allergies, diet, language, how to answer (ADR 0121)

Every memory and every fact about a person from before this is sorted once, by its words.

Revision ID: 0047
Revises: 0044
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from enzo.memory.always import always_of, kept

revision: str = "0047"
down_revision: str | Sequence[str] | None = "0044"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("memories", sa.Column("always", sa.Text(), nullable=True))
    op.create_check_constraint(
        op.f("ck_memories_always"),
        "memories",
        "always IN ('safety', 'diet', 'self', 'manner', 'off')",
    )
    op.add_column(
        "person_facts",
        sa.Column("safety", sa.Boolean(), server_default="false", nullable=False),
    )
    db = op.get_bind()
    for memory in db.execute(sa.text("SELECT id, text, kind, said_by FROM memories")).all():
        guess = memory.said_by == "inferred"
        why = kept(None, memory.text, memory.kind, None, guess=guess)
        if why is not None:
            db.execute(
                sa.text("UPDATE memories SET always = :why WHERE id = :id"),
                {"why": why, "id": memory.id},
            )
    theirs = "SELECT id, text FROM person_facts WHERE kind IN ('food', 'other', 'likes')"
    for fact in db.execute(sa.text(theirs)).all():
        if always_of(fact.text) is not None:
            db.execute(
                sa.text("UPDATE person_facts SET safety = true WHERE id = :id"), {"id": fact.id}
            )


def downgrade() -> None:
    op.drop_column("person_facts", "safety")
    op.drop_constraint(op.f("ck_memories_always"), "memories", type_="check")
    op.drop_column("memories", "always")

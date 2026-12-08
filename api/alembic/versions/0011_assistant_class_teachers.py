"""a lead class teacher and any number of assistants (D131)

- `class_teachers.is_lead`: every existing row is a class's only class
  teacher, so every existing row is its lead.
- The one-row-per-class-per-session constraint becomes one row per teacher
  per class per session, plus a partial unique index: one lead per class per
  session.

The downgrade deletes the assistants (their written work stays, authored by
them) and restores the old constraint.

Revision ID: 0011
Revises: 0010
Created: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "class_teachers",
        sa.Column("is_lead", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.alter_column("class_teachers", "is_lead", server_default=None)
    op.drop_constraint("uq_class_teachers_class_session", "class_teachers", type_="unique")
    op.create_unique_constraint(
        "uq_class_teachers_class_session_teacher",
        "class_teachers",
        ["class_id", "academic_session_id", "teacher_user_id"],
    )
    op.create_index(
        "uq_class_teachers_one_lead",
        "class_teachers",
        ["class_id", "academic_session_id"],
        unique=True,
        postgresql_where=sa.text("is_lead"),
    )


def downgrade() -> None:
    op.execute("DELETE FROM class_teachers WHERE NOT is_lead")
    op.drop_index("uq_class_teachers_one_lead", table_name="class_teachers")
    op.drop_constraint(
        "uq_class_teachers_class_session_teacher", "class_teachers", type_="unique"
    )
    op.create_unique_constraint(
        "uq_class_teachers_class_session",
        "class_teachers",
        ["class_id", "academic_session_id"],
    )
    op.drop_column("class_teachers", "is_lead")

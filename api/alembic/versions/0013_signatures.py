"""staff signatures, frozen onto a class's term at approval (D143)

Adds `signatures` (one current row per person, superseded rows kept) and two
nullable references on `class_term_status` recording which signatures a
class's cards print once it is approved.

Revision ID: 0013
Revises: 0012
Created: 2026-12-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "signatures",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("school_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("image", sa.LargeBinary(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("superseded_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_signatures")),
        sa.ForeignKeyConstraint(
            ["school_id"], ["schools.id"], name=op.f("fk_signatures_school_id_schools")
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_signatures_user_id_users")
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name=op.f("fk_signatures_created_by_users")
        ),
    )
    op.create_index(
        "uq_signatures_one_current",
        "signatures",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("superseded_at IS NULL"),
    )
    for column in ("class_teacher_signature_id", "head_teacher_signature_id"):
        op.add_column(
            "class_term_status",
            sa.Column(column, postgresql.UUID(as_uuid=True), nullable=True),
        )
        op.create_foreign_key(
            op.f(f"fk_class_term_status_{column}_signatures"),
            "class_term_status",
            "signatures",
            [column],
            ["id"],
        )


def downgrade() -> None:
    for column in ("head_teacher_signature_id", "class_teacher_signature_id"):
        op.drop_constraint(
            op.f(f"fk_class_term_status_{column}_signatures"),
            "class_term_status",
            type_="foreignkey",
        )
        op.drop_column("class_term_status", column)
    op.drop_index("uq_signatures_one_current", table_name="signatures")
    op.drop_table("signatures")

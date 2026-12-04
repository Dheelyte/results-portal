"""a narrative passage per subject, written by its teacher (D130)

- `narrative_sections.subject_id`: set, the section is one subject's
  curriculum passage. A class's card carries the passage of every subject
  the class is taught, and that subject's teacher for the class writes it.
  One section per subject per school (a partial unique index).
- Data: every scored (non-group) subject gets its section, under the
  school's "Area of Curriculum" heading and letter. The fixed curriculum
  areas that heading held until now (English Language Arts, Mathematics, …)
  are **deleted**, with their phrases and per-class assignments — the school
  confirmed nothing is written in them. As a safeguard, an area that does
  hold a written passage is retired instead, so no text is ever lost.

The downgrade drops the subject sections (and anything written in them). It
does not bring the deleted areas back; `python -m app.seed` can't either,
since it no longer creates them, so restore from the backup if needed.

Revision ID: 0010
Revises: 0009
Created: 2026-12-04
"""

import re
import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DEFAULT_GROUP = "Area of Curriculum"
DEFAULT_LETTER = "A"


def _slug(label: str) -> str:
    return "_".join(part for part in re.split(r"[^a-z0-9]+", label.lower()) if part) or "subject"


def upgrade() -> None:
    op.add_column(
        "narrative_sections",
        sa.Column(
            "subject_id",
            sa.Uuid(),
            sa.ForeignKey(
                "subjects.id",
                name="fk_narrative_sections_subject_id_subjects",
                ondelete="CASCADE",
            ),
            nullable=True,
        ),
    )
    op.create_index(
        "uq_narrative_sections_school_id_subject_id",
        "narrative_sections",
        ["school_id", "subject_id"],
        unique=True,
        postgresql_where=sa.text("subject_id IS NOT NULL"),
    )

    bind = op.get_bind()
    for (school_id,) in bind.execute(sa.text("SELECT id FROM schools")).all():
        curriculum = bind.execute(
            sa.text(
                """
                SELECT code, group_label, display_order
                  FROM narrative_sections
                 WHERE school_id = :school
                   AND report_type = 'primary'
                   AND lower(group_label) = lower(:group)
                 ORDER BY display_order
                 LIMIT 1
                """
            ),
            {"school": school_id, "group": DEFAULT_GROUP},
        ).first()
        letter = curriculum.code.split(".", 1)[0] if curriculum else DEFAULT_LETTER
        group = curriculum.group_label if curriculum else DEFAULT_GROUP
        order = curriculum.display_order if curriculum else 0

        # The subjects' passages replace the fixed areas. Delete the ones
        # nobody has written in; retire any that hold text, so none is lost.
        areas = """
            SELECT id FROM narrative_sections
             WHERE school_id = :school
               AND report_type = 'primary'
               AND subject_id IS NULL
               AND lower(group_label) = lower(:group)
        """
        written = "SELECT section_id FROM narrative_entries"
        params = {"school": school_id, "group": group}
        bind.execute(
            sa.text(f"UPDATE narrative_sections SET is_active = false WHERE id IN ({areas}) "
                    f"AND id IN ({written})"),
            params,
        )
        unwritten = f"({areas}) AND id NOT IN ({written})"
        bind.execute(
            sa.text(
                "DELETE FROM comment_bank WHERE school_id = :school AND scope IN "
                f"(SELECT code FROM narrative_sections WHERE id IN {unwritten})"
            ),
            params,
        )
        bind.execute(
            sa.text(f"DELETE FROM narrative_section_assignments WHERE section_id IN {unwritten}"),
            params,
        )
        bind.execute(sa.text(f"DELETE FROM narrative_sections WHERE id IN {unwritten}"), params)

        taken = set(
            bind.execute(
                sa.text("SELECT code FROM narrative_sections WHERE school_id = :school"),
                {"school": school_id},
            )
            .scalars()
            .all()
        )
        subjects = bind.execute(
            sa.text(
                """
                SELECT id, name FROM subjects
                 WHERE school_id = :school AND NOT is_group
                 ORDER BY display_order, name
                """
            ),
            {"school": school_id},
        ).all()
        for subject in subjects:
            base = f"{letter}.{_slug(subject.name)}"
            code, suffix = base, 2
            while code in taken:
                code, suffix = f"{base}_{suffix}", suffix + 1
            taken.add(code)
            bind.execute(
                sa.text(
                    """
                    INSERT INTO narrative_sections
                        (id, school_id, code, label, group_label, display_order,
                         is_active, report_type, subject_id)
                    VALUES (:id, :school, :code, :label, :group, :order,
                            true, 'primary', :subject)
                    """
                ),
                {
                    "id": uuid.uuid4(),
                    "school": school_id,
                    "code": code,
                    "label": subject.name,
                    "group": group,
                    "order": order,
                    "subject": subject.id,
                },
            )


def downgrade() -> None:
    op.execute(
        "DELETE FROM comment_bank WHERE (school_id, scope) IN "
        "(SELECT school_id, code FROM narrative_sections WHERE subject_id IS NOT NULL)"
    )
    op.execute(
        "DELETE FROM narrative_entries WHERE section_id IN "
        "(SELECT id FROM narrative_sections WHERE subject_id IS NOT NULL)"
    )
    op.execute(
        "DELETE FROM narrative_section_assignments WHERE section_id IN "
        "(SELECT id FROM narrative_sections WHERE subject_id IS NOT NULL)"
    )
    op.execute("DELETE FROM narrative_sections WHERE subject_id IS NOT NULL")
    # Any area kept because it held text is made active again.
    op.execute(
        "UPDATE narrative_sections SET is_active = true "
        "WHERE report_type = 'primary' AND lower(group_label) = lower('Area of Curriculum')"
    )
    op.drop_index("uq_narrative_sections_school_id_subject_id", table_name="narrative_sections")
    op.drop_column("narrative_sections", "subject_id")

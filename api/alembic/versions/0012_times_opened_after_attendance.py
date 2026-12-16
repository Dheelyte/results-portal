"""times school opened may change after attendance is entered (D133)

Drops 0003's `term_attendance_consistency` trigger, which refused any new
`terms.times_school_opened` that recorded attendance would no longer add up
to. Attendance that no longer adds up is now flagged on the class's progress
page and blocks submission until the class teacher corrects it; the service
still refuses the change for a class already submitted or approved.

`attendance_bounds`, the trigger on `attendance_records`, stays: every row
written must still add up to the term's figure.

The downgrade restores the trigger. It checks only later updates, so terms
already out of step with their attendance are not touched.

Revision ID: 0012
Revises: 0011
Created: 2026-12-16
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TERM_TRIGGER_FUNCTION = """
CREATE OR REPLACE FUNCTION check_term_attendance_consistency() RETURNS trigger AS $$
DECLARE
    offending int;
BEGIN
    IF NEW.times_school_opened IS NULL
       OR NEW.times_school_opened IS NOT DISTINCT FROM OLD.times_school_opened THEN
        RETURN NEW;
    END IF;

    SELECT count(*) INTO offending
    FROM attendance_records
    WHERE term_id = NEW.id
      AND times_present + times_absent <> NEW.times_school_opened;

    IF offending > 0 THEN
        RAISE EXCEPTION
            'cannot set times_school_opened to %: % attendance record(s) would no longer add up',
            NEW.times_school_opened, offending;
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""


def upgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS term_attendance_consistency ON terms")
    op.execute("DROP FUNCTION IF EXISTS check_term_attendance_consistency()")


def downgrade() -> None:
    op.execute(TERM_TRIGGER_FUNCTION)
    op.execute(
        """
        CREATE TRIGGER term_attendance_consistency
        BEFORE UPDATE ON terms
        FOR EACH ROW EXECUTE FUNCTION check_term_attendance_consistency()
        """
    )

"""The audit log (ARCHITECTURE.md §4.9).

Pulled forward from milestone 3, because §4.9 requires a row for **every failed
login** and every account creation — both milestone 2 events. Building auth
without it would mean shipping a known gap and backfilling nothing.

Rows are append-only. Nothing in the application updates or deletes one.
"""

import datetime as dt
import uuid
from typing import Any

from sqlalchemy import ForeignKey, Index, Text
from sqlalchemy.dialects.postgresql import INET, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, utc_now_column, uuid_pk


class AuditAction(str):
    """Action names, as plain strings rather than an enum.

    A database enum would need a migration for every new audited action, and
    §4.9's list grows with each milestone. The constants below are the names in
    use; they are a convenience, not a constraint.
    """

    LOGIN_SUCCEEDED = "login.succeeded"
    LOGIN_FAILED = "login.failed"
    LOGIN_LOCKED = "login.locked"
    LOGOUT = "logout"
    TOKEN_REFRESHED = "token.refreshed"
    TOKEN_REUSE_DETECTED = "token.reuse_detected"
    PASSWORD_CHANGED = "password.changed"
    USER_CREATED = "user.created"
    PASSWORD_RESET = "password.reset"
    SCHOOL_CREATED = "school.created"

    # Setup (milestone 5). §4.9 requires a row for every grading-scale and
    # marks-obtainable change; the rest of the setup surface is audited on the
    # same terms, because "who changed the current term" is the first question
    # asked when a class of results goes missing (docs/DECISIONS.md D40).
    SESSION_CREATED = "academic_session.created"
    SESSION_MADE_CURRENT = "academic_session.made_current"
    TERM_CREATED = "term.created"
    TERM_UPDATED = "term.updated"
    TERM_MADE_CURRENT = "term.made_current"
    ASSESSMENT_PERIOD_SAVED = "assessment_period.saved"
    MARKS_OBTAINABLE_SAVED = "marks_obtainable.saved"
    CLASS_CREATED = "class.created"
    HOUSE_CREATED = "house.created"
    SUBJECT_CREATED = "subject.created"
    SUBJECT_UPDATED = "subject.updated"
    CLASS_SUBJECTS_SET = "class_subjects.set"
    CLASS_SUBJECT_TEACHER_SET = "class_subject.teacher_set"
    CLASS_TEACHER_SET = "class.class_teacher_set"
    CLASS_ASSISTANT_ADDED = "class.assistant_class_teacher_added"
    CLASS_ASSISTANT_REMOVED = "class.assistant_class_teacher_removed"
    PUPIL_CREATED = "pupil.created"
    GUARDIAN_CHILDREN_SET = "guardian.children_set"
    GRADING_SCALE_CREATED = "grading_scale.created"
    GRADING_SCALE_ACTIVATED = "grading_scale.activated"
    NARRATIVE_SECTIONS_SAVED = "narrative_sections.saved"

    # Editing and deleting what setup created (docs/DECISIONS.md D121). A
    # delete records what was there in `before`, because afterwards nothing
    # else does.
    USER_UPDATED = "user.updated"
    USER_DELETED = "user.deleted"
    PUPIL_UPDATED = "pupil.updated"
    PUPIL_DELETED = "pupil.deleted"
    PUPIL_PROPOSED = "pupil.proposed"  # by a class teacher (D125)
    PUPIL_APPROVED = "pupil.approved"
    USER_REGISTERED = "user.registered"  # a parent signing themselves up (D126)
    USER_APPROVED = "user.approved"
    # An admin setting or removing a member of staff's card signature (D143).
    SIGNATURE_SET = "signature.set"
    SIGNATURE_REMOVED = "signature.removed"
    CLASS_UPDATED = "class.updated"
    CLASS_DELETED = "class.deleted"
    HOUSE_UPDATED = "house.updated"
    HOUSE_DELETED = "house.deleted"
    SESSION_UPDATED = "academic_session.updated"
    SESSION_DELETED = "academic_session.deleted"
    TERM_DELETED = "term.deleted"
    SUBJECT_DELETED = "subject.deleted"
    GRADING_SCALE_DELETED = "grading_scale.deleted"
    NARRATIVE_SECTION_DELETED = "narrative_section.deleted"
    COMMENT_BANK_ENTRY_UPDATED = "comment_bank.updated"
    COMMENT_BANK_ENTRY_DELETED = "comment_bank.deleted"
    NARRATIVE_SECTION_CREATED = "narrative_section.created"
    NARRATIVE_ASSIGNMENTS_SET = "narrative_assignments.set"
    COMMENT_BANK_ENTRY_CREATED = "comment_bank.created"

    # Score entry (milestone 6). One row per save of one class-subject's
    # sheet, carrying counts only — never a score (CLAUDE.md).
    SCORES_SAVED = "result_entries.saved"
    CLASS_TERM_STARTED = "class_term.started"
    AVERAGES_RECOMPUTED = "result_entries.averages_recomputed"

    # The narrative, attendance, growth and the class teacher's comment
    # (milestone 7). Counts and section codes only — a passage is a comment
    # about a named child.
    NARRATIVE_SAVED = "narrative_entries.saved"
    ATTENDANCE_SAVED = "attendance_records.saved"
    GROWTH_SAVED = "growth_records.saved"
    CLASS_TEACHER_COMMENTS_SAVED = "term_reports.class_teacher_comments_saved"
    # The early-years form's header lines (D128). A count, like the comments.
    EARLY_YEARS_DETAILS_SAVED = "term_reports.early_years_details_saved"

    # R14's transitions (milestone 8 submits; 9 returns and approves).
    CLASS_SUBMITTED = "class_term.submitted"
    CLASS_RETURNED = "class_term.returned"
    CLASS_APPROVED = "class_term.approved"
    HEAD_TEACHER_REMARKS_SAVED = "term_reports.head_teacher_remarks_saved"
    # §4.5: the one moment a grade is decided. Audited separately from the
    # approval itself so "which scale were these grades frozen against" has a
    # row of its own.
    GRADES_SNAPSHOTTED = "result_entries.grades_snapshotted"

    # Publication (milestone 10). §4.9 requires a row for every publish,
    # withhold and release, and for every change after approval.
    CLASS_PUBLISHED = "class.published"
    REPORT_WITHHELD = "term_report.withheld"
    REPORT_RELEASED = "term_report.released"
    ENTRY_EDITED_AFTER_PUBLICATION = "result_entries.edited_after_publication"
    # A8: the acknowledgement replaces the parent's signature and the
    # physical return of the card, so it is a record the school keeps.
    REPORT_ACKNOWLEDGED = "term_report.acknowledged"


class AuditLog(Base):
    __tablename__ = "audit_log"
    __table_args__ = (
        Index("ix_audit_log_entity", "entity_type", "entity_id", "created_at"),
        Index("ix_audit_log_school_created", "school_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    school_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("schools.id"), nullable=False)

    # Nullable: a failed login has no authenticated actor, and the whole point
    # of recording it is that we could not identify one.
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))

    action: Mapped[str] = mapped_column(Text, nullable=False)
    entity_type: Mapped[str] = mapped_column(Text, nullable=False)
    entity_id: Mapped[uuid.UUID | None] = mapped_column()

    # Never a password, a hash, a token or a score. services/audit.py is the
    # only writer, and it is where that is enforced.
    before: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    after: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    reason: Mapped[str | None] = mapped_column(Text)
    ip_address: Mapped[str | None] = mapped_column(INET)
    user_agent: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[dt.datetime] = utc_now_column(nullable=False)

    def __repr__(self) -> str:
        return f"<AuditLog {self.action} {self.entity_type}:{self.entity_id}>"

"""Academic structure: sessions, terms, assessment periods, classes, houses
(ARCHITECTURE.md §1.1, §4.2).

Every rule here, none in a router (CLAUDE.md rule 2). The rules are mostly
about coherence — a term that ends before it starts, two terms both claiming to
be current — and each one exists because the alternative is a wrong report card
that nobody can explain.
"""

import datetime as dt
import logging
import uuid
from collections.abc import Sequence

from sqlalchemy import case, delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.authz import scope
from app.models import (
    AcademicSession,
    AssessmentPeriod,
    AttendanceRecord,
    AuditAction,
    Class,
    ClassSubject,
    ClassTeacher,
    ClassTermState,
    ClassTermStatus,
    Enrollment,
    GrowthRecord,
    House,
    MarksObtainable,
    NarrativeEntry,
    NarrativeSectionAssignment,
    Pupil,
    ReportType,
    ResultEntry,
    Term,
    TermHalf,
    TermNumber,
    TermReport,
    User,
)
from app.services import audit
from app.services.errors import Conflict, Invalid
from app.services.removal import Dependent, refuse_if_in_use
from app.services.support import all_of, integrity_guard, one_or_404

logger = logging.getLogger(__name__)

# Fields recorded in the audit log. Named explicitly — see audit.snapshot.
SESSION_FIELDS = ("name", "starts_on", "ends_on", "is_current")
TERM_FIELDS = (
    "academic_session_id",
    "number",
    "starts_on",
    "ends_on",
    "times_school_opened",
    "next_resumption_on",
    "card_return_on",
    "is_current",
)
PERIOD_FIELDS = ("term_id", "half", "opens_on", "closes_on")
CLASS_FIELDS = ("name", "level_order", "is_active", "report_type")

# Chronological, which the enum's own alphabetical order is not.
TERM_ORDER = case(
    {TermNumber.FIRST: 1, TermNumber.SECOND: 2, TermNumber.THIRD: 3},
    value=Term.number,
)


def _check_range(starts_on: dt.date, ends_on: dt.date, what: str) -> None:
    if starts_on >= ends_on:
        raise Invalid(f"The {what} must start before it ends.")


# ---------------------------------------------------------------------------
# Academic sessions
# ---------------------------------------------------------------------------


async def list_sessions(db: AsyncSession, actor: User) -> Sequence[AcademicSession]:
    return await all_of(
        db, scope.scoped_academic_sessions(actor).order_by(AcademicSession.starts_on.desc())
    )


async def get_session_record(
    db: AsyncSession, actor: User, session_id: uuid.UUID
) -> AcademicSession:
    return await one_or_404(
        db,
        scope.scoped_academic_sessions(actor).where(AcademicSession.id == session_id),
        "academic session",
    )


async def create_session(
    db: AsyncSession,
    actor: User,
    *,
    name: str,
    starts_on: dt.date,
    ends_on: dt.date,
    is_current: bool = False,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> AcademicSession:
    _check_range(starts_on, ends_on, "session")

    record = AcademicSession(
        school_id=actor.school_id,
        name=name.strip(),
        starts_on=starts_on,
        ends_on=ends_on,
        is_current=False,
    )
    db.add(record)

    async with integrity_guard(db, "A session with that name already exists."):
        await db.flush()

    await audit.record(
        db,
        school_id=actor.school_id,
        actor_id=actor.id,
        action=AuditAction.SESSION_CREATED,
        entity_type="academic_session",
        entity_id=record.id,
        after=audit.snapshot(record, SESSION_FIELDS),
        ip_address=ip_address,
        user_agent=user_agent,
    )

    if is_current:
        await _make_session_current(db, actor, record, ip_address, user_agent)

    await db.commit()
    await db.refresh(record)
    return record


async def make_session_current(
    db: AsyncSession,
    actor: User,
    session_id: uuid.UUID,
    *,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> AcademicSession:
    record = await get_session_record(db, actor, session_id)
    await _make_session_current(db, actor, record, ip_address, user_agent)
    await db.commit()
    await db.refresh(record)
    return record


async def _make_session_current(
    db: AsyncSession,
    actor: User,
    record: AcademicSession,
    ip_address: str | None,
    user_agent: str | None,
) -> None:
    """Promote one session and demote every other, in one statement.

    Exactly one session may be current, because `scope.current_session_id`
    resolves it with `LIMIT 1` — two current sessions would not fail, they
    would silently pick one, and half the portal would scope itself to last
    year. Enforced here rather than by a unique index so the demotion is part
    of the same transaction as the promotion; a partial unique index would
    reject the intermediate state where both are briefly true.
    """
    await db.execute(
        update(AcademicSession)
        .where(
            AcademicSession.school_id == actor.school_id,
            AcademicSession.id != record.id,
            AcademicSession.is_current.is_(True),
        )
        .values(is_current=False)
    )
    record.is_current = True

    # A current term in a session that is no longer current leaves the two
    # pointers disagreeing. Demote it; the admin picks the new term.
    await db.execute(
        update(Term)
        .where(
            Term.school_id == actor.school_id,
            Term.academic_session_id != record.id,
            Term.is_current.is_(True),
        )
        .values(is_current=False)
    )

    await audit.record(
        db,
        school_id=actor.school_id,
        actor_id=actor.id,
        action=AuditAction.SESSION_MADE_CURRENT,
        entity_type="academic_session",
        entity_id=record.id,
        after={"name": record.name, "is_current": True},
        ip_address=ip_address,
        user_agent=user_agent,
    )


# ---------------------------------------------------------------------------
# Terms and assessment periods
# ---------------------------------------------------------------------------


async def list_terms(
    db: AsyncSession, actor: User, *, academic_session_id: uuid.UUID | None = None
) -> Sequence[Term]:
    stmt = scope.scoped_terms(actor)
    if academic_session_id is not None:
        stmt = stmt.where(Term.academic_session_id == academic_session_id)
    return await all_of(db, stmt.order_by(TERM_ORDER))


async def get_term(db: AsyncSession, actor: User, term_id: uuid.UUID) -> Term:
    return await one_or_404(db, scope.scoped_terms(actor).where(Term.id == term_id), "term")


async def create_term(
    db: AsyncSession,
    actor: User,
    *,
    academic_session_id: uuid.UUID,
    number: TermNumber,
    starts_on: dt.date,
    ends_on: dt.date,
    times_school_opened: int | None = None,
    next_resumption_on: dt.date | None = None,
    card_return_on: dt.date | None = None,
    is_current: bool = False,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> Term:
    """Create a term **and both of its assessment periods**.

    §1.1 states the two halves as a fact about the domain, not a choice an
    admin makes: "each term has two assessment periods … this is the single
    most important structural fact about this system". Creating them with the
    term means a term can never exist in a state where a teacher has nowhere
    to enter scores. Their dates are set afterwards through
    `save_assessment_period`.
    """
    academic = await get_session_record(db, actor, academic_session_id)

    _check_range(starts_on, ends_on, "term")
    if starts_on < academic.starts_on or ends_on > academic.ends_on:
        raise Invalid(
            f"A term must fall inside its session, which runs from "
            f"{academic.starts_on.isoformat()} to {academic.ends_on.isoformat()}."
        )

    record = Term(
        school_id=actor.school_id,
        academic_session_id=academic.id,
        number=number,
        starts_on=starts_on,
        ends_on=ends_on,
        times_school_opened=times_school_opened,
        next_resumption_on=next_resumption_on,
        card_return_on=card_return_on,
        is_current=False,
    )
    db.add(record)

    async with integrity_guard(db, "That term already exists for this session."):
        await db.flush()

    for half in TermHalf:
        db.add(AssessmentPeriod(school_id=actor.school_id, term_id=record.id, half=half))

    await audit.record(
        db,
        school_id=actor.school_id,
        actor_id=actor.id,
        action=AuditAction.TERM_CREATED,
        entity_type="term",
        entity_id=record.id,
        after=audit.snapshot(record, TERM_FIELDS),
        ip_address=ip_address,
        user_agent=user_agent,
    )

    if is_current:
        await _make_term_current(db, actor, record, ip_address, user_agent)

    await db.commit()
    await db.refresh(record)
    return record


async def update_term(
    db: AsyncSession,
    actor: User,
    term_id: uuid.UUID,
    *,
    changes: dict[str, object],
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> Term:
    """Patch a term's dates and calendar figures.

    `times_school_opened` is the reason this endpoint exists: R9 measures
    attendance against it, and it is rarely known on the day the term is
    created.
    """
    record = await get_term(db, actor, term_id)
    before = audit.snapshot(record, TERM_FIELDS)

    make_current = changes.pop("is_current", None)

    opened = changes.get("times_school_opened")
    if opened is not None and opened != record.times_school_opened:
        await _check_attendance_still_adds_up(db, actor, record, opened)

    for field, value in changes.items():
        setattr(record, field, value)

    _check_range(record.starts_on, record.ends_on, "term")
    academic = await get_session_record(db, actor, record.academic_session_id)
    if record.starts_on < academic.starts_on or record.ends_on > academic.ends_on:
        raise Invalid(
            f"A term must fall inside its session, which runs from "
            f"{academic.starts_on.isoformat()} to {academic.ends_on.isoformat()}."
        )
    if record.times_school_opened is not None and record.times_school_opened < 0:
        raise Invalid("Times school opened cannot be negative.")

    await _check_periods_within_term(db, actor, record)

    await audit.record(
        db,
        school_id=actor.school_id,
        actor_id=actor.id,
        action=AuditAction.TERM_UPDATED,
        entity_type="term",
        entity_id=record.id,
        before=before,
        after=audit.snapshot(record, TERM_FIELDS),
        ip_address=ip_address,
        user_agent=user_agent,
    )

    if make_current:
        await _make_term_current(db, actor, record, ip_address, user_agent)

    await db.commit()
    await db.refresh(record)
    return record


async def make_term_current(
    db: AsyncSession,
    actor: User,
    term_id: uuid.UUID,
    *,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> Term:
    record = await get_term(db, actor, term_id)
    await _make_term_current(db, actor, record, ip_address, user_agent)
    await db.commit()
    await db.refresh(record)
    return record


async def _make_term_current(
    db: AsyncSession,
    actor: User,
    record: Term,
    ip_address: str | None,
    user_agent: str | None,
) -> None:
    """Promote one term and demote the rest, school-wide.

    Refuses a term outside the current session rather than quietly switching
    the session too. Two pointers, two deliberate acts: an admin who meant to
    move the whole school into next year should say so, because that changes
    which classes, enrolments and teaching assignments the portal resolves.
    """
    academic = await get_session_record(db, actor, record.academic_session_id)
    if not academic.is_current:
        raise Conflict(
            f"{academic.name} is not the current session. Make it current first, then set the term."
        )

    await db.execute(
        update(Term)
        .where(
            Term.school_id == actor.school_id,
            Term.id != record.id,
            Term.is_current.is_(True),
        )
        .values(is_current=False)
    )
    record.is_current = True

    await audit.record(
        db,
        school_id=actor.school_id,
        actor_id=actor.id,
        action=AuditAction.TERM_MADE_CURRENT,
        entity_type="term",
        entity_id=record.id,
        after={"number": record.number.value, "is_current": True},
        ip_address=ip_address,
        user_agent=user_agent,
    )


async def list_assessment_periods(
    db: AsyncSession, actor: User, term_id: uuid.UUID
) -> Sequence[AssessmentPeriod]:
    await get_term(db, actor, term_id)
    return await all_of(
        db,
        scope.scoped_assessment_periods(actor)
        .where(AssessmentPeriod.term_id == term_id)
        .order_by(
            case({TermHalf.FIRST_HALF: 1, TermHalf.SECOND_HALF: 2}, value=AssessmentPeriod.half)
        ),
    )


async def save_assessment_period(
    db: AsyncSession,
    actor: User,
    term_id: uuid.UUID,
    *,
    half: TermHalf,
    opens_on: dt.date | None,
    closes_on: dt.date | None,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> tuple[AssessmentPeriod, bool]:
    """Set one half term's window, creating the row if it is missing.

    An upsert keyed on `half` rather than a plain insert, because the two rows
    already exist — `create_term` makes them — so the only thing a POST here
    can mean is "these are the dates". Returns whether a row was created, so
    the router can answer 201 or 200 honestly.
    """
    term = await get_term(db, actor, term_id)

    if opens_on and closes_on and opens_on > closes_on:
        raise Invalid("A half term must open before it closes.")

    for label, value in (("opens_on", opens_on), ("closes_on", closes_on)):
        if value is not None and not (term.starts_on <= value <= term.ends_on):
            raise Invalid(
                f"The half term's {label.replace('_', ' ')} must fall inside the term, "
                f"which runs from {term.starts_on.isoformat()} to {term.ends_on.isoformat()}."
            )

    record = await db.scalar(
        scope.scoped_assessment_periods(actor).where(
            AssessmentPeriod.term_id == term_id, AssessmentPeriod.half == half
        )
    )
    created = record is None
    before = None if created else audit.snapshot(record, PERIOD_FIELDS)

    if record is None:
        record = AssessmentPeriod(school_id=actor.school_id, term_id=term_id, half=half)
        db.add(record)

    record.opens_on = opens_on
    record.closes_on = closes_on

    async with integrity_guard(db, "That half term already exists for this term."):
        await db.flush()

    await audit.record(
        db,
        school_id=actor.school_id,
        actor_id=actor.id,
        action=AuditAction.ASSESSMENT_PERIOD_SAVED,
        entity_type="assessment_period",
        entity_id=record.id,
        before=before,
        after=audit.snapshot(record, PERIOD_FIELDS),
        ip_address=ip_address,
        user_agent=user_agent,
    )
    await db.commit()
    await db.refresh(record)
    return record, created


async def _check_attendance_still_adds_up(
    db: AsyncSession, actor: User, term: Term, opened: int
) -> None:
    """R9 from the term's side (docs/DECISIONS.md D133).

    The figure may change after attendance is in: attendance that no longer
    adds up is flagged on the class's progress page and blocks submission
    until the class teacher corrects it. The one refusal is a class already
    submitted or approved, whose attendance nobody can correct any more (R14).
    """
    locked = (ClassTermState.SUBMITTED, ClassTermState.APPROVED)
    classes = await db.scalar(
        select(func.count(func.distinct(Enrollment.class_id)))
        .select_from(AttendanceRecord)
        .join(
            Enrollment,
            (Enrollment.pupil_id == AttendanceRecord.pupil_id)
            & (Enrollment.academic_session_id == term.academic_session_id),
        )
        .join(
            ClassTermStatus,
            (ClassTermStatus.class_id == Enrollment.class_id)
            & (ClassTermStatus.term_id == term.id),
        )
        .where(
            AttendanceRecord.school_id == actor.school_id,
            AttendanceRecord.term_id == term.id,
            AttendanceRecord.times_present + AttendanceRecord.times_absent != opened,
            ClassTermStatus.state.in_(locked),
        )
    )
    if classes:
        raise Conflict(
            f"{classes} class(es) already submitted or approved this term have attendance "
            f"that adds up to {term.times_school_opened}, so it can't change to {opened}. "
            "The head teacher returns a submitted class so it can be corrected."
        )


async def _check_periods_within_term(db: AsyncSession, actor: User, term: Term) -> None:
    """Refuse a term whose new dates would exclude its own half terms."""
    periods = await all_of(
        db, scope.scoped_assessment_periods(actor).where(AssessmentPeriod.term_id == term.id)
    )
    for period in periods:
        for value in (period.opens_on, period.closes_on):
            if value is not None and not (term.starts_on <= value <= term.ends_on):
                raise Invalid(
                    "These term dates would leave a half term's window outside the term. "
                    "Adjust the half term dates first."
                )


# ---------------------------------------------------------------------------
# Classes and houses
# ---------------------------------------------------------------------------


async def list_classes(
    db: AsyncSession, actor: User, *, include_inactive: bool = False
) -> Sequence[Class]:
    stmt = scope.scoped_classes(actor)
    if not include_inactive:
        stmt = stmt.where(Class.is_active.is_(True))
    return await all_of(db, stmt.order_by(Class.level_order, Class.name))


async def get_class(db: AsyncSession, actor: User, class_id: uuid.UUID) -> Class:
    return await one_or_404(db, scope.scoped_classes(actor).where(Class.id == class_id), "class")


async def create_class(
    db: AsyncSession,
    actor: User,
    *,
    name: str,
    level_order: int,
    report_type: ReportType = ReportType.PRIMARY,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> Class:
    record = Class(
        school_id=actor.school_id,
        name=name.strip(),
        level_order=level_order,
        report_type=report_type,
    )
    db.add(record)
    if report_type is ReportType.EARLY_YEARS:
        await _ensure_early_years_sections(db, actor)

    async with integrity_guard(db, "A class with that name already exists."):
        await db.flush()

    await audit.record(
        db,
        school_id=actor.school_id,
        actor_id=actor.id,
        action=AuditAction.CLASS_CREATED,
        entity_type="class",
        entity_id=record.id,
        after=audit.snapshot(record, CLASS_FIELDS),
        ip_address=ip_address,
        user_agent=user_agent,
    )
    await db.commit()
    await db.refresh(record)
    return record


async def list_houses(db: AsyncSession, actor: User) -> Sequence[House]:
    return await all_of(db, scope.scoped_houses(actor).order_by(House.name))


async def create_house(
    db: AsyncSession,
    actor: User,
    *,
    name: str,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> House:
    record = House(school_id=actor.school_id, name=name.strip())
    db.add(record)

    async with integrity_guard(db, "A house with that name already exists."):
        await db.flush()

    await audit.record(
        db,
        school_id=actor.school_id,
        actor_id=actor.id,
        action=AuditAction.HOUSE_CREATED,
        entity_type="house",
        entity_id=record.id,
        after={"name": record.name},
        ip_address=ip_address,
        user_agent=user_agent,
    )
    await db.commit()
    await db.refresh(record)
    return record


async def resolve_session_id(
    db: AsyncSession, actor: User, academic_session_id: uuid.UUID | None
) -> uuid.UUID:
    """The session to act in: the one named, or the school's current one.

    Refuses to guess when no session is current. Silently falling back to the
    most recent would attach a class's subject list, a pupil's enrolment or a
    class teacher to the wrong year, and nobody would notice until the cards
    printed.

    One implementation, used by every service that takes an optional
    `academic_session_id`, because "which year is this?" must not have two
    answers.
    """
    if academic_session_id is not None:
        return (await get_session_record(db, actor, academic_session_id)).id

    current = await current_session_or_none(db, actor)
    if current is None:
        raise Conflict("No academic session is current. Create one and make it current first.")
    return current.id


async def current_session_or_none(db: AsyncSession, actor: User) -> AcademicSession | None:
    return await db.scalar(
        scope.scoped_academic_sessions(actor).where(AcademicSession.is_current.is_(True))
    )


async def current_term_or_none(db: AsyncSession, actor: User) -> Term | None:
    return await db.scalar(scope.scoped_terms(actor).where(Term.is_current.is_(True)))


# ---------------------------------------------------------------------------
# Editing and deleting (docs/DECISIONS.md D121)
#
# A delete goes through only when nothing depends on the record yet. Once a
# record has history, it is retired instead, so last term's cards keep their
# meaning.
# ---------------------------------------------------------------------------


def _count(model: type, *where: object):
    return select(func.count()).select_from(model).where(*where)


async def update_session(
    db: AsyncSession,
    actor: User,
    session_id: uuid.UUID,
    *,
    changes: dict[str, object],
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> AcademicSession:
    """Rename a session or move its dates, keeping every term inside them."""
    record = await get_session_record(db, actor, session_id)
    before = audit.snapshot(record, SESSION_FIELDS)

    for field, value in changes.items():
        setattr(record, field, value.strip() if isinstance(value, str) else value)
    if not record.name:
        raise Invalid("Give the session a name, such as 2026/2027.")
    _check_range(record.starts_on, record.ends_on, "session")

    terms = await all_of(db, scope.scoped_terms(actor).where(Term.academic_session_id == record.id))
    if any(term.starts_on < record.starts_on or term.ends_on > record.ends_on for term in terms):
        raise Invalid(
            "These dates would leave a term outside the session. Adjust the term dates first."
        )

    async with integrity_guard(db, "A session with that name already exists."):
        await db.flush()

    await audit.record(
        db,
        school_id=actor.school_id,
        actor_id=actor.id,
        action=AuditAction.SESSION_UPDATED,
        entity_type="academic_session",
        entity_id=record.id,
        before=before,
        after=audit.snapshot(record, SESSION_FIELDS),
        ip_address=ip_address,
        user_agent=user_agent,
    )
    await db.commit()
    await db.refresh(record)
    return record


async def delete_session(
    db: AsyncSession,
    actor: User,
    session_id: uuid.UUID,
    *,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> None:
    """Delete a session nothing has been set up in yet."""
    record = await get_session_record(db, actor, session_id)
    if record.is_current:
        raise Conflict(f"{record.name} is the current session. Make another session current first.")

    await refuse_if_in_use(
        db,
        thing=f"The {record.name} session",
        dependents=[
            Dependent("term", "terms", _count(Term, Term.academic_session_id == record.id)),
            Dependent(
                "enrolment",
                "enrolments",
                _count(Enrollment, Enrollment.academic_session_id == record.id),
            ),
            Dependent(
                "class subject",
                "class subjects",
                _count(ClassSubject, ClassSubject.academic_session_id == record.id),
            ),
            Dependent(
                "class teacher",
                "class teachers",
                _count(ClassTeacher, ClassTeacher.academic_session_id == record.id),
            ),
            Dependent(
                "narrative assignment",
                "narrative assignments",
                _count(
                    NarrativeSectionAssignment,
                    NarrativeSectionAssignment.academic_session_id == record.id,
                ),
            ),
        ],
        instead="Delete its terms and remove what was set up in it first.",
    )

    before = audit.snapshot(record, SESSION_FIELDS)
    await db.delete(record)
    async with integrity_guard(db, "Something now depends on this session, so it was kept."):
        await db.flush()

    await audit.record(
        db,
        school_id=actor.school_id,
        actor_id=actor.id,
        action=AuditAction.SESSION_DELETED,
        entity_type="academic_session",
        entity_id=session_id,
        before=before,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    await db.commit()


async def delete_term(
    db: AsyncSession,
    actor: User,
    term_id: uuid.UUID,
    *,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> None:
    """Delete a term nothing has been recorded in yet.

    Its two half terms and their marks obtainable go with it: they are the
    term's own configuration, made with it by `create_term`.
    """
    record = await get_term(db, actor, term_id)
    if record.is_current:
        raise Conflict("This is the current term. Make another term current first.")

    periods = select(AssessmentPeriod.id).where(AssessmentPeriod.term_id == record.id)
    await refuse_if_in_use(
        db,
        thing="This term",
        dependents=[
            Dependent(
                "score",
                "scores",
                _count(ResultEntry, ResultEntry.assessment_period_id.in_(periods)),
            ),
            Dependent(
                "written passage",
                "written passages",
                _count(NarrativeEntry, NarrativeEntry.term_id == record.id),
            ),
            Dependent(
                "attendance record",
                "attendance records",
                _count(AttendanceRecord, AttendanceRecord.term_id == record.id),
            ),
            Dependent(
                "growth record",
                "growth records",
                _count(GrowthRecord, GrowthRecord.term_id == record.id),
            ),
            Dependent(
                "class in review",
                "classes in review",
                _count(ClassTermStatus, ClassTermStatus.term_id == record.id),
            ),
            Dependent(
                "report card", "report cards", _count(TermReport, TermReport.term_id == record.id)
            ),
        ],
        instead="A term with results can't be removed; its cards must stay as they were.",
    )

    before = audit.snapshot(record, TERM_FIELDS)
    await db.execute(
        delete(MarksObtainable).where(MarksObtainable.assessment_period_id.in_(periods))
    )
    await db.delete(record)  # the half terms cascade
    async with integrity_guard(db, "Something now depends on this term, so it was kept."):
        await db.flush()

    await audit.record(
        db,
        school_id=actor.school_id,
        actor_id=actor.id,
        action=AuditAction.TERM_DELETED,
        entity_type="term",
        entity_id=term_id,
        before=before,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    await db.commit()


async def update_class(
    db: AsyncSession,
    actor: User,
    class_id: uuid.UUID,
    *,
    changes: dict[str, object],
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> Class:
    """Rename, reorder, deactivate or reactivate a class, or change its report.

    The report type (D128) changes only while no term of the class has been
    submitted: a submitted, approved or published report was written for one
    form, and reprinting it on the other would show a parent a different
    document from the one the school approved.
    """
    record = await get_class(db, actor, class_id)
    before = audit.snapshot(record, CLASS_FIELDS)

    if changes.get("report_type", "") is None:
        changes = {key: value for key, value in changes.items() if key != "report_type"}
    new_type = changes.get("report_type")
    if new_type is not None and new_type != record.report_type:
        decided = await db.scalar(
            scope.scoped_class_term_status(actor)
            .where(
                ClassTermStatus.class_id == record.id,
                ClassTermStatus.state.in_([ClassTermState.SUBMITTED, ClassTermState.APPROVED]),
            )
            .limit(1)
        )
        if decided is not None:
            raise Conflict(
                f"{record.name} already has results submitted or approved on its current "
                "report, so its report type can't change. Create a new class instead."
            )
        if new_type == ReportType.EARLY_YEARS:
            await _ensure_early_years_sections(db, actor)

    for field, value in changes.items():
        setattr(record, field, value.strip() if isinstance(value, str) else value)
    if not record.name:
        raise Invalid("Give the class a name.")

    async with integrity_guard(db, "A class with that name already exists."):
        await db.flush()

    await audit.record(
        db,
        school_id=actor.school_id,
        actor_id=actor.id,
        action=AuditAction.CLASS_UPDATED,
        entity_type="class",
        entity_id=record.id,
        before=before,
        after=audit.snapshot(record, CLASS_FIELDS),
        ip_address=ip_address,
        user_agent=user_agent,
    )
    await db.commit()
    await db.refresh(record)
    return record


async def delete_class(
    db: AsyncSession,
    actor: User,
    class_id: uuid.UUID,
    *,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> None:
    """Delete a class no pupil has been enrolled in and nothing recorded for.

    Its subject list, teachers and narrative assignments go with it: they are
    the class's own setup, and mean nothing without it.
    """
    record = await get_class(db, actor, class_id)
    offerings = select(ClassSubject.id).where(ClassSubject.class_id == record.id)
    await refuse_if_in_use(
        db,
        thing=f"{record.name}",
        dependents=[
            Dependent(
                "enrolled pupil",
                "enrolled pupils",
                _count(Enrollment, Enrollment.class_id == record.id),
            ),
            Dependent(
                "score", "scores", _count(ResultEntry, ResultEntry.class_subject_id.in_(offerings))
            ),
            Dependent(
                "term in review",
                "terms in review",
                _count(ClassTermStatus, ClassTermStatus.class_id == record.id),
            ),
            Dependent(
                "report card",
                "report cards",
                _count(TermReport, TermReport.class_id == record.id),
            ),
        ],
        instead="Deactivate it instead.",
    )

    before = audit.snapshot(record, CLASS_FIELDS)
    for model, column in (
        (NarrativeSectionAssignment, NarrativeSectionAssignment.class_id),
        (ClassTeacher, ClassTeacher.class_id),
        (MarksObtainable, MarksObtainable.class_id),
        (ClassSubject, ClassSubject.class_id),  # teaching assignments cascade
    ):
        await db.execute(delete(model).where(column == record.id))
    await db.delete(record)
    async with integrity_guard(db, "Something now depends on this class, so it was kept."):
        await db.flush()

    await audit.record(
        db,
        school_id=actor.school_id,
        actor_id=actor.id,
        action=AuditAction.CLASS_DELETED,
        entity_type="class",
        entity_id=class_id,
        before=before,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    await db.commit()


async def get_house(db: AsyncSession, actor: User, house_id: uuid.UUID) -> House:
    return await one_or_404(db, scope.scoped_houses(actor).where(House.id == house_id), "house")


async def update_house(
    db: AsyncSession,
    actor: User,
    house_id: uuid.UUID,
    *,
    name: str,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> House:
    record = await get_house(db, actor, house_id)
    before = {"name": record.name}
    record.name = name.strip()
    if not record.name:
        raise Invalid("Give the house a name.")

    async with integrity_guard(db, "A house with that name already exists."):
        await db.flush()

    await audit.record(
        db,
        school_id=actor.school_id,
        actor_id=actor.id,
        action=AuditAction.HOUSE_UPDATED,
        entity_type="house",
        entity_id=record.id,
        before=before,
        after={"name": record.name},
        ip_address=ip_address,
        user_agent=user_agent,
    )
    await db.commit()
    await db.refresh(record)
    return record


async def delete_house(
    db: AsyncSession,
    actor: User,
    house_id: uuid.UUID,
    *,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> None:
    record = await get_house(db, actor, house_id)
    await refuse_if_in_use(
        db,
        thing=f"{record.name} house",
        dependents=[Dependent("pupil", "pupils", _count(Pupil, Pupil.house_id == record.id))],
        instead="Move its pupils to another house first.",
    )

    before = {"name": record.name}
    await db.delete(record)
    async with integrity_guard(db, "A pupil now belongs to this house, so it was kept."):
        await db.flush()

    await audit.record(
        db,
        school_id=actor.school_id,
        actor_id=actor.id,
        action=AuditAction.HOUSE_DELETED,
        entity_type="house",
        entity_id=house_id,
        before=before,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    await db.commit()


async def _ensure_early_years_sections(db: AsyncSession, actor: User) -> None:
    """The form's sections, the first time any class is early years (D128).

    Imported here rather than at the top: `early_years` reaches `results`,
    which imports this module.
    """
    from app.services import early_years

    await early_years.ensure_standard_sections(db, actor)

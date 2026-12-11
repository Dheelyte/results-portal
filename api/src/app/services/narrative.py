"""Narrative sections, who writes them, and the phrase bank
(ARCHITECTURE.md §1.4, §4.6).

Sixteen written passages per pupil per term — seven curriculum areas under
"Area of Curriculum", then B through J (D27 corrected an earlier count of
seventeen). For a class of thirty that is **480 passages** falling to one
class teacher, which is why §4.6 calls the comment bank core rather than
optional, and why this module manages it in the same place as the sections it
is scoped to.

Authorship is data, not code (B1, D15): a section may be assigned to a
specialist for a given class, and where no assignment exists the class teacher
writes it. That default is what keeps the common case free of configuration —
`policy.can_write_narrative` needs no list of which sections are specialist.

**Subject passages (D130).** The curriculum block is one passage per subject
the class is taught, written by that subject's teacher for the class. Each
scored subject has one section (`subject_id` set) for the whole school; which
of them a class writes comes from its subject list, so `class_sections`, not
the section table alone, says what a class's card holds.

Two halves, in one module because they are the same subject matter: the admin
half — sections, authorship, phrases — and from milestone 7 the writing
itself, below the second rule.
"""

import logging
import re
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.authz import policy, scope
from app.models import (
    AuditAction,
    Class,
    ClassSubject,
    ClassTermState,
    CommentBank,
    Enrollment,
    NarrativeEntry,
    NarrativeSection,
    NarrativeSectionAssignment,
    Pupil,
    ReportType,
    Subject,
    TeachingAssignment,
    Term,
    User,
)
from app.services import academic, audit, early_years, results, workflow
from app.services.errors import Invalid, NotFound, NotPermitted, RowErrors
from app.services.removal import Dependent, refuse_if_in_use
from app.services.support import all_of, has_text, integrity_guard, one_or_404, rows_of

logger = logging.getLogger(__name__)

SECTION_FIELDS = ("code", "label", "group_label", "display_order", "is_active")

# Comment bank scopes that are not a narrative section (§4.6): the two
# free-text comments in the card's footer.
FOOTER_SCOPES = frozenset({"class_teacher", "head_teacher"})

# A ceiling on one passage, so a section cannot become a document the card
# has no room for. Not in the specification: the card's assessment pages give
# each section a few lines, and §9's layout has to fit sixteen of them on two
# pages (§14 A20). Generous rather than tight — the limit exists to catch a
# paste accident, not to ration what a teacher says about a child.
MAX_PASSAGE_LENGTH = 2000

# Where the subjects' passages print when a school has no curriculum heading
# yet (D130): block A, as the card has always had it.
SUBJECT_GROUP_LABEL = "Area of Curriculum"
SUBJECT_LETTER = "A"


@dataclass(frozen=True)
class SectionInput:
    code: str
    label: str
    group_label: str | None
    display_order: int
    is_active: bool


async def list_sections(
    db: AsyncSession,
    actor: User,
    *,
    include_inactive: bool = True,
    report_type: ReportType = ReportType.PRIMARY,
) -> Sequence[NarrativeSection]:
    """One report's sections in card order (D128: each report has its own)."""
    stmt = scope.scoped_narrative_sections(actor).where(NarrativeSection.report_type == report_type)
    if not include_inactive:
        stmt = stmt.where(NarrativeSection.is_active.is_(True))
    return await all_of(db, stmt.order_by(NarrativeSection.display_order))


async def save_sections(
    db: AsyncSession,
    actor: User,
    *,
    sections: Sequence[SectionInput],
    report_type: ReportType = ReportType.PRIMARY,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> Sequence[NarrativeSection]:
    """Upsert one report's narrative sections, keyed on `code`.

    A bulk PUT, because reordering is the common edit and one section's order
    only means anything relative to the others.

    Sections are retired with `is_active = false`, never deleted: a term's
    `narrative_entries` point at them, and last term's card has to keep saying
    what it said. N7 may yet reduce the sixteen, and this is how — without a
    migration and without losing history.
    """
    if not sections:
        raise Invalid("Send at least one section.")

    codes = [section.code.strip() for section in sections]
    if "" in codes:
        raise Invalid("Every section needs a code.")
    duplicates = sorted({code for code in codes if codes.count(code) > 1})
    if duplicates:
        raise Invalid(f"Section code {', '.join(duplicates)} appears twice.")

    for section in sections:
        if not section.label.strip():
            raise Invalid(f"Section {section.code} needs a label — it prints on the card.")

    existing = {
        record.code: record for record in await list_sections(db, actor, report_type=report_type)
    }
    before = {code: audit.snapshot(record, SECTION_FIELDS) for code, record in existing.items()}

    for section in sections:
        code = section.code.strip()
        record = existing.get(code)
        if record is not None and record.subject_id is not None:
            if section.label.strip() != record.label:
                refuse_if_subject_section(record, "renamed")
            if not section.is_active:
                refuse_if_subject_section(record, "retired")
        if record is None:
            record = NarrativeSection(
                school_id=actor.school_id,
                code=code,
                label="",
                display_order=0,
                report_type=report_type,
            )
            db.add(record)
        record.label = section.label.strip()
        record.group_label = (section.group_label or "").strip() or None
        record.display_order = section.display_order
        record.is_active = section.is_active

    async with integrity_guard(db, "Two sections cannot share a code."):
        await db.flush()

    await audit.record(
        db,
        school_id=actor.school_id,
        actor_id=actor.id,
        action=AuditAction.NARRATIVE_SECTIONS_SAVED,
        entity_type="narrative_section",
        before={"sections": before},
        after={
            "sections": {
                section.code.strip(): {
                    "label": section.label.strip(),
                    "display_order": section.display_order,
                    "is_active": section.is_active,
                }
                for section in sections
            }
        },
        ip_address=ip_address,
        user_agent=user_agent,
    )
    await db.commit()
    return await list_sections(db, actor, report_type=report_type)


def _letter_of(code: str) -> str:
    """The block a section prints in: "A.english_language_arts" → "A", "B" → "B"."""
    return code.split(".", 1)[0]


def _slug(label: str) -> str:
    slug = "".join(char if char.isalnum() else "_" for char in label.lower())
    return "_".join(part for part in slug.split("_") if part) or "section"


async def add_section(
    db: AsyncSession,
    actor: User,
    *,
    label: str,
    group_label: str | None = None,
    report_type: ReportType = ReportType.PRIMARY,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> NarrativeSection:
    """Add one section, choosing its code and its place on the card.

    The code is not the admin's to pick, because the card prints it:
    `card.html` heads an ungrouped section "K. Label" and a group
    "A) Area of Curriculum", taking the letter from the code. So:

    - **Under an existing group** — the group's letter, `A.<slug>`, placed
      after the group's last section, so it prints inside that block.
    - **Under a new group, or none** — the next unused letter, at the end.

    Letters already used by a retired section are skipped: last term's card
    still prints that letter with its old meaning.

    An early-years section (D128) prints no letter, so it takes an `EY.` code
    and goes at the end of its heading, or at the end of the form.
    """
    label = label.strip()
    group = (group_label or "").strip() or None
    if not label:
        raise Invalid("A section needs a label — it prints on the card.")

    sections = list(await list_sections(db, actor, report_type=report_type))
    # Codes are unique across the school, not per report.
    codes = set(
        await all_of(
            db, scope.scoped_narrative_sections(actor).with_only_columns(NarrativeSection.code)
        )
    )

    members = [
        section
        for section in sections
        if group and section.group_label and section.group_label.casefold() == group.casefold()
    ]
    if report_type is ReportType.EARLY_YEARS:
        letter = ""
        if members:
            group = members[-1].group_label
            position = sections.index(members[-1]) + 1
        else:
            position = len(sections)
    elif members:
        letter = _letter_of(members[-1].code)
        group = members[-1].group_label  # the spelling the card already prints
        position = sections.index(members[-1]) + 1
    else:
        used = {_letter_of(code) for code in codes}
        free = [char for char in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" if char not in used]
        if not free:
            raise Invalid("Every letter from A to Z is already used by a section.")
        letter = free[0]
        position = len(sections)

    if report_type is ReportType.EARLY_YEARS:
        code = early_years.section_code(label, group, codes)
    elif group:
        base = f"{letter}.{_slug(label)}"
        code, suffix = base, 2
        while code in codes:
            code, suffix = f"{base}_{suffix}", suffix + 1
    else:
        code = letter

    if any(
        section.label.casefold() == label.casefold() and section.group_label == group
        for section in sections
    ):
        raise Invalid(f"There is already a section called {label!r} there.")

    record = NarrativeSection(
        school_id=actor.school_id,
        code=code,
        label=label,
        group_label=group,
        display_order=0,
        report_type=report_type,
    )
    db.add(record)
    sections.insert(position, record)
    # Renumbered from zero: inserting into a block must push everything after
    # it down, and an order only means anything relative to the others.
    for order, section in enumerate(sections):
        section.display_order = order

    async with integrity_guard(db, "Two sections cannot share a code."):
        await db.flush()

    await audit.record(
        db,
        school_id=actor.school_id,
        actor_id=actor.id,
        action=AuditAction.NARRATIVE_SECTION_CREATED,
        entity_type="narrative_section",
        entity_id=record.id,
        after={
            "code": code,
            "label": label,
            "group_label": group,
            "report_type": report_type.value,
        },
        ip_address=ip_address,
        user_agent=user_agent,
    )
    await db.commit()
    await db.refresh(record)
    return record


# ---------------------------------------------------------------------------
# A passage per subject (D130)
# ---------------------------------------------------------------------------


async def _curriculum_heading(db: AsyncSession, school_id: uuid.UUID) -> tuple[str, str, int]:
    """(letter, group label, display order) the subjects' passages print under.

    Taken from an existing subject section, then from the school's curriculum
    heading, so a school that renamed its heading keeps its own wording.
    """
    for condition in (
        NarrativeSection.subject_id.is_not(None),
        func.lower(NarrativeSection.group_label) == SUBJECT_GROUP_LABEL.lower(),
    ):
        found = (
            await db.execute(
                select(
                    NarrativeSection.code,
                    NarrativeSection.group_label,
                    NarrativeSection.display_order,
                )
                .where(
                    NarrativeSection.school_id == school_id,
                    NarrativeSection.report_type == ReportType.PRIMARY,
                    condition,
                )
                .order_by(NarrativeSection.display_order)
                .limit(1)
            )
        ).first()
        if found is not None:
            return _letter_of(found.code), found.group_label or SUBJECT_GROUP_LABEL, found[2]
    return SUBJECT_LETTER, SUBJECT_GROUP_LABEL, 0


async def ensure_subject_sections(
    db: AsyncSession, school_id: uuid.UUID, subject_ids: Iterable[uuid.UUID] | None = None
) -> int:
    """Give each scored subject its passage, if it has none. Returns how many.

    Called whenever subjects are offered to a class, which is the only way a
    subject reaches a card. Takes a school id rather than an actor because the
    seed calls it too; every query is filtered by that school. Flushes but
    does not commit — the caller's transaction owns it.
    """
    stmt = select(Subject).where(Subject.school_id == school_id, Subject.is_group.is_(False))
    if subject_ids is not None:
        stmt = stmt.where(Subject.id.in_(list(subject_ids)))
    subjects = list(await all_of(db, stmt.order_by(Subject.display_order, Subject.name)))
    if not subjects:
        return 0

    have = set(
        await all_of(
            db,
            select(NarrativeSection.subject_id).where(
                NarrativeSection.school_id == school_id,
                NarrativeSection.subject_id.in_([subject.id for subject in subjects]),
            ),
        )
    )
    missing = [subject for subject in subjects if subject.id not in have]
    if not missing:
        return 0

    letter, group, order = await _curriculum_heading(db, school_id)
    taken = set(
        await all_of(
            db, select(NarrativeSection.code).where(NarrativeSection.school_id == school_id)
        )
    )
    for subject in missing:
        base = f"{letter}.{_slug(subject.name)}"
        code, suffix = base, 2
        while code in taken:
            code, suffix = f"{base}_{suffix}", suffix + 1
        taken.add(code)
        db.add(
            NarrativeSection(
                school_id=school_id,
                code=code,
                label=subject.name,
                group_label=group,
                display_order=order,
                report_type=ReportType.PRIMARY,
                subject_id=subject.id,
            )
        )
    await db.flush()
    return len(missing)


async def rename_subject_section(db: AsyncSession, subject: Subject) -> None:
    """Keep a subject's passage labelled with the subject's name (D130)."""
    section = await db.scalar(
        select(NarrativeSection).where(
            NarrativeSection.school_id == subject.school_id,
            NarrativeSection.subject_id == subject.id,
        )
    )
    if section is not None and section.label != subject.name:
        section.label = subject.name


async def class_sections(
    db: AsyncSession, actor: User, klass: Class, academic_session_id: uuid.UUID
) -> list[NarrativeSection]:
    """The sections one class writes this session, in card order (D128, D130).

    An early-years class: its report's sections. A primary class: the
    sections that belong to no subject, with the passage of each subject the
    class is taught — in the class's own subject order — at the head of the
    curriculum block.
    """
    if klass.report_type is not ReportType.PRIMARY:
        return list(await active_sections(db, actor, klass.report_type))

    general = [
        section
        for section in await active_sections(db, actor, ReportType.PRIMARY)
        if section.subject_id is None
    ]
    subject_sections = list(
        await all_of(
            db,
            scope.scoped_narrative_sections(actor)
            .join(ClassSubject, ClassSubject.subject_id == NarrativeSection.subject_id)
            .join(Subject, Subject.id == ClassSubject.subject_id)
            .where(
                NarrativeSection.is_active.is_(True),
                NarrativeSection.report_type == ReportType.PRIMARY,
                ClassSubject.school_id == actor.school_id,
                ClassSubject.class_id == klass.id,
                ClassSubject.academic_session_id == academic_session_id,
            )
            .order_by(ClassSubject.display_order, Subject.display_order, Subject.name),
        )
    )
    if not subject_sections:
        return general

    letter = _letter_of(subject_sections[0].code)
    at = next(
        (i for i, section in enumerate(general) if _letter_of(section.code) >= letter),
        len(general),
    )
    return [*general[:at], *subject_sections, *general[at:]]


async def subject_teachers(
    db: AsyncSession, actor: User, class_id: uuid.UUID, academic_session_id: uuid.UUID
) -> dict[uuid.UUID, uuid.UUID]:
    """Subject id → the teacher assigned to it for this class (D130)."""
    return dict(
        await rows_of(
            db,
            select(ClassSubject.subject_id, TeachingAssignment.teacher_user_id)
            .join(TeachingAssignment, TeachingAssignment.class_subject_id == ClassSubject.id)
            .where(
                ClassSubject.school_id == actor.school_id,
                ClassSubject.class_id == class_id,
                ClassSubject.academic_session_id == academic_session_id,
            ),
        )
    )


async def subject_teacher_names(
    db: AsyncSession, actor: User, class_id: uuid.UUID, academic_session_id: uuid.UUID
) -> dict[uuid.UUID, str]:
    """Subject id → the name of its teacher for this class (D130).

    Read by school: a teacher's name on a colleague's passage is no more than
    the class page already shows.
    """
    teachers = await subject_teachers(db, actor, class_id, academic_session_id)
    if not teachers:
        return {}
    names = dict(
        await rows_of(
            db,
            select(User.id, User.full_name).where(
                User.school_id == actor.school_id, User.id.in_(set(teachers.values()))
            ),
        )
    )
    return {subject: names[teacher] for subject, teacher in teachers.items() if teacher in names}


def refuse_if_subject_section(section: NarrativeSection, doing: str) -> None:
    if section.subject_id is not None:
        raise Invalid(
            f"{section.label} is a subject's passage: it follows the subject and its teacher "
            f"writes it, so it can't be {doing} here. Change the subject on the Subjects page, "
            "or who teaches it on the class page."
        )


async def count_active_sections(
    db: AsyncSession, actor: User, report_type: ReportType = ReportType.PRIMARY
) -> int:
    return (
        await db.scalar(
            scope.scoped_narrative_sections(actor)
            .with_only_columns(func.count(NarrativeSection.id))
            .where(
                NarrativeSection.is_active.is_(True),
                NarrativeSection.report_type == report_type,
            )
        )
        or 0
    )


# ---------------------------------------------------------------------------
# Who writes which section, for one class
# ---------------------------------------------------------------------------


async def list_assignments(
    db: AsyncSession,
    actor: User,
    class_id: uuid.UUID,
    *,
    academic_session_id: uuid.UUID | None = None,
) -> Sequence[NarrativeSectionAssignment]:
    await academic.get_class(db, actor, class_id)
    session_id = await academic.resolve_session_id(db, actor, academic_session_id)
    return await all_of(
        db,
        scope.scoped_narrative_section_assignments(actor).where(
            NarrativeSectionAssignment.class_id == class_id,
            NarrativeSectionAssignment.academic_session_id == session_id,
        ),
    )


async def set_assignments(
    db: AsyncSession,
    actor: User,
    class_id: uuid.UUID,
    *,
    assignments: dict[uuid.UUID, uuid.UUID | None],
    academic_session_id: uuid.UUID | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> Sequence[NarrativeSectionAssignment]:
    """Hand named sections of one class's card to named teachers (D15).

    A teacher of `None` **removes** the assignment, which is not the same as
    assigning nobody: by D15, absence of a row means the class teacher writes
    that section. That is the default the school gets without configuring
    anything, so clearing an assignment has to be expressible.

    Not in §7's list, which predates B1 being answered. Recorded in
    docs/DECISIONS.md.
    """
    await academic.get_class(db, actor, class_id)
    session_id = await academic.resolve_session_id(db, actor, academic_session_id)

    known = {
        section.id: section
        for section in await all_of(
            db,
            scope.scoped_narrative_sections(actor).where(
                NarrativeSection.id.in_(list(assignments))
            ),
        )
    }
    unknown = set(assignments) - set(known)
    if unknown:
        raise Invalid("One or more of those narrative sections does not exist.")
    for section in known.values():
        refuse_if_subject_section(section, "handed to another teacher")

    for teacher_user_id in assignments.values():
        if teacher_user_id is not None:
            teacher = await one_or_404(
                db, scope.scoped_users(actor).where(User.id == teacher_user_id), "user"
            )
            if teacher.role not in policy.TEACHING_ROLES:
                raise Invalid(
                    f"{teacher.full_name} is a parent account, so cannot be given a section "
                    "to write."
                )

    existing = {
        record.section_id: record
        for record in await list_assignments(db, actor, class_id, academic_session_id=session_id)
    }
    before = {
        str(section_id): str(record.teacher_user_id) for section_id, record in existing.items()
    }

    for section_id, teacher_user_id in assignments.items():
        record = existing.get(section_id)
        if teacher_user_id is None:
            if record is not None:
                await db.delete(record)
            continue
        if record is None:
            record = NarrativeSectionAssignment(
                school_id=actor.school_id,
                class_id=class_id,
                section_id=section_id,
                academic_session_id=session_id,
                teacher_user_id=teacher_user_id,
            )
            db.add(record)
        else:
            record.teacher_user_id = teacher_user_id

    async with integrity_guard(db, "That section is already assigned for this class."):
        await db.flush()

    await audit.record(
        db,
        school_id=actor.school_id,
        actor_id=actor.id,
        action=AuditAction.NARRATIVE_ASSIGNMENTS_SET,
        entity_type="class",
        entity_id=class_id,
        before={"assignments": before},
        after={
            "assignments": {
                str(section_id): (None if teacher is None else str(teacher))
                for section_id, teacher in assignments.items()
            }
        },
        ip_address=ip_address,
        user_agent=user_agent,
    )
    await db.commit()
    return await list_assignments(db, actor, class_id, academic_session_id=session_id)


# ---------------------------------------------------------------------------
# The phrase bank
# ---------------------------------------------------------------------------


async def list_comments(
    db: AsyncSession,
    actor: User,
    *,
    comment_scope: str | None = None,
    include_inactive: bool = True,
) -> Sequence[CommentBank]:
    stmt = scope.scoped_comment_bank(actor)
    if comment_scope is not None:
        stmt = stmt.where(CommentBank.scope == comment_scope)
    if not include_inactive:
        stmt = stmt.where(CommentBank.is_active.is_(True))
    return await all_of(db, stmt.order_by(CommentBank.scope, CommentBank.text))


# D132: the phrase bank's placeholders, filled from the pupil's record.
# Anything else in braces ({topic}, {grade}, …) is the teacher's to fill.
PRONOUNS = {
    "M": {"he": "he", "his": "his", "him": "him"},
    "F": {"he": "she", "his": "her", "him": "her"},
}
_PLACEHOLDER = re.compile(r"\{(name|he|his|him|He|His|Him)\}")


def fill_phrase(text: str, *, first_name: str, sex: str | None) -> str:
    """A phrase with {name} and the pronouns filled in for one pupil.

    {name} is the first name. {he}/{his}/{him} (capitalised or not) follow
    the recorded sex; with none recorded they're left for the teacher —
    submission is refused until it is (see `submission.PupilProgress`).
    """
    pronouns = PRONOUNS.get(sex or "")

    def replace(match: re.Match[str]) -> str:
        key = match.group(1)
        if key == "name":
            return first_name
        if pronouns is None:
            return match.group(0)
        word = pronouns[key.lower()]
        return word.capitalize() if key[0].isupper() else word

    return _PLACEHOLDER.sub(replace, text)


async def phrases_for_pupil(
    db: AsyncSession,
    actor: User,
    *,
    pupil_id: uuid.UUID,
    comment_scope: str | None = None,
) -> list[tuple[uuid.UUID, str, str]]:
    """The active phrases as (id, scope, text), filled in for one pupil (D132).

    The pupil must be inside the caller's scope: a 404 otherwise, as for any
    pupil they can't see.
    """
    pupil = await one_or_404(db, scope.scoped_pupils(actor).where(Pupil.id == pupil_id), "pupil")
    phrases = await list_comments(db, actor, comment_scope=comment_scope, include_inactive=False)
    return [
        (
            phrase.id,
            phrase.scope,
            fill_phrase(phrase.text, first_name=pupil.first_name, sex=pupil.sex),
        )
        for phrase in phrases
    ]


async def create_comment(
    db: AsyncSession,
    actor: User,
    *,
    comment_scope: str,
    text: str,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> CommentBank:
    """Add a phrase, scoped to one narrative section or to a footer comment.

    §4.6: "scope its entries to each section so the suggestions are
    relevant". A bank of three hundred generic phrases is a bank nobody
    scrolls through, so the scope is checked against the sections that
    actually exist rather than accepted as free text.
    """
    comment_scope = comment_scope.strip()
    text = text.strip()

    if not text:
        raise Invalid("A phrase cannot be empty.")

    if comment_scope not in FOOTER_SCOPES:
        known = await db.scalar(
            scope.scoped_narrative_sections(actor).where(NarrativeSection.code == comment_scope)
        )
        if known is None:
            raise Invalid(
                f"{comment_scope!r} is not a narrative section code. Use a section's code, "
                "or 'class_teacher' or 'head_teacher' for the footer comments."
            )

    record = CommentBank(school_id=actor.school_id, scope=comment_scope, text=text)
    db.add(record)

    async with integrity_guard(db, "That phrase could not be saved."):
        await db.flush()

    await audit.record(
        db,
        school_id=actor.school_id,
        actor_id=actor.id,
        action=AuditAction.COMMENT_BANK_ENTRY_CREATED,
        entity_type="comment_bank",
        entity_id=record.id,
        after={"scope": record.scope},
        ip_address=ip_address,
        user_agent=user_agent,
    )
    await db.commit()
    await db.refresh(record)
    return record


async def delete_section(
    db: AsyncSession,
    actor: User,
    section_id: uuid.UUID,
    *,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> None:
    """Delete a section nobody has written in yet (docs/DECISIONS.md D121).

    Its per-class assignments and its phrases go with it: both exist only for
    the section. Once a passage is written, the section is retired instead,
    because that term's card has to keep printing it.
    """
    record = await one_or_404(
        db,
        scope.scoped_narrative_sections(actor).where(NarrativeSection.id == section_id),
        "narrative section",
    )
    refuse_if_subject_section(record, "deleted")
    await refuse_if_in_use(
        db,
        thing=f"{record.label}",
        dependents=[
            Dependent(
                "written passage",
                "written passages",
                select(func.count())
                .select_from(NarrativeEntry)
                .where(NarrativeEntry.section_id == record.id),
            )
        ],
        instead="Retire it instead (untick Active).",
    )

    before = audit.snapshot(record, SECTION_FIELDS)
    await db.execute(
        delete(CommentBank).where(
            CommentBank.school_id == actor.school_id, CommentBank.scope == record.code
        )
    )
    await db.delete(record)  # its assignments cascade
    async with integrity_guard(db, "A passage now cites this section, so it was kept."):
        await db.flush()

    await audit.record(
        db,
        school_id=actor.school_id,
        actor_id=actor.id,
        action=AuditAction.NARRATIVE_SECTION_DELETED,
        entity_type="narrative_section",
        entity_id=section_id,
        before=before,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    await db.commit()


async def _comment(db: AsyncSession, actor: User, comment_id: uuid.UUID) -> CommentBank:
    return await one_or_404(
        db, scope.scoped_comment_bank(actor).where(CommentBank.id == comment_id), "phrase"
    )


async def update_comment(
    db: AsyncSession,
    actor: User,
    comment_id: uuid.UUID,
    *,
    text: str,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> CommentBank:
    """Reword a phrase. Passages already written from it keep their own text."""
    record = await _comment(db, actor, comment_id)
    record.text = text.strip()
    if not record.text:
        raise Invalid("A phrase cannot be empty.")

    await audit.record(
        db,
        school_id=actor.school_id,
        actor_id=actor.id,
        action=AuditAction.COMMENT_BANK_ENTRY_UPDATED,
        entity_type="comment_bank",
        entity_id=record.id,
        after={"scope": record.scope},
        ip_address=ip_address,
        user_agent=user_agent,
    )
    await db.commit()
    await db.refresh(record)
    return record


async def delete_comment(
    db: AsyncSession,
    actor: User,
    comment_id: uuid.UUID,
    *,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> None:
    """Delete a phrase. Always safe: a passage copies the phrase's words, not a link."""
    record = await _comment(db, actor, comment_id)
    scope_before = record.scope
    await db.delete(record)
    await audit.record(
        db,
        school_id=actor.school_id,
        actor_id=actor.id,
        action=AuditAction.COMMENT_BANK_ENTRY_DELETED,
        entity_type="comment_bank",
        entity_id=comment_id,
        before={"scope": scope_before},
        ip_address=ip_address,
        user_agent=user_agent,
    )
    await db.commit()


async def count_comments_by_scope(db: AsyncSession, actor: User) -> dict[str, int]:
    stmt = (
        scope.scoped_comment_bank(actor)
        .with_only_columns(CommentBank.scope, func.count(CommentBank.id))
        .where(CommentBank.is_active.is_(True))
        .group_by(CommentBank.scope)
    )
    return {row[0]: row[1] for row in (await db.execute(stmt)).all()}


# ---------------------------------------------------------------------------
# Writing the passages (milestone 7, §8.2, R8)
# ---------------------------------------------------------------------------
#
# §8.2 is blunt about the shape of this: "This is the heaviest task in the
# system — sixteen passages per pupil, 480 for a class of 30 — and it belongs
# to one person, the class teacher." Everything below is arranged around
# working **pupil by pupil**, because that is what the screen does.


@dataclass(frozen=True)
class PassageInput:
    """One section's text as submitted. Absent sections are left alone."""

    section_id: uuid.UUID
    body: str | None


@dataclass(frozen=True)
class Passage:
    """One section of one pupil's narrative, ready to render."""

    section: NarrativeSection
    entry: NarrativeEntry | None
    # False when this section belongs to somebody else for this class (D15).
    writable: bool
    # A subject's passage (D130): who teaches the subject to this class, or
    # None while nobody is assigned.
    author_name: str | None = None

    @property
    def is_complete(self) -> bool:
        """R8: complete means a non-empty body."""
        return bool(self.entry is not None and (self.entry.body or "").strip())


@dataclass(frozen=True)
class PupilNarrative:
    """One pupil's page, with the navigation §8.2 asks for."""

    pupil: Pupil
    klass: Class
    term: Term
    passages: list[Passage]
    state: ClassTermState
    editable: bool
    previous_pupil_id: uuid.UUID | None
    next_pupil_id: uuid.UUID | None
    position: int
    roll_size: int

    @property
    def complete_count(self) -> int:
        return sum(1 for passage in self.passages if passage.is_complete)


@dataclass(frozen=True)
class PupilProgress:
    """One line of the class list: how far this pupil's narrative has got."""

    pupil_id: uuid.UUID
    admission_number: str | None
    first_name: str
    middle_name: str | None
    last_name: str
    written: int
    total: int

    @property
    def is_complete(self) -> bool:
        return self.total > 0 and self.written >= self.total


@dataclass(frozen=True)
class ClassNarrative:
    """The class list §8.2 wants: "12 of 30 pupils complete"."""

    klass: Class
    term: Term
    sections: list[NarrativeSection]
    writable_section_ids: list[uuid.UUID]
    pupils: list[PupilProgress]
    state: ClassTermState
    editable: bool

    @property
    def complete_pupils(self) -> int:
        return sum(1 for pupil in self.pupils if pupil.is_complete)


async def _class_and_term(
    db: AsyncSession, actor: User, class_id: uuid.UUID, term_id: uuid.UUID
) -> tuple[Class, Term]:
    klass = await one_or_404(db, scope.scoped_classes(actor).where(Class.id == class_id), "class")
    term = await one_or_404(db, scope.scoped_terms(actor).where(Term.id == term_id), "term")
    return klass, term


async def active_sections(
    db: AsyncSession, actor: User, report_type: ReportType = ReportType.PRIMARY
) -> Sequence[NarrativeSection]:
    """One report's sections in card order. Inactive ones are not part of R8.

    Callers writing for a class pass the class's report type (D128): a
    nursery class writes the early-years form and never the primary card.
    """
    return await all_of(
        db,
        scope.scoped_narrative_sections(actor)
        .where(
            NarrativeSection.is_active.is_(True),
            NarrativeSection.report_type == report_type,
        )
        .order_by(NarrativeSection.display_order),
    )


async def class_narrative(
    db: AsyncSession, actor: User, *, class_id: uuid.UUID, term_id: uuid.UUID
) -> ClassNarrative:
    """The class roll with each pupil's progress through the sixteen sections."""
    klass, term = await _class_and_term(db, actor, class_id, term_id)
    sections = await class_sections(db, actor, klass, term.academic_session_id)
    section_ids = [section.id for section in sections]

    writable = await policy.writable_narrative_sections(
        db, actor, class_id, term.academic_session_id
    )

    pupils = await results.pupils_of(
        db, actor, class_id=class_id, academic_session_id=term.academic_session_id
    )

    # One query for the whole class rather than one per pupil: thirty round
    # trips to paint a progress list is the kind of thing that makes a screen
    # unusable on a phone (§8.1's assumptions apply here too).
    written = dict(
        await rows_of(
            db,
            select(NarrativeEntry.pupil_id, func.count())
            .where(
                NarrativeEntry.id.in_(
                    scope.scoped_narrative_entries(
                        actor, term.academic_session_id
                    ).with_only_columns(NarrativeEntry.id)
                ),
                NarrativeEntry.term_id == term.id,
                NarrativeEntry.section_id.in_(section_ids),
                has_text(NarrativeEntry.body),
            )
            .group_by(NarrativeEntry.pupil_id),
        )
    )

    state = await workflow.state_of(db, actor, class_id=class_id, term_id=term.id)

    return ClassNarrative(
        klass=klass,
        term=term,
        sections=sections,
        writable_section_ids=[section.id for section in sections if section.id in writable],
        pupils=[
            PupilProgress(
                pupil_id=pupil.id,
                admission_number=pupil.admission_number,
                first_name=pupil.first_name,
                middle_name=pupil.middle_name,
                last_name=pupil.last_name,
                written=written.get(pupil.id, 0),
                total=len(sections),
            )
            for pupil in pupils
        ],
        state=state,
        editable=workflow.teacher_may_edit(state),
    )


async def _enrolled_class_of(
    db: AsyncSession, actor: User, *, pupil_id: uuid.UUID, academic_session_id: uuid.UUID
) -> Class:
    """The class this pupil is in, within the caller's scope.

    The narrative is keyed on pupil and term, but authorship is per class
    (D15), so the class has to be resolved before anything can be written.
    """
    visible = scope.scoped_pupils(actor, academic_session_id).with_only_columns(Pupil.id)
    klass = await db.scalar(
        select(Class)
        .join(Enrollment, Enrollment.class_id == Class.id)
        .where(
            Enrollment.pupil_id == pupil_id,
            Enrollment.pupil_id.in_(visible),
            Enrollment.academic_session_id == academic_session_id,
        )
    )
    if klass is None:
        raise NotFound("No such pupil in your classes for this session.")
    return klass


async def pupil_narrative(
    db: AsyncSession, actor: User, *, pupil_id: uuid.UUID, term_id: uuid.UUID
) -> PupilNarrative:
    """One pupil's sixteen sections, with previous/next for the next pupil."""
    term = await one_or_404(db, scope.scoped_terms(actor).where(Term.id == term_id), "term")
    klass = await _enrolled_class_of(
        db, actor, pupil_id=pupil_id, academic_session_id=term.academic_session_id
    )

    sections = await class_sections(db, actor, klass, term.academic_session_id)
    writable = await policy.writable_narrative_sections(
        db, actor, klass.id, term.academic_session_id
    )

    entries = {
        entry.section_id: entry
        for entry in await all_of(
            db,
            scope.scoped_narrative_entries(actor, term.academic_session_id)
            .where(
                NarrativeEntry.term_id == term.id,
                NarrativeEntry.pupil_id == pupil_id,
            )
            .execution_options(populate_existing=True),
        )
    }

    # The roll drives §8.2's previous/next, and it is the *active* roll —
    # `pupils_of` filters on `is_active`. A pupil who has since been withdrawn
    # is still enrolled for the session, so their page must open (the term's
    # narrative is part of their record) but they sit outside the navigation.
    roll = list(
        await results.pupils_of(
            db, actor, class_id=klass.id, academic_session_id=term.academic_session_id
        )
    )
    ids = [pupil.id for pupil in roll]

    if pupil_id in ids:
        index = ids.index(pupil_id)
        pupil = roll[index]
    else:
        index = -1
        pupil = await one_or_404(
            db, scope.scoped_pupils(actor).where(Pupil.id == pupil_id), "pupil"
        )

    state = await workflow.state_of(db, actor, class_id=klass.id, term_id=term.id)
    authors = await subject_teacher_names(db, actor, klass.id, term.academic_session_id)

    return PupilNarrative(
        pupil=pupil,
        klass=klass,
        term=term,
        passages=[
            Passage(
                section=section,
                entry=entries.get(section.id),
                writable=section.id in writable,
                author_name=authors.get(section.subject_id) if section.subject_id else None,
            )
            for section in sections
        ],
        state=state,
        editable=workflow.teacher_may_edit(state),
        previous_pupil_id=ids[index - 1] if index > 0 else None,
        next_pupil_id=ids[index + 1] if 0 <= index < len(ids) - 1 else None,
        position=index + 1 if index >= 0 else 0,
        roll_size=len(ids),
    )


async def save_pupil_narrative(
    db: AsyncSession,
    actor: User,
    *,
    pupil_id: uuid.UUID,
    term_id: uuid.UUID,
    passages: Sequence[PassageInput],
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> PupilNarrative:
    """Upsert a set of passages, all or none.

    Per-section refusals, keyed by section id, for the same reason the score
    grid gets them per cell: a specialist's section sitting in the class
    teacher's draft must say *which* section was refused, not merely that
    something was.
    """
    term = await one_or_404(db, scope.scoped_terms(actor).where(Term.id == term_id), "term")
    klass = await _enrolled_class_of(
        db, actor, pupil_id=pupil_id, academic_session_id=term.academic_session_id
    )

    state = await workflow.state_of(db, actor, class_id=klass.id, term_id=term.id)
    workflow.refuse_if_locked(state)

    sections = {
        section.id: section
        for section in await class_sections(db, actor, klass, term.academic_session_id)
    }
    writable = await policy.writable_narrative_sections(
        db, actor, klass.id, term.academic_session_id
    )

    errors: dict[str, dict[str, str]] = {}
    for passage in passages:
        key = str(passage.section_id)
        if passage.section_id not in sections:
            errors[key] = {"section_id": "That section is not part of this card."}
        elif passage.section_id not in writable:
            # Names the section, which is the school's own configuration, and
            # no pupil (CLAUDE.md).
            errors[key] = {
                "section_id": (
                    f"{sections[passage.section_id].label} is written by another teacher "
                    "for this class."
                )
            }
        elif passage.body is not None and len(passage.body) > MAX_PASSAGE_LENGTH:
            errors[key] = {
                "body": (
                    f"{sections[passage.section_id].label} is longer than "
                    f"{MAX_PASSAGE_LENGTH} characters, which will not fit on the card."
                )
            }

    if errors:
        raise RowErrors(
            f"{len(errors)} of {len(passages)} sections were rejected, so nothing was saved.",
            errors,
        )

    existing = {
        entry.section_id: entry
        for entry in await all_of(
            db,
            scope.scoped_narrative_entries(actor, term.academic_session_id).where(
                NarrativeEntry.term_id == term.id, NarrativeEntry.pupil_id == pupil_id
            ),
        )
    }

    created = 0
    for passage in passages:
        entry = existing.get(passage.section_id)
        if entry is None:
            entry = NarrativeEntry(
                school_id=actor.school_id,
                term_id=term.id,
                pupil_id=pupil_id,
                section_id=passage.section_id,
            )
            db.add(entry)
            created += 1
        # Stored as typed, apart from trailing whitespace: the body is printed
        # on the card and a stray newline shows.
        entry.body = None if passage.body is None else passage.body.rstrip()
        entry.written_by = actor.id

    await db.flush()
    await workflow.mark_in_progress(
        db,
        actor,
        class_id=klass.id,
        term_id=term.id,
        ip_address=ip_address,
        user_agent=user_agent,
    )

    await audit.record(
        db,
        school_id=actor.school_id,
        action=AuditAction.NARRATIVE_SAVED,
        entity_type="pupil",
        entity_id=pupil_id,
        actor_id=actor.id,
        # Counts and section codes only. A narrative passage is a comment
        # about a named child, and CLAUDE.md forbids both from a log.
        after={
            "term_id": str(term.id),
            "sections_saved": len(passages),
            "sections_created": created,
            "codes": sorted(sections[p.section_id].code for p in passages),
        },
        ip_address=ip_address,
        user_agent=user_agent,
    )
    await db.commit()

    return await pupil_narrative(db, actor, pupil_id=pupil_id, term_id=term_id)


async def narrative_is_complete(
    db: AsyncSession, actor: User, *, pupil_id: uuid.UUID, term_id: uuid.UUID
) -> bool:
    """R8: every section of the pupil's class has a non-empty body (D130)."""
    term = await one_or_404(db, scope.scoped_terms(actor).where(Term.id == term_id), "term")
    klass = await _enrolled_class_of(
        db, actor, pupil_id=pupil_id, academic_session_id=term.academic_session_id
    )
    section_ids = [
        section.id for section in await class_sections(db, actor, klass, term.academic_session_id)
    ]
    if not section_ids:
        return False

    written = await db.scalar(
        select(func.count()).where(
            NarrativeEntry.id.in_(
                scope.scoped_narrative_entries(actor).with_only_columns(NarrativeEntry.id)
            ),
            NarrativeEntry.term_id == term_id,
            NarrativeEntry.pupil_id == pupil_id,
            NarrativeEntry.section_id.in_(section_ids),
            has_text(NarrativeEntry.body),
        )
    )
    return (written or 0) >= len(section_ids)


# ---------------------------------------------------------------------------
# One subject's passage for a whole class (D130)
# ---------------------------------------------------------------------------
#
# The subject teacher's screen. The class teacher works pupil by pupil
# through every section; a subject teacher writes one section, so the
# efficient shape is the other way round — one section, every pupil.


@dataclass(frozen=True)
class SubjectPassageInput:
    pupil_id: uuid.UUID
    body: str | None


@dataclass(frozen=True)
class SubjectNarrative:
    klass: Class
    term: Term
    class_subject: ClassSubject
    section: NarrativeSection
    pupils: Sequence[Pupil]
    entries: dict[uuid.UUID, NarrativeEntry]
    state: ClassTermState
    writable: bool
    editable: bool

    @property
    def written(self) -> int:
        return sum(
            1
            for pupil in self.pupils
            if pupil.id in self.entries and (self.entries[pupil.id].body or "").strip()
        )


async def subject_narrative(
    db: AsyncSession, actor: User, *, class_subject_id: uuid.UUID, term_id: uuid.UUID
) -> SubjectNarrative:
    """One subject's passage for every pupil of the class, for one term."""
    class_subject = await one_or_404(
        db,
        scope.scoped_class_subjects(actor).where(ClassSubject.id == class_subject_id),
        "class subject",
    )
    klass, term = await _class_and_term(db, actor, class_subject.class_id, term_id)
    if class_subject.academic_session_id != term.academic_session_id:
        raise Invalid("That term is in a different session from this class's subject list.")
    if klass.report_type is not ReportType.PRIMARY:
        raise Invalid(
            f"{klass.name} gets the early-years progress report, which has no subject passages."
        )

    section = await db.scalar(
        scope.scoped_narrative_sections(actor).where(
            NarrativeSection.subject_id == class_subject.subject_id
        )
    )
    if section is None:
        # Offered by something other than the class page (an import, the
        # seed): give the subject its passage now rather than refuse.
        await ensure_subject_sections(db, actor.school_id, [class_subject.subject_id])
        await db.commit()
        section = await db.scalar(
            scope.scoped_narrative_sections(actor).where(
                NarrativeSection.subject_id == class_subject.subject_id
            )
        )
        assert section is not None

    pupils = await results.pupils_of(
        db, actor, class_id=klass.id, academic_session_id=term.academic_session_id
    )
    entries = {
        entry.pupil_id: entry
        for entry in await all_of(
            db,
            scope.scoped_narrative_entries(actor, term.academic_session_id)
            .where(
                NarrativeEntry.term_id == term.id,
                NarrativeEntry.section_id == section.id,
                NarrativeEntry.pupil_id.in_([pupil.id for pupil in pupils]),
            )
            .execution_options(populate_existing=True),
        )
    }
    writable = section.id in await policy.writable_narrative_sections(
        db, actor, klass.id, term.academic_session_id
    )
    state = await workflow.state_of(db, actor, class_id=klass.id, term_id=term.id)
    return SubjectNarrative(
        klass=klass,
        term=term,
        class_subject=class_subject,
        section=section,
        pupils=pupils,
        entries=entries,
        state=state,
        writable=writable and section.is_active,
        editable=workflow.teacher_may_edit(state),
    )


async def save_subject_narrative(
    db: AsyncSession,
    actor: User,
    *,
    class_subject_id: uuid.UUID,
    term_id: uuid.UUID,
    rows: Sequence[SubjectPassageInput],
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> SubjectNarrative:
    """Upsert one subject's passage for a set of pupils, all or none."""
    found = await subject_narrative(db, actor, class_subject_id=class_subject_id, term_id=term_id)
    if not found.writable:
        raise NotPermitted(
            f"{found.section.label} for {found.klass.name} is written by the teacher assigned "
            "to that subject."
        )
    workflow.refuse_if_locked(found.state)

    known = {pupil.id for pupil in found.pupils}
    errors: dict[str, dict[str, str]] = {}
    for row in rows:
        if row.pupil_id not in known:
            errors[str(row.pupil_id)] = {
                "pupil_id": "This pupil is not in this class for this session."
            }
        elif row.body is not None and len(row.body) > MAX_PASSAGE_LENGTH:
            errors[str(row.pupil_id)] = {
                "body": f"Longer than {MAX_PASSAGE_LENGTH} characters, which will not fit on "
                "the card."
            }
    if errors:
        raise RowErrors(
            f"{len(errors)} of {len(rows)} passages were rejected, so nothing was saved.", errors
        )

    created = 0
    for row in rows:
        entry = found.entries.get(row.pupil_id)
        if entry is None:
            entry = NarrativeEntry(
                school_id=actor.school_id,
                term_id=found.term.id,
                pupil_id=row.pupil_id,
                section_id=found.section.id,
            )
            db.add(entry)
            created += 1
        entry.body = None if row.body is None else row.body.rstrip()
        entry.written_by = actor.id

    await db.flush()
    await workflow.mark_in_progress(
        db,
        actor,
        class_id=found.klass.id,
        term_id=found.term.id,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    await audit.record(
        db,
        school_id=actor.school_id,
        action=AuditAction.NARRATIVE_SAVED,
        entity_type="class_subject",
        entity_id=class_subject_id,
        actor_id=actor.id,
        # Counts and the section code only: a passage is about a named child.
        after={
            "term_id": str(term_id),
            "code": found.section.code,
            "pupils_saved": len(rows),
            "passages_created": created,
        },
        ip_address=ip_address,
        user_agent=user_agent,
    )
    await db.commit()
    return await subject_narrative(db, actor, class_subject_id=class_subject_id, term_id=term_id)

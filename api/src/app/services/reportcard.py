"""Assembling one pupil's card (ARCHITECTURE.md §9, §1.4).

Everything the PDF prints, gathered once and handed to the template as plain
data. The template does no arithmetic and no lookups: §9's structure is a
layout concern, and every figure on the page was decided somewhere else —
R2 by Postgres, R3 and R4 by `services/grading.py`, R5 by
`services/cumulative.py`, R6 at approval.

The photographs in `docs/report-card/` are the specification, and two things
in them are easy to miss:

- The card is headed **"CONTINUOUS ASSESSMENT FOR {TERM} TERM"** with
  **"{HALF} HALF TERM"** beneath it. One card per half term, not one per
  term — which is why `half` is part of the key everywhere below.
- The second-half sheet's cumulative columns read **2ND TERM AVE., 1ST TERM
  AVE., ANNUAL SCORES (AVE.)** — second before first. That is the order
  printed, so it is the order here.

**The grade key is the snapshotted scale, not the current one** (§9 item 6).
A card reprinted a year later must carry the bands it was graded against, or
the letters on it stop being explicable.
"""

import datetime as dt
import decimal
import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.authz import scope
from app.models import (
    AcademicSession,
    AssessmentPeriod,
    AttendanceRecord,
    Class,
    ClassSubject,
    ClassTeacher,
    ClassTermState,
    ClassTermStatus,
    GradeBand,
    GradingScale,
    GrowthRecord,
    House,
    NarrativeEntry,
    NarrativeSection,
    NarrativeSectionAssignment,
    Pupil,
    ReportType,
    ResultEntry,
    School,
    Subject,
    Term,
    TermHalf,
    TermNumber,
    TermReport,
    User,
)
from app.services import cumulative, early_years, grading, marks, narrative, results, signatures
from app.services.errors import Conflict, NotFound
from app.services.support import all_of, one_or_404, rows_of

logger = logging.getLogger(__name__)

TERM_NAMES = {
    TermNumber.FIRST: "FIRST",
    TermNumber.SECOND: "SECOND",
    TermNumber.THIRD: "THIRD",
}
HALF_NAMES = {TermHalf.FIRST_HALF: "FIRST", TermHalf.SECOND_HALF: "SECOND"}

# The score columns each sheet prints, in the photographed order. These are
# the *printed* columns, which is more than the enterable ones: CA Test Total
# is generated (R2) and the average and grade are derived.
PRINTED_COLUMNS = {
    TermHalf.FIRST_HALF: (
        ("ca_test_1", "CA TEST 1"),
        ("ca_test_2", "CA TEST 2"),
        ("ca_test_3", "CA TEST 3"),
        ("ca_test_total", "CA TEST TOTAL"),
        ("mid_term_test", "MID TERM TEST"),
        ("period_average", "MID TERM AVE."),
    ),
    TermHalf.SECOND_HALF: (
        ("ca_test_1", "CA TEST 1"),
        ("ca_test_2", "CA TEST 2"),
        ("ca_test_3", "CA TEST 3"),
        ("ca_test_total", "CA TEST TOTAL"),
        # The first half's, carried over and counted in the average (D129).
        ("mid_term_test", "MID TERM TEST"),
        ("exam", "EXAM"),
        ("period_average", "TOTAL WEIGHTED AVERAGE"),
    ),
}


@dataclass(frozen=True)
class SubjectLine:
    """One row of the score table, as printed."""

    subject_id: uuid.UUID
    name: str
    # The spanning heading this row sits under, on the first row of the group
    # only — the template draws a vertical label down the merged cell.
    group_name: str | None
    group_size: int
    # True for every row inside a group, including the first. Rows after the
    # first emit no rail cell at all — the first row's rowspan covers them.
    in_group: bool
    # The group's first row, which draws the rail cell whether or not the
    # heading's name could be read. Without it the row would draw no cell
    # and every column after it would slide one to the left.
    starts_group: bool
    values: dict[str, decimal.Decimal | None]
    # Keyed by the printed column label: "2ND TERM AVE." and so on.
    cumulative: dict[str, decimal.Decimal | None]
    grade: str | None


@dataclass(frozen=True)
class Card:
    """Everything §9 prints, ready for the template."""

    school_name: str
    title: str
    subtitle: str

    date: dt.date | None
    pupil_name: str
    admission_number: str | None
    overall_percentage: decimal.Decimal | None
    position_text: str | None
    class_name: str
    session_name: str
    no_in_class: int | None
    house_name: str | None

    times_school_opened: int | None
    times_present: int | None
    times_absent: int | None
    times_late: int | None

    height_start_m: decimal.Decimal | None
    height_end_m: decimal.Decimal | None
    weight_start_kg: decimal.Decimal | None
    weight_end_kg: decimal.Decimal | None

    columns: list[tuple[str, str]]
    # §9: render a cumulative column only when the pupil has results for that
    # term. None in first term, one in second, both plus the annual in third.
    cumulative_columns: list[str]
    # False on a first-half card: no GRADES column and no key (D139).
    graded: bool
    maxima: dict[str, decimal.Decimal | None]
    lines: list[SubjectLine]
    grand_total: dict[str, decimal.Decimal | None]

    key: list[tuple[str, str, str]]

    # (letter, group label or None, [(code, label, body)]). The letter comes
    # from the section codes — "A.english_language_arts" is in block A — so
    # the template prints what the school configured rather than counting.
    narrative_groups: list[tuple[str, str | None, list[tuple[str, str, str | None]]]]

    class_teacher_comment: str | None
    head_teacher_remark: str | None
    promotion_decision: str | None
    return_date: dt.date | None

    # The class teacher's and head teacher's signatures, as data URIs, or
    # None for a blank line (D143).
    class_teacher_signature: str | None = None
    head_teacher_signature: str | None = None

    # Which template prints it (`app/pdf/templates/<template>.html`).
    template: str = "card"


async def build(
    db: AsyncSession,
    actor: User,
    *,
    pupil_id: uuid.UUID,
    term_id: uuid.UUID,
    half: TermHalf,
) -> Card:
    """Gather one pupil's card for one half term.

    Scope-filtered throughout, so a parent reaches only their own child's and
    a member of staff only what §5.2 allows. `scoped_term_reports` already
    restricts a parent to published rows, so an unpublished card is simply
    not found rather than refused (R12).
    """
    pupil = await one_or_404(db, scope.scoped_pupils(actor).where(Pupil.id == pupil_id), "pupil")
    term = await one_or_404(db, scope.scoped_terms(actor).where(Term.id == term_id), "term")
    session_name = await db.scalar(
        scope.scoped_academic_sessions(actor)
        .where(AcademicSession.id == term.academic_session_id)
        .with_only_columns(AcademicSession.name)
    )

    report = await db.scalar(
        scope.scoped_term_reports(actor).where(
            TermReport.term_id == term.id, TermReport.pupil_id == pupil_id
        )
    )
    if report is None:
        raise NotFound("No report for this pupil and term.")

    period = await db.scalar(
        scope.scoped_assessment_periods(actor).where(
            AssessmentPeriod.term_id == term.id, AssessmentPeriod.half == half
        )
    )
    if period is None:
        raise Conflict("That half term has no assessment period.")

    klass = await one_or_404(
        db, scope.scoped_classes(actor).where(Class.id == report.class_id), "class"
    )
    house = (
        await db.scalar(
            scope.scoped_houses(actor)
            .where(House.id == pupil.house_id)
            .with_only_columns(House.name)
        )
        if pupil.house_id
        else None
    )

    # **The report is the gate, not the row.** `scoped_result_entries`
    # deliberately returns nothing to a parent — milestone 6 made that choice
    # because a parent must not reach the score table directly — and the
    # report above is what grants sight of these figures: `scoped_term_reports`
    # already refused unless this caller may see it, which for a parent means
    # their own child and `state = 'published'` (R12).
    #
    # So the query is filtered by school, pupil and period rather than by the
    # row scope. Reaching here at all means the card may be read; narrowing
    # again would mean a parent's own published card came back empty
    # (docs/DECISIONS.md D88).
    rows = await rows_of(
        db,
        select(ResultEntry, Subject)
        .join(ClassSubject, ClassSubject.id == ResultEntry.class_subject_id)
        .join(Subject, Subject.id == ClassSubject.subject_id)
        .where(
            ResultEntry.school_id == actor.school_id,
            ResultEntry.pupil_id == pupil_id,
            ResultEntry.assessment_period_id == period.id,
        )
        .order_by(Subject.display_order, Subject.name),
    )

    headings = {
        subject.id: subject
        for subject in await all_of(
            db, scope.scoped_subjects(actor).where(Subject.is_group.is_(True))
        )
    }

    prior, prior_terms = await cumulative.prior_term_averages(
        db, actor, pupil_id=pupil_id, term=term
    )
    cumulative_columns = _cumulative_columns(half, prior_terms)

    maxima = await _maxima(db, actor, period_id=period.id, class_id=klass.id, half=half)
    graded = grading.is_graded(half)
    columns = list(PRINTED_COLUMNS[half])

    lines = _subject_lines(
        rows,
        headings=headings,
        prior=prior,
        prior_terms=prior_terms,
        bands=await _active_bands(db, actor, rows) if graded else (),
        graded=graded,
    )

    attendance = await db.scalar(
        scope.scoped_attendance(actor).where(
            AttendanceRecord.term_id == term.id, AttendanceRecord.pupil_id == pupil_id
        )
    )
    growth = await db.scalar(
        scope.scoped_growth(actor).where(
            GrowthRecord.term_id == term.id, GrowthRecord.pupil_id == pupil_id
        )
    )

    class_teacher_signature, head_teacher_signature = await signatures.for_card(
        db, actor.school_id, class_id=klass.id, term=term
    )

    return Card(
        school_name=await _school_name(db, actor),
        title=f"CONTINUOUS ASSESSMENT FOR {TERM_NAMES.get(term.number, '')} TERM",
        subtitle=f"{HALF_NAMES[half]} HALF TERM",
        date=report.published_at.date() if report.published_at else None,
        pupil_name=_full_name(pupil),
        admission_number=pupil.admission_number,
        overall_percentage=report.overall_percentage,
        position_text=report.position_text,
        class_name=klass.name,
        session_name=session_name or "",
        no_in_class=(
            report.no_in_class
            if report.no_in_class is not None
            else await _roll_size(db, actor, class_id=klass.id, term=term)
        ),
        house_name=house,
        times_school_opened=term.times_school_opened,
        times_present=attendance.times_present if attendance else None,
        times_absent=attendance.times_absent if attendance else None,
        times_late=attendance.times_late if attendance else None,
        height_start_m=growth.height_start_m if growth else None,
        height_end_m=growth.height_end_m if growth else None,
        weight_start_kg=growth.weight_start_kg if growth else None,
        weight_end_kg=growth.weight_end_kg if growth else None,
        columns=columns,
        cumulative_columns=cumulative_columns,
        graded=graded,
        maxima=maxima,
        lines=lines,
        grand_total=_grand_total(lines, columns=columns, cumulative=cumulative_columns),
        key=await _key(db, actor, rows) if graded else [],
        narrative_groups=await _narrative(db, actor, pupil_id=pupil_id, term=term, klass=klass),
        class_teacher_comment=report.class_teacher_comment,
        head_teacher_remark=report.head_teacher_remark,
        promotion_decision=report.promotion_decision,
        return_date=_return_date(term),
        class_teacher_signature=class_teacher_signature,
        head_teacher_signature=head_teacher_signature,
    )


def _full_name(pupil: Pupil) -> str:
    parts = [pupil.last_name, pupil.first_name, pupil.middle_name or ""]
    return " ".join(part for part in parts if part).strip()


async def _school_name(db: AsyncSession, actor: User) -> str:

    return await db.scalar(select(School.name).where(School.id == actor.school_id)) or ""


def _cumulative_columns(half: TermHalf, prior_terms: Sequence[TermNumber]) -> list[str]:
    """§9: a cumulative column only when the pupil has results for that term.

    First-half sheets carry none at all — the photographed first-half card has
    no such columns. On a second-half sheet: none in first term, one in
    second, both plus the annual in third.
    """
    if half is not TermHalf.SECOND_HALF or not prior_terms:
        return []

    columns = [cumulative.TERM_COLUMN_LABELS[number] for number in prior_terms]
    # The annual figure needs more than one term to average over, which is
    # exactly third term.
    if len(prior_terms) > 1:
        columns.append("ANNUAL SCORES (AVE.)")
    return columns


async def _maxima(
    db: AsyncSession,
    actor: User,
    *,
    period_id: uuid.UUID,
    class_id: uuid.UUID,
    half: TermHalf,
) -> dict[str, decimal.Decimal | None]:
    """The Marks Obtainable row the card prints at the top of the table.

    With two derived figures (D139): CA Test Total's is the sum of the CA
    tests' maxima, as its score is the sum of their scores (R2); and on the
    first half, Mid Term Ave.'s is the 50 it is scaled to.
    """
    row = await marks.applicable_maxima(
        db, actor, assessment_period_id=period_id, class_id=class_id
    )
    if row is None:
        return {}
    maxima: dict[str, decimal.Decimal | None] = {
        column: getattr(row, column) for column in marks.ALL_COLUMNS
    }
    ca = [maxima[column] for column in marks.CA_COLUMNS if maxima[column] is not None]
    maxima["ca_test_total"] = sum(ca, start=decimal.Decimal(0)) if ca else None
    if half is TermHalf.FIRST_HALF:
        maxima["period_average"] = grading.MID_TERM_AVERAGE_OUT_OF
    return maxima


def _subject_lines(
    rows: Sequence[tuple[ResultEntry, Subject]],
    *,
    headings: dict[uuid.UUID, Subject],
    prior: dict[uuid.UUID, dict[TermNumber, decimal.Decimal]],
    prior_terms: Sequence[TermNumber],
    bands: Sequence[GradeBand] = (),
    graded: bool = True,
) -> list[SubjectLine]:
    """One line per scored subject, with the group heading on its first row.

    R7 keeps a heading out of `class_subjects`, so the English row is drawn
    from its children rather than existing as a row of its own — the
    `group_name`/`group_size` pair tells the template where to start the
    spanning cell and how far to take it.
    """
    rows = _grouped(rows, headings)

    group_counts: dict[uuid.UUID, int] = {}
    for _, subject in rows:
        if subject.parent_subject_id:
            group_counts[subject.parent_subject_id] = (
                group_counts.get(subject.parent_subject_id, 0) + 1
            )

    seen: set[uuid.UUID] = set()
    lines: list[SubjectLine] = []
    for entry, subject in rows:
        parent = subject.parent_subject_id
        starts_group = bool(parent) and parent not in seen
        if parent:
            seen.add(parent)

        values = {
            column: getattr(entry, column)
            for column in (*marks.ALL_COLUMNS, "ca_test_total", "period_average")
        }
        by_term = prior.get(subject.id, {})
        cumulative_values: dict[str, decimal.Decimal | None] = {
            cumulative.TERM_COLUMN_LABELS[number]: by_term.get(number) for number in prior_terms
        }
        if len(prior_terms) > 1:
            annual = cumulative.annual_average(
                [*(by_term.get(number) for number in prior_terms), entry.period_average]
            )
            cumulative_values["ANNUAL SCORES (AVE.)"] = annual.value if annual else None

        lines.append(
            SubjectLine(
                subject_id=subject.id,
                name=subject.name.upper(),
                group_name=(
                    headings[parent].name.upper() if starts_group and parent in headings else None
                ),
                group_size=group_counts.get(parent, 0) if starts_group else 0,
                in_group=bool(parent),
                starts_group=starts_group,
                values=values,
                cumulative=cumulative_values,
                # R4: the letter snapshotted at approval, or, before it, the
                # active scale's for the stored average. None on a first-half
                # card, even for a row approved before D139 with a letter.
                grade=(
                    entry.grade_letter or _band_letter(entry.period_average, bands)
                    if graded
                    else None
                ),
            )
        )
    return lines


async def _active_bands(
    db: AsyncSession, actor: User, rows: Sequence[tuple[ResultEntry, Subject]]
) -> Sequence[GradeBand]:
    """The active scale's bands, when some row has no snapshotted letter yet.

    R4: "resolved from the active scale before approval, from the snapshotted
    scale after it". Before approval no letter is stored, so a card checked
    then printed an empty GRADES column. Rows already approved keep their own
    letter; these bands are only for the rest (rule 6).
    """
    if all(entry.grade_letter for entry, _ in rows):
        return []
    scale = await grading.active_scale(db, actor)
    return await grading.bands_of(db, actor, scale.id) if scale is not None else []


def _band_letter(average: decimal.Decimal | None, bands: Sequence[GradeBand]) -> str | None:
    band = grading.band_for(average, bands)
    return band.letter if band is not None else None


async def _roll_size(db: AsyncSession, actor: User, *, class_id: uuid.UUID, term: Term) -> int:
    """No. in Class before submission records it (submission._ensure_reports).

    The same roll the class's progress page counts. Only staff reach a card
    before submission; a parent's card is published, so it carries the
    figure recorded then.
    """
    pupils = await results.pupils_of(
        db, actor, class_id=class_id, academic_session_id=term.academic_session_id
    )
    return len(pupils)


def _grouped(
    rows: Sequence[tuple[ResultEntry, Subject]], headings: dict[uuid.UUID, Subject]
) -> list[tuple[ResultEntry, Subject]]:
    """The rows in card order, **a group's subjects together**.

    The query orders by each subject's own display order and name, which is
    right for a subject on its own and wrong for a group: nothing keeps
    English's five children next to one another. The heading's cell spans
    the rows that follow its first child, so a child sorted away from its
    siblings pushed every column of the rows in between one cell right, and
    left the stray child one cell left.

    A group sits where its heading's display order puts it (or its first
    child's, if the heading can't be read), its children in their own order
    beneath it.
    """
    anchors: dict[uuid.UUID, tuple[int, str]] = {}
    for _, subject in rows:
        parent = subject.parent_subject_id
        if parent is None:
            continue
        heading = headings.get(parent)
        own = (subject.display_order, subject.name)
        if heading is not None:
            anchors[parent] = (heading.display_order, heading.name)
        elif parent not in anchors or own < anchors[parent]:
            anchors[parent] = own

    def key(row: tuple[ResultEntry, Subject]) -> tuple:
        subject = row[1]
        own = (subject.display_order, subject.name)
        if subject.parent_subject_id is None:
            return (*own, 0, 0, "")
        return (*anchors[subject.parent_subject_id], 1, *own)

    return sorted(rows, key=key)


def _grand_total(
    lines: Sequence[SubjectLine], *, columns: Sequence[tuple[str, str]], cumulative: Sequence[str]
) -> dict[str, decimal.Decimal | None]:
    """R6: "the column-wise sum down the subject rows, excluding group headings".

    Headings are already excluded because they are not rows here (R7). A
    column with nothing in it stays empty rather than printing zero — §9 is
    explicit that an empty column is never zero-filled.
    """
    totals: dict[str, decimal.Decimal | None] = {}
    for key, _ in columns:
        present = [line.values.get(key) for line in lines if line.values.get(key) is not None]
        totals[key] = sum(present, start=decimal.Decimal(0)) if present else None
    for label in cumulative:
        present = [
            line.cumulative.get(label) for line in lines if line.cumulative.get(label) is not None
        ]
        totals[label] = sum(present, start=decimal.Decimal(0)) if present else None
    return totals


async def _key(
    db: AsyncSession, actor: User, rows: Sequence[tuple[ResultEntry, Subject]]
) -> list[tuple[str, str, str]]:
    """§9 item 6: the bands **in force for that report**, not today's.

    Read from the scale snapshotted on the rows at approval. A card reprinted
    a year later carries the key it was graded against, or the letters on it
    stop being explicable (§4.5).
    """
    scale_ids = {entry.grading_scale_id for entry, _ in rows if entry.grading_scale_id}
    scale_id = next(iter(scale_ids), None)

    if scale_id is None:
        # Not yet approved: the card is a preview, so the active scale is the
        # honest thing to print.
        scale = await db.scalar(
            scope.scoped_grading_scales(actor).where(GradingScale.is_active.is_(True))
        )
        scale_id = scale.id if scale else None
    if scale_id is None:
        return []

    bands = await all_of(
        db,
        scope.scoped_grade_bands(actor)
        .where(GradeBand.scale_id == scale_id)
        .order_by(GradeBand.sort_order),
    )
    # "(90 - 100)", as the card prints it. `:g` leaves a Decimal's trailing
    # zeros alone — unlike a float — so the bounds are normalised first.
    return [
        (
            band.letter,
            band.remark.upper(),
            f"({band.min_score.normalize():f} - {band.max_score.normalize():f})",
        )
        for band in bands
    ]


async def _narrative(
    db: AsyncSession, actor: User, *, pupil_id: uuid.UUID, term: Term, klass: Class
) -> list[tuple[str, str | None, list[tuple[str, str, str | None]]]]:
    """The written sections, grouped as §1.4 groups them on the page.

    Until the class is approved the card shows the sections the class writes
    now (`narrative.class_sections`, D130). Once approved it shows what was
    written, whatever has been retired or reorganised since: an approved
    card must keep saying what it said. Read by school, not through the
    caller's scope, for the reason `build` gives (D88).
    """
    bodies = {
        entry.section_id: entry.body
        for entry in await all_of(
            db,
            select(NarrativeEntry).where(
                NarrativeEntry.school_id == actor.school_id,
                NarrativeEntry.term_id == term.id,
                NarrativeEntry.pupil_id == pupil_id,
            ),
        )
    }
    approved = (
        await db.scalar(
            select(ClassTermStatus.state).where(
                ClassTermStatus.school_id == actor.school_id,
                ClassTermStatus.class_id == klass.id,
                ClassTermStatus.term_id == term.id,
            )
        )
        is ClassTermState.APPROVED
    )

    sections = await narrative.class_sections(db, actor, klass, term.academic_session_id)
    if approved:
        current = {section.id for section in sections}
        has_text = {id_ for id_, body in bodies.items() if (body or "").strip()}
        written = [section for section in sections if section.id in has_text]
        written += await all_of(
            db,
            select(NarrativeSection)
            .where(
                NarrativeSection.school_id == actor.school_id,
                NarrativeSection.report_type == ReportType.PRIMARY,
                NarrativeSection.id.in_(has_text - current),
            )
            .order_by(NarrativeSection.display_order, NarrativeSection.label),
        )
        # Stable: the class's own order survives among sections that share a
        # display order (every subject passage sits at its block's start).
        sections = sorted(
            written, key=lambda s: (s.display_order, 0 if s.subject_id is not None else 1)
        )

    grouped: list[tuple[str, str | None, list[tuple[str, str, str | None]]]] = []
    for section in sections:
        label = section.group_label
        # "A.english_language_arts" sits in block A; "B" is its own block.
        letter = section.code.split(".", 1)[0]
        item = (section.code, section.label, bodies.get(section.id))
        if grouped and grouped[-1][1] == label and grouped[-1][0] == letter:
            grouped[-1][2].append(item)
        else:
            grouped.append((letter, label, [item]))
    return grouped


def _return_date(term: Term) -> dt.date | None:
    """ "Please return this card to the School on ___ when next term begins".

    The card asks for a date and the schema holds none, so the term's end date
    is the closest honest answer and the template words it as the card does.
    """
    return term.ends_on


# ---------------------------------------------------------------------------
# The early-years progress report (docs/DECISIONS.md D128)
# ---------------------------------------------------------------------------

EARLY_YEARS_TITLE = "NURSERY PROGRESS REPORT FORM"


@dataclass(frozen=True)
class FormItem:
    """One question on the form and the teacher's answer."""

    marker: str  # "1.", "a." or "" when a heading has a single question
    label: str
    body: str | None


@dataclass(frozen=True)
class FormBlock:
    """A run of questions under one inner heading (or none)."""

    heading: str | None
    items: list[FormItem]


@dataclass(frozen=True)
class FormSection:
    """One top-level heading of the form: "I. Learning Style"."""

    heading: str | None
    blocks: list[FormBlock]


@dataclass(frozen=True)
class EarlyYearsCard:
    """Everything the Nursery Progress Report Form prints."""

    school_name: str
    title: str
    subtitle: str
    pupil_name: str
    admission_number: str | None
    class_name: str
    session_name: str
    birth_date: dt.date | None
    years_in_school: str | None
    teachers: str
    date: dt.date | None
    dominance: str | None
    sections: list[FormSection]
    term_slug: str
    # As `Card`'s (D143).
    class_teacher_signature: str | None = None
    head_teacher_signature: str | None = None
    template: str = "progress"


async def build_for(
    db: AsyncSession,
    actor: User,
    *,
    pupil_id: uuid.UUID,
    term_id: uuid.UUID,
    half: TermHalf,
) -> "Card | EarlyYearsCard":
    """The pupil's card for this term, whichever report their class gets.

    `half` only means anything to a primary card: the early-years report is
    one per term (D128).
    """
    report = await db.scalar(
        scope.scoped_term_reports(actor).where(
            TermReport.term_id == term_id, TermReport.pupil_id == pupil_id
        )
    )
    if report is not None:
        report_type = await db.scalar(
            scope.scoped_classes(actor)
            .where(Class.id == report.class_id)
            .with_only_columns(Class.report_type)
        )
        if report_type is ReportType.EARLY_YEARS:
            return await build_early_years(db, actor, pupil_id=pupil_id, term_id=term_id)
    return await build(db, actor, pupil_id=pupil_id, term_id=term_id, half=half)


async def build_early_years(
    db: AsyncSession, actor: User, *, pupil_id: uuid.UUID, term_id: uuid.UUID
) -> EarlyYearsCard:
    """Gather one pupil's progress report for one term.

    Scoped exactly as `build` is: the report row is the gate (R12), so a
    parent reaches only their own child's, and only once it is published.
    """
    pupil = await one_or_404(db, scope.scoped_pupils(actor).where(Pupil.id == pupil_id), "pupil")
    term = await one_or_404(db, scope.scoped_terms(actor).where(Term.id == term_id), "term")
    session_name = await db.scalar(
        scope.scoped_academic_sessions(actor)
        .where(AcademicSession.id == term.academic_session_id)
        .with_only_columns(AcademicSession.name)
    )
    report = await db.scalar(
        scope.scoped_term_reports(actor).where(
            TermReport.term_id == term.id, TermReport.pupil_id == pupil_id
        )
    )
    if report is None:
        raise NotFound("No report for this pupil and term.")
    klass = await one_or_404(
        db, scope.scoped_classes(actor).where(Class.id == report.class_id), "class"
    )

    term_name = TERM_NAMES.get(term.number, "")
    class_teacher_signature, head_teacher_signature = await signatures.for_card(
        db, actor.school_id, class_id=klass.id, term=term
    )
    return EarlyYearsCard(
        school_name=await _school_name(db, actor),
        title=EARLY_YEARS_TITLE,
        subtitle=f"{term_name} TERM, {session_name or ''}".strip(", "),
        pupil_name=_full_name(pupil),
        admission_number=pupil.admission_number,
        class_name=klass.name,
        session_name=session_name or "",
        birth_date=pupil.date_of_birth,
        years_in_school=report.years_in_school,
        teachers=await _teachers(
            db, actor, class_id=klass.id, academic_session_id=term.academic_session_id
        ),
        date=report.published_at.date() if report.published_at else None,
        dominance=early_years.DOMINANCE_LABELS.get(report.dominance) if report.dominance else None,
        sections=await _form(db, actor, pupil_id=pupil_id, term_id=term.id),
        term_slug=f"progress-{term.number.value}-term",
        class_teacher_signature=class_teacher_signature,
        head_teacher_signature=head_teacher_signature,
    )


async def _teachers(
    db: AsyncSession, actor: User, *, class_id: uuid.UUID, academic_session_id: uuid.UUID
) -> str:
    """ "Teacher(s)": the lead class teacher, then anyone else who writes a section.

    An assistant class teacher is never printed, even when a section is
    assigned to them (D131).

    Read by school rather than through `scoped_users`, which shows a parent
    only themselves. Reaching here means the report may be read, and the
    names of a child's teachers are part of it — the same gate as D88.
    """
    class_teachers = select(ClassTeacher.teacher_user_id).where(
        ClassTeacher.school_id == actor.school_id,
        ClassTeacher.class_id == class_id,
        ClassTeacher.academic_session_id == academic_session_id,
    )
    class_teacher = class_teachers.where(ClassTeacher.is_lead.is_(True))
    writers = (
        select(NarrativeSectionAssignment.teacher_user_id)
        .join(NarrativeSection, NarrativeSection.id == NarrativeSectionAssignment.section_id)
        .where(
            NarrativeSectionAssignment.school_id == actor.school_id,
            NarrativeSectionAssignment.class_id == class_id,
            NarrativeSectionAssignment.academic_session_id == academic_session_id,
            NarrativeSection.report_type == ReportType.EARLY_YEARS,
            NarrativeSection.is_active.is_(True),
        )
    )
    first = list(await all_of(db, select(User.full_name).where(User.id.in_(class_teacher))))
    others = await all_of(
        db,
        select(User.full_name)
        .where(User.id.in_(writers), User.id.notin_(class_teachers))
        .order_by(User.full_name),
    )
    return ", ".join([*first, *others])


async def _form(
    db: AsyncSession, actor: User, *, pupil_id: uuid.UUID, term_id: uuid.UUID
) -> list[FormSection]:
    """The form's questions and answers, nested as the paper form nests them.

    A heading with an inner heading ("III. Curriculum Areas — 3. Sensorial")
    prints the outer once and lettered questions under the inner; a heading
    on its own numbers its questions; a heading with a single question
    prints it unnumbered.
    """
    sections = await all_of(
        db,
        scope.scoped_narrative_sections(actor)
        .where(
            NarrativeSection.is_active.is_(True),
            NarrativeSection.report_type == ReportType.EARLY_YEARS,
        )
        .order_by(NarrativeSection.display_order),
    )
    bodies = {
        entry.section_id: entry.body
        for entry in await all_of(
            db,
            select(NarrativeEntry).where(
                NarrativeEntry.school_id == actor.school_id,
                NarrativeEntry.term_id == term_id,
                NarrativeEntry.pupil_id == pupil_id,
            ),
        )
    }

    # Group consecutive sections by (outer, inner) heading first, so the
    # markers can be numbered once the size of each run is known.
    runs: list[tuple[str | None, str | None, list[NarrativeSection]]] = []
    for section in sections:
        outer, _, inner = (section.group_label or "").partition(early_years.HEADING_SEPARATOR)
        key = (outer.strip() or None, inner.strip() or None)
        if runs and (runs[-1][0], runs[-1][1]) == key:
            runs[-1][2].append(section)
        else:
            runs.append((key[0], key[1], [section]))

    form: list[FormSection] = []
    for outer, inner, members in runs:
        items = [
            FormItem(
                marker=(
                    ""
                    if len(members) == 1
                    else f"{chr(ord('a') + index)}."
                    if inner
                    else f"{index + 1}."
                ),
                label=section.label,
                body=bodies.get(section.id),
            )
            for index, section in enumerate(members)
        ]
        block = FormBlock(heading=inner, items=items)
        if form and form[-1].heading == outer:
            form[-1].blocks.append(block)
        else:
            form.append(FormSection(heading=outer, blocks=[block]))
    return form

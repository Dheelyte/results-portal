"""Load the school's phrase bank into the comment bank, section by section.

    docker compose exec api python -m app.import_phrases --dry-run
    docker compose exec api python -m app.import_phrases

Reads `seed/phrase_bank.txt` (or `--file`): `=== GROUP ===` headings,
`-- Sub-heading --` lines, and one phrase per line, each starting with a tone
tag (`[+]`, `[~]`, `[!]` or `[i]`). The tag and the headings are dropped; the
phrase is filed under every section `PLACES` gives its group or sub-heading.

A section is found by its label, as the card prints it (subject passages are
labelled with the subject's name, D130), among the active primary sections.
Placeholders such as `{name}` and `{his}` are stored as written; the picker
fills them in for the pupil (D132). Others, like `{topic}`, are the
teacher's to replace.

Safe to re-run: a phrase already in a section is skipped. A section the
school doesn't have is reported and skipped, never created.
"""

import argparse
import asyncio
import dataclasses
import pathlib
import re
import sys
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import SessionLocal
from app.models import AuditAction, CommentBank, NarrativeSection, ReportType, School
from app.services import audit

DEFAULT_FILE = pathlib.Path(__file__).parent / "seed" / "phrase_bank.txt"

CLASS_TEACHER = "class_teacher"  # the footer comment's scope (narrative.FOOTER_SCOPES)

# (GROUP, sub-heading or None for the whole group) -> section labels, or
# CLASS_TEACHER. A sub-heading entry wins over its group's.
PLACES: dict[tuple[str, str | None], tuple[str, ...]] = {
    ("LANGUAGE ARTS", "Reading"): ("Spelling & Reading", "Compr. & Poetry"),
    ("LANGUAGE ARTS", "Writing"): ("Creative Writing",),
    ("LANGUAGE ARTS", "Oral Communication"): ("Language Arts",),
    ("LANGUAGE ARTS", "Spelling"): ("Spelling & Reading",),
    ("LANGUAGE ARTS", "Penmanship"): ("Penmanship",),
    ("LANGUAGE ARTS", "Other Skills"): ("Language Arts", "Structure"),
    ("MATHEMATICS", None): ("Mathematics",),
    ("SCIENCE", None): ("Science",),
    ("SOCIAL STUDIES", None): ("Social Studies",),
    ("COMPUTER SKILLS", None): ("Computer",),
    ("ART AND MUSIC", None): ("Creative Art",),
    ("PHYSICAL EDUCATION", None): ("Physical/Health Education",),
    ("WORK AND STUDY HABITS", None): ("Work/Study Habits",),
    ("ATTENDANCE AND PUNCTUALITY", None): ("Attendance/Tardiness",),
    ("ATTITUDE", None): ("Attitude",),
    ("CLASSROOM BEHAVIOUR", None): ("Classroom Behaviour",),
    ("OUTSIDE BEHAVIOUR", None): ("Outside Behaviour",),
    ("CHARACTER DEVELOPMENT", None): ("Character Development",),
    ("PEER RELATIONS", None): ("Peer Relations",),
    ("PERSONAL DEVELOPMENT", None): ("Personal Development",),
    ("STRUGGLING STUDENTS", None): ("Performance",),
    ("AVERAGE STUDENTS", None): ("Performance",),
    ("GIFTED STUDENTS", None): ("Performance",),
    ("NEW AND TRANSFER STUDENTS", None): (CLASS_TEACHER,),
    ("TESTING NOTIFICATION", None): (CLASS_TEACHER,),
    ("END OF YEAR", "To Students"): (CLASS_TEACHER,),
    ("END OF YEAR", "To Parents"): (CLASS_TEACHER,),
    # Thanks to volunteers aren't about a pupil, so they have no place.
    ("END OF YEAR", "To Volunteers"): (),
}

_GROUP = re.compile(r"^===\s*(.+?)\s*===$")
_SUBHEADING = re.compile(r"^--\s*(.+?)\s*--$")
_PHRASE = re.compile(r"^\[[+~!i]\]\s*(.+)$")


@dataclasses.dataclass(frozen=True)
class Phrase:
    group: str
    subheading: str | None
    text: str


def parse(source: str) -> list[Phrase]:
    """Every phrase in the file, with the group and sub-heading it sits under."""
    phrases: list[Phrase] = []
    group: str | None = None
    subheading: str | None = None
    for raw in source.splitlines():
        line = raw.strip()
        if match := _GROUP.match(line):
            group, subheading = match.group(1).upper(), None
        elif match := _SUBHEADING.match(line):
            subheading = match.group(1)
        elif (match := _PHRASE.match(line)) and group is not None:
            phrases.append(Phrase(group, subheading, match.group(1).strip()))
    return phrases


def places_for(phrase: Phrase) -> tuple[str, ...] | None:
    """Where a phrase goes, or None when `PLACES` doesn't say."""
    if (phrase.group, phrase.subheading) in PLACES:
        return PLACES[(phrase.group, phrase.subheading)]
    return PLACES.get((phrase.group, None))


@dataclasses.dataclass
class Outcome:
    added: dict[str, int] = dataclasses.field(default_factory=dict)
    already_there: int = 0
    missing_sections: set[str] = dataclasses.field(default_factory=set)
    unplaced_groups: set[str] = dataclasses.field(default_factory=set)
    not_placed: int = 0


async def load(
    session: AsyncSession, school_id: uuid.UUID, phrases: list[Phrase], *, dry_run: bool
) -> Outcome:
    sections = (
        await session.execute(
            select(NarrativeSection.label, NarrativeSection.code).where(
                NarrativeSection.school_id == school_id,
                NarrativeSection.report_type == ReportType.PRIMARY,
                NarrativeSection.is_active.is_(True),
            )
        )
    ).all()
    code_by_label = {label.casefold(): code for label, code in sections}
    codes = {CLASS_TEACHER: CLASS_TEACHER}
    codes.update(code_by_label)

    existing = {
        (scope, text)
        for scope, text in (
            await session.execute(
                select(CommentBank.scope, CommentBank.text).where(
                    CommentBank.school_id == school_id
                )
            )
        ).all()
    }

    outcome = Outcome()
    for phrase in phrases:
        targets = places_for(phrase)
        if targets is None:
            outcome.unplaced_groups.add(
                phrase.group + (f" / {phrase.subheading}" if phrase.subheading else "")
            )
            outcome.not_placed += 1
            continue
        for label in targets:
            scope = codes.get(label.casefold())
            if scope is None:
                outcome.missing_sections.add(label)
                continue
            if (scope, phrase.text) in existing:
                outcome.already_there += 1
                continue
            existing.add((scope, phrase.text))
            outcome.added[label] = outcome.added.get(label, 0) + 1
            if not dry_run:
                session.add(CommentBank(school_id=school_id, scope=scope, text=phrase.text))

    if not dry_run and outcome.added:
        await audit.record(
            session,
            school_id=school_id,
            action=AuditAction.COMMENT_BANK_ENTRY_CREATED,
            entity_type="comment_bank",
            after={"imported": sum(outcome.added.values()), "by_section": outcome.added},
            reason="python -m app.import_phrases",
        )
        await session.commit()
    return outcome


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--file", type=pathlib.Path, default=DEFAULT_FILE)
    parser.add_argument(
        "--dry-run", action="store_true", help="Report what would be added without writing."
    )
    args = parser.parse_args(argv)

    phrases = parse(args.file.read_text(encoding="utf-8"))

    async def run() -> list[tuple[str, Outcome]]:
        async with SessionLocal() as session:
            schools = (await session.execute(select(School.id, School.name))).all()
            return [
                (name, await load(session, school_id, phrases, dry_run=args.dry_run))
                for school_id, name in schools
            ]

    print(f"Read {len(phrases)} phrases from {args.file.name}.")
    for name, outcome in asyncio.run(run()):
        verb = "Would add" if args.dry_run else "Added"
        print(f"\n{name}: {verb} {sum(outcome.added.values())} phrases.")
        for label, count in sorted(outcome.added.items()):
            print(f"  {count:4d}  {label}")
        if outcome.already_there:
            print(f"Skipped {outcome.already_there} already in the bank.")
        if outcome.missing_sections:
            print(
                "No active section with these labels, so their phrases were skipped: "
                + ", ".join(sorted(outcome.missing_sections))
            )
        if outcome.unplaced_groups:
            print(
                f"{outcome.not_placed} phrases under headings with no mapping: "
                + ", ".join(sorted(outcome.unplaced_groups))
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""The school's phrase bank import (`python -m app.import_phrases`)."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import import_phrases
from app.import_phrases import CLASS_TEACHER, Phrase, load, parse, places_for
from app.models import CommentBank


def test_the_file_parses_and_every_heading_has_a_place() -> None:
    phrases = parse(import_phrases.DEFAULT_FILE.read_text(encoding="utf-8"))
    assert len(phrases) > 300
    assert [phrase for phrase in phrases if places_for(phrase) is None] == []
    # Tags and headings are dropped; placeholders kept.
    first = phrases[0]
    assert (first.group, first.subheading) == ("LANGUAGE ARTS", "Reading")
    assert first.text.startswith("{name} reads fluently")


def test_a_sub_heading_mapping_wins_over_its_group() -> None:
    assert places_for(Phrase("LANGUAGE ARTS", "Writing", "x")) == ("Creative Writing",)
    assert places_for(Phrase("MATHEMATICS", "Struggling", "x")) == ("Mathematics",)
    assert places_for(Phrase("END OF YEAR", "To Volunteers", "x")) == ()
    assert places_for(Phrase("NOT A GROUP", None, "x")) is None


async def test_loads_by_section_label_skips_missing_and_is_rerunnable(
    session: AsyncSession, world
) -> None:
    phrases = [
        Phrase("WORK AND STUDY HABITS", "Homework", "{name} hands in homework on time."),
        Phrase("NEW AND TRANSFER STUDENTS", None, "{name} is settling in well."),
        Phrase("MATHEMATICS", None, "{name} knows {his} number facts."),
    ]

    dry = await load(session, world.school.id, phrases, dry_run=True)
    assert dry.added == {"Work/Study Habits": 1, CLASS_TEACHER: 1}
    assert dry.missing_sections == {"Mathematics"}  # no subject passages in this world
    assert (await session.execute(select(CommentBank))).scalars().all() == []

    done = await load(session, world.school.id, phrases, dry_run=False)
    assert done.added == dry.added
    rows = {(row.scope, row.text) for row in (await session.execute(select(CommentBank))).scalars()}
    assert rows == {
        (world.work_habits.code, "{name} hands in homework on time."),
        (CLASS_TEACHER, "{name} is settling in well."),
    }

    again = await load(session, world.school.id, phrases, dry_run=False)
    assert again.added == {}
    assert again.already_there == 2


async def test_every_mapped_section_exists_on_the_schools_card(
    session: AsyncSession, school
) -> None:
    """Against the card as seeded: no phrase is lost to a label typo."""
    from app.seed.reference import seed_reference

    await seed_reference(session, school.id)
    await session.commit()
    phrases = parse(import_phrases.DEFAULT_FILE.read_text(encoding="utf-8"))

    outcome = await load(session, school.id, phrases, dry_run=True)
    assert outcome.missing_sections == set()
    assert outcome.unplaced_groups == set()
    assert sum(outcome.added.values()) > 300

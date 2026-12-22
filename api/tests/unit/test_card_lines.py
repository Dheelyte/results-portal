"""The score table's rows, in card order (docs/DECISIONS.md D135).

A group's subjects must sit together under the heading's spanning cell. When
one was sorted away from its siblings, the rows between took an extra cell
and every column after the subject name slid one to the right.
"""

import uuid
from decimal import Decimal
from types import SimpleNamespace

from app.services import reportcard


def subject(name: str, order: int, parent=None, is_group: bool = False):
    return SimpleNamespace(
        id=uuid.uuid4(),
        name=name,
        display_order=order,
        parent_subject_id=parent.id if parent else None,
        is_group=is_group,
    )


def entry(average: str | None = None, grade: str | None = None):
    columns = ("ca_test_1", "ca_test_2", "ca_test_3", "ca_test_4", "ca_test_5")
    values = dict.fromkeys(columns)
    values.update(mid_term_test=None, exam=None, ca_test_total=None)
    return SimpleNamespace(
        **values,
        period_average=Decimal(average) if average else None,
        grade_letter=grade,
    )


def lines_for(subjects, headings, bands=()):
    rows = [(entry(), s) for s in subjects]
    return reportcard._subject_lines(
        rows, headings={h.id: h for h in headings}, prior={}, prior_terms=[], bands=bands
    )


def test_a_groups_subjects_are_kept_together_under_the_heading() -> None:
    """Every subject at display order 0, so the query's order is by name and
    interleaves English's children with Geography and History."""
    english = subject("English", 0, is_group=True)
    rows = [
        subject("Creative Writing", 0, english),
        subject("Geography", 0),
        subject("History", 0),
        subject("Language Arts", 0, english),
        subject("Mathematics", 0),
        subject("Spelling", 0, english),
    ]

    lines = lines_for(rows, [english])

    assert [line.name for line in lines] == [
        "CREATIVE WRITING",
        "LANGUAGE ARTS",
        "SPELLING",
        "GEOGRAPHY",
        "HISTORY",
        "MATHEMATICS",
    ]
    first = lines[0]
    assert (first.starts_group, first.group_name, first.group_size) == (True, "ENGLISH", 3)
    assert [line.in_group for line in lines] == [True, True, True, False, False, False]
    assert [line.starts_group for line in lines[1:]] == [False] * 5


def test_a_group_sits_where_its_heading_is_ordered() -> None:
    english = subject("English", 2, is_group=True)
    rows = [
        subject("Mathematics", 1),
        subject("Spelling", 0, english),
        subject("Science", 3),
        subject("Structure", 1, english),
    ]

    names = [line.name for line in lines_for(rows, [english])]

    assert names == ["MATHEMATICS", "SPELLING", "STRUCTURE", "SCIENCE"]


def test_a_group_whose_heading_cant_be_read_still_starts_a_rail_cell() -> None:
    """Without the heading's name the first row still opens the spanning cell;
    a row with no cell at all would pull its columns one to the left."""
    hidden = subject("English", 0, is_group=True)
    rows = [
        subject("Spelling", 5, hidden),
        subject("Mathematics", 1),
        subject("Structure", 6, hidden),
    ]

    lines = lines_for(rows, [])

    assert [line.name for line in lines] == ["MATHEMATICS", "SPELLING", "STRUCTURE"]
    assert (lines[1].starts_group, lines[1].group_name, lines[1].group_size) == (True, None, 2)

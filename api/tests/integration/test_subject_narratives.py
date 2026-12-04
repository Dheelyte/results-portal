"""A narrative passage per subject, written by its teacher (docs/DECISIONS.md D130).

Primary 5 in the shared `world` is the useful class: Teacher B is its class
teacher and teaches it Mathematics; Teacher A teaches it French without being
its class teacher; the Specialist teaches it Computer. So each of the three
subject passages belongs to a different person, and only one of them to the
class teacher.
"""

import pytest
from httpx import AsyncClient
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import (
    ClassTermState,
    ClassTermStatus,
    NarrativeEntry,
    NarrativeSection,
    TeachingAssignment,
)
from app.services import narrative, reportcard

API = settings.api_v1_prefix


@pytest.fixture
async def subjects_written(session: AsyncSession, world) -> dict[str, NarrativeSection]:
    """Every scored subject's passage, as the class page creates them."""
    await narrative.ensure_subject_sections(session, world.school.id)
    await session.commit()
    sections = (
        await session.execute(
            select(NarrativeSection).where(NarrativeSection.subject_id.is_not(None))
        )
    ).scalars()
    return {section.label: section for section in sections}


def term(world) -> dict[str, str]:
    return {"term_id": str(world.term.id)}


async def chidis_page(client: AsyncClient, world, headers) -> dict:
    response = await client.get(
        f"{API}/pupils/{world.pupils['chidi'].id}/narrative", params=term(world), headers=headers
    )
    assert response.status_code == 200, response.text
    return response.json()


async def test_offering_subjects_to_a_class_gives_each_its_passage(
    client: AsyncClient, world, headers_for, session: AsyncSession
) -> None:
    admin = await headers_for(world.admin)
    response = await client.put(
        f"{API}/classes/{world.class_5b.id}/subjects",
        json={"subject_ids": [str(world.maths_5b.subject_id), str(world.french_5b.subject_id)]},
        headers=admin,
    )
    assert response.status_code == 200, response.text

    sections = (
        (
            await session.execute(
                select(NarrativeSection).where(NarrativeSection.subject_id.is_not(None))
            )
        )
        .scalars()
        .all()
    )
    assert {section.label for section in sections} == {"Mathematics", "French"}
    assert all(section.group_label == "Area of Curriculum" for section in sections)
    assert all(section.code.startswith("A.") for section in sections)


async def test_the_class_writes_its_own_subjects_first_in_the_curriculum_block(
    client: AsyncClient, world, headers_for, subjects_written
) -> None:
    page = await chidis_page(client, world, await headers_for(world.teacher_b))

    codes = [passage["code"] for passage in page["passages"]]
    labels = [passage["label"] for passage in page["passages"]]
    # Primary 5's three subjects, then the class teacher's sections.
    assert sorted(labels[:3]) == ["Computer", "French", "Mathematics"]
    assert codes[3:] == ["A.computer_skills", "B"]


async def test_each_subject_passage_is_its_teachers_alone(
    client: AsyncClient, world, headers_for, subjects_written
) -> None:
    def writable(page: dict) -> set[str]:
        return {passage["label"] for passage in page["passages"] if passage["writable"]}

    class_teacher = await chidis_page(client, world, await headers_for(world.teacher_b))
    french_teacher = await chidis_page(client, world, await headers_for(world.teacher_a))
    specialist = await chidis_page(client, world, await headers_for(world.specialist))

    # Teacher B teaches Primary 5 Mathematics; French and Computer aren't hers.
    assert writable(class_teacher) == {"Mathematics", "Computer Skills", "Work/Study Habits"}
    assert writable(french_teacher) == {"French"}
    assert writable(specialist) == {"Computer"}

    authors = {p["label"]: p["author_name"] for p in class_teacher["passages"]}
    assert authors["French"] == "Teacher A"
    assert authors["Computer"] == "The Specialist"
    assert authors["Work/Study Habits"] is None


async def test_the_class_teacher_cannot_write_another_teachers_subject(
    client: AsyncClient, world, headers_for, subjects_written
) -> None:
    response = await client.put(
        f"{API}/pupils/{world.pupils['chidi'].id}/narrative",
        params=term(world),
        json={"passages": [{"section_id": str(subjects_written["French"].id), "body": "Bien."}]},
        headers=await headers_for(world.teacher_b),
    )

    assert response.status_code == 422
    assert "written by another teacher" in response.text


async def test_the_subject_teacher_writes_the_whole_class_on_one_page(
    client: AsyncClient, world, headers_for, subjects_written
) -> None:
    teacher = await headers_for(world.teacher_a)
    url = f"{API}/class-subjects/{world.french_5b.id}/narrative"

    before = await client.get(url, params=term(world), headers=teacher)
    assert before.status_code == 200, before.text
    body = before.json()
    assert body["label"] == "French"
    assert body["writable"] is True
    assert [row["first_name"] for row in body["rows"]] == ["Chidi"]
    assert body["written"] == 0

    saved = await client.put(
        url,
        params=term(world),
        json={"rows": [{"pupil_id": str(world.pupils["chidi"].id), "body": "Reads aloud well.  "}]},
        headers=teacher,
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["written"] == 1
    assert saved.json()["rows"][0]["body"] == "Reads aloud well."

    # The class teacher sees it, read-only, on the pupil's page.
    page = await chidis_page(client, world, await headers_for(world.teacher_b))
    french = next(p for p in page["passages"] if p["label"] == "French")
    assert french["body"] == "Reads aloud well."
    assert french["is_complete"] is True
    assert french["writable"] is False

    # And the teacher's own list counts it.
    work = (await client.get(f"{API}/my/assignments", headers=teacher)).json()
    line = next(a for a in work["assignments"] if a["class_subject_id"] == str(world.french_5b.id))
    assert line["narrative_written"] == 1
    assert line["report_type"] == "primary"


async def test_nobody_else_writes_the_subject_page(
    client: AsyncClient, world, headers_for, subjects_written
) -> None:
    url = f"{API}/class-subjects/{world.french_5b.id}/narrative"
    payload = {"rows": [{"pupil_id": str(world.pupils["chidi"].id), "body": "Hello"}]}

    # The class teacher can't even see another teacher's class-subject.
    as_class_teacher = await client.put(
        url, params=term(world), json=payload, headers=await headers_for(world.teacher_b)
    )
    assert as_class_teacher.status_code == 404

    # An admin sees it, but doesn't teach it.
    admin = await headers_for(world.admin)
    read = await client.get(url, params=term(world), headers=admin)
    assert read.status_code == 200
    assert read.json()["writable"] is False
    as_admin = await client.put(url, params=term(world), json=payload, headers=admin)
    assert as_admin.status_code == 403


async def test_a_pupil_from_another_class_is_refused(
    client: AsyncClient, world, headers_for, subjects_written
) -> None:
    response = await client.put(
        f"{API}/class-subjects/{world.french_5b.id}/narrative",
        params=term(world),
        json={"rows": [{"pupil_id": str(world.pupils["ada"].id), "body": "Hello"}]},
        headers=await headers_for(world.teacher_a),
    )

    assert response.status_code == 422
    assert str(world.pupils["ada"].id) in response.json()["errors"]


async def test_a_subject_with_no_teacher_waits_for_one(
    client: AsyncClient, world, headers_for, subjects_written, session: AsyncSession
) -> None:
    await session.execute(
        delete(TeachingAssignment).where(TeachingAssignment.class_subject_id == world.french_5b.id)
    )
    await session.commit()
    class_teacher = await headers_for(world.teacher_b)

    page = await chidis_page(client, world, class_teacher)
    french = next(p for p in page["passages"] if p["label"] == "French")
    assert french["writable"] is False
    assert french["author_name"] is None

    progress = (
        await client.get(
            f"{API}/classes/{world.class_5b.id}/progress", params=term(world), headers=class_teacher
        )
    ).json()
    [chidi] = progress["pupils"]
    assert "French (no teacher assigned)" in chidi["missing_sections"]


async def test_the_submission_gate_counts_every_subject_passage(
    client: AsyncClient, world, headers_for, subjects_written
) -> None:
    class_teacher = await headers_for(world.teacher_b)
    chidi = str(world.pupils["chidi"].id)
    page = await chidis_page(client, world, class_teacher)
    await client.put(
        f"{API}/pupils/{chidi}/narrative",
        params=term(world),
        json={
            "passages": [
                {"section_id": p["section_id"], "body": "Done."}
                for p in page["passages"]
                if p["writable"]
            ]
        },
        headers=class_teacher,
    )

    def missing(progress: dict) -> list[str]:
        return progress["pupils"][0]["missing_sections"]

    url = f"{API}/classes/{world.class_5b.id}/progress"
    progress = (await client.get(url, params=term(world), headers=class_teacher)).json()
    assert sorted(missing(progress)) == ["Computer", "French"]

    await client.put(
        f"{API}/class-subjects/{world.french_5b.id}/narrative",
        params=term(world),
        json={"rows": [{"pupil_id": chidi, "body": "Bien."}]},
        headers=await headers_for(world.teacher_a),
    )
    await client.put(
        f"{API}/class-subjects/{world.computer_5b.id}/narrative",
        params=term(world),
        json={"rows": [{"pupil_id": chidi, "body": "Types fast."}]},
        headers=await headers_for(world.specialist),
    )

    progress = (await client.get(url, params=term(world), headers=class_teacher)).json()
    assert missing(progress) == []
    assert progress["pupils"][0]["sections_total"] == 5


async def test_a_subject_passage_follows_the_subjects_name(
    client: AsyncClient, world, headers_for, subjects_written, session: AsyncSession
) -> None:
    admin = await headers_for(world.admin)
    response = await client.patch(
        f"{API}/subjects/{world.french_5b.subject_id}",
        json={"name": "French Language"},
        headers=admin,
    )
    assert response.status_code == 200, response.text

    section = await session.get(NarrativeSection, subjects_written["French"].id)
    await session.refresh(section)
    assert section.label == "French Language"


async def test_the_admin_cannot_rename_retire_delete_or_hand_over_a_subject_passage(
    client: AsyncClient, world, headers_for, subjects_written
) -> None:
    admin = await headers_for(world.admin)
    sections = (await client.get(f"{API}/narrative-sections", headers=admin)).json()
    french = next(s for s in sections if s["label"] == "French")
    assert french["subject_id"] == str(world.french_5b.subject_id)

    renamed = [{**s, "label": "Languages"} if s["id"] == french["id"] else s for s in sections]
    response = await client.put(
        f"{API}/narrative-sections", json={"sections": renamed}, headers=admin
    )
    assert response.status_code == 422
    assert "Subjects page" in response.text

    retired = [{**s, "is_active": False} if s["id"] == french["id"] else s for s in sections]
    response = await client.put(
        f"{API}/narrative-sections", json={"sections": retired}, headers=admin
    )
    assert response.status_code == 422

    response = await client.delete(f"{API}/narrative-sections/{french['id']}", headers=admin)
    assert response.status_code == 422

    response = await client.put(
        f"{API}/classes/{world.class_5b.id}/narrative-assignments",
        json={"assignments": [{"section_id": french["id"], "teacher_user_id": str(world.head.id)}]},
        headers=admin,
    )
    assert response.status_code == 422


async def test_an_unused_subject_is_deleted_with_its_passage(
    client: AsyncClient, world, headers_for, session: AsyncSession
) -> None:
    admin = await headers_for(world.admin)
    created = await client.post(f"{API}/subjects", json={"name": "Latin"}, headers=admin)
    assert created.status_code == 201, created.text
    subject_id = created.json()["id"]
    await narrative.ensure_subject_sections(session, world.school.id)
    await session.commit()

    response = await client.delete(f"{API}/subjects/{subject_id}", headers=admin)

    assert response.status_code == 204, response.text
    left = await session.scalar(select(NarrativeSection).where(NarrativeSection.label == "Latin"))
    assert left is None


async def test_the_card_prints_the_classes_subject_passages(
    client: AsyncClient, world, headers_for, subjects_written, session: AsyncSession
) -> None:
    await client.put(
        f"{API}/class-subjects/{world.french_5b.id}/narrative",
        params=term(world),
        json={"rows": [{"pupil_id": str(world.pupils["chidi"].id), "body": "Bien."}]},
        headers=await headers_for(world.teacher_a),
    )

    groups = await reportcard._narrative(
        session,
        world.admin,
        pupil_id=world.pupils["chidi"].id,
        term=world.term,
        klass=world.class_5b,
    )

    [(letter, group, items), (b, _, _)] = groups
    assert (letter, group, b) == ("A", "Area of Curriculum", "B")
    printed = {label: body for _, label, body in items}
    assert printed["French"] == "Bien."
    assert set(printed) == {"Mathematics", "French", "Computer", "Computer Skills"}


async def test_an_approved_card_keeps_what_was_written(
    world, subjects_written, session: AsyncSession
) -> None:
    """A section retired after approval still prints; an empty one doesn't."""
    chidi = world.pupils["chidi"].id
    for section in (world.work_habits, world.computer_skills):
        session.add(
            NarrativeEntry(
                school_id=world.school.id,
                term_id=world.term.id,
                pupil_id=chidi,
                section_id=section.id,
                body=f"About {section.label}.",
            )
        )
    session.add(
        ClassTermStatus(
            school_id=world.school.id,
            class_id=world.class_5b.id,
            term_id=world.term.id,
            state=ClassTermState.APPROVED,
        )
    )
    retired = await session.get(NarrativeSection, world.computer_skills.id)
    retired.is_active = False
    await session.commit()

    groups = await reportcard._narrative(
        session, world.admin, pupil_id=chidi, term=world.term, klass=world.class_5b
    )

    printed = [label for _, _, items in groups for _, label, _ in items]
    assert printed == ["Computer Skills", "Work/Study Habits"]


async def test_an_early_years_class_has_no_subject_passages(
    client: AsyncClient, world, headers_for, subjects_written
) -> None:
    admin = await headers_for(world.admin)
    await client.patch(
        f"{API}/classes/{world.class_5b.id}", json={"report_type": "early_years"}, headers=admin
    )

    response = await client.get(
        f"{API}/class-subjects/{world.french_5b.id}/narrative",
        params=term(world),
        headers=await headers_for(world.teacher_a),
    )

    assert response.status_code == 422

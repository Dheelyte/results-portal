"""A lead class teacher and any number of assistants (docs/DECISIONS.md D131).

Primary 5 in the shared `world`: Teacher B is its class teacher, so its
lead. Teacher A teaches it French but is not a class teacher of it — until
these tests make them its assistant.
"""

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import ClassTeacher
from app.services import reportcard

API = settings.api_v1_prefix


def term(world) -> dict[str, str]:
    return {"term_id": str(world.term.id)}


@pytest.fixture
async def assistant(client: AsyncClient, world, headers_for) -> dict:
    """Teacher A, made assistant class teacher of Primary 5 by an admin."""
    response = await client.post(
        f"{API}/classes/{world.class_5b.id}/assistant-class-teachers",
        json={"teacher_user_id": str(world.teacher_a.id)},
        headers=await headers_for(world.admin),
    )
    assert response.status_code == 201, response.text
    assert response.json()["is_lead"] is False
    return response.json()


async def test_the_class_lists_its_lead_first_then_its_assistants(
    client: AsyncClient, world, headers_for, assistant
) -> None:
    response = await client.get(
        f"{API}/classes/{world.class_5b.id}/class-teachers",
        headers=await headers_for(world.admin),
    )
    assert response.status_code == 200, response.text
    assert [(row["teacher_user_id"], row["is_lead"]) for row in response.json()] == [
        (str(world.teacher_b.id), True),
        (str(world.teacher_a.id), False),
    ]

    lead = await client.get(
        f"{API}/classes/{world.class_5b.id}/class-teacher",
        headers=await headers_for(world.admin),
    )
    assert lead.json()["teacher_user_id"] == str(world.teacher_b.id)


async def test_an_assistant_writes_the_class_teachers_narrative_sections(
    client: AsyncClient, world, headers_for, assistant
) -> None:
    response = await client.put(
        f"{API}/pupils/{world.pupils['chidi'].id}/narrative",
        params=term(world),
        json={"passages": [{"section_id": str(world.work_habits.id), "body": "Works steadily."}]},
        headers=await headers_for(world.teacher_a),
    )
    assert response.status_code == 200, response.text


async def test_an_assistant_still_cant_write_a_section_assigned_to_someone_else(
    client: AsyncClient, world, headers_for, assistant
) -> None:
    """Computer Skills is the Specialist's in Primary 4; make Teacher A assistant
    there too and they still can't write it."""
    await client.post(
        f"{API}/classes/{world.class_4a.id}/assistant-class-teachers",
        json={"teacher_user_id": str(world.teacher_b.id)},
        headers=await headers_for(world.admin),
    )
    response = await client.put(
        f"{API}/pupils/{world.pupils['ada'].id}/narrative",
        params=term(world),
        json={"passages": [{"section_id": str(world.computer_skills.id), "body": "Types well."}]},
        headers=await headers_for(world.teacher_b),
    )
    assert response.status_code in (403, 422), response.text


async def test_an_assistant_records_attendance_and_writes_the_comment(
    client: AsyncClient, world, headers_for, assistant
) -> None:
    headers = await headers_for(world.teacher_a)
    pupil = str(world.pupils["chidi"].id)

    attendance = await client.put(
        f"{API}/classes/{world.class_5b.id}/attendance",
        params=term(world),
        json={"rows": [{"pupil_id": pupil, "times_present": 50, "times_absent": 10}]},
        headers=headers,
    )
    assert attendance.status_code == 200, attendance.text

    comments = await client.put(
        f"{API}/classes/{world.class_5b.id}/comments",
        params=term(world),
        json={"rows": [{"pupil_id": pupil, "comment": "A good term."}]},
        headers=headers,
    )
    assert comments.status_code == 200, comments.text


async def test_only_the_lead_may_submit(client: AsyncClient, world, headers_for, assistant) -> None:
    headers = await headers_for(world.teacher_a)
    progress = await client.get(
        f"{API}/classes/{world.class_5b.id}/progress", params=term(world), headers=headers
    )
    assert progress.status_code == 200, progress.text
    assert progress.json()["may_submit"] is False

    submit = await client.post(
        f"{API}/classes/{world.class_5b.id}/submit", params=term(world), headers=headers
    )
    assert submit.status_code == 403, submit.text
    assert "lead class teacher" in submit.json()["detail"]

    lead = await client.get(
        f"{API}/classes/{world.class_5b.id}/progress",
        params=term(world),
        headers=await headers_for(world.teacher_b),
    )
    assert lead.json()["may_submit"] is True


async def test_the_card_prints_only_the_lead(world, session: AsyncSession, assistant) -> None:
    names = await reportcard._teachers(
        session,
        world.admin,
        class_id=world.class_5b.id,
        academic_session_id=world.academic_session.id,
    )
    assert names == world.teacher_b.full_name


async def test_an_assistant_needs_a_lead_and_is_added_once(
    client: AsyncClient, world, headers_for, session: AsyncSession, assistant
) -> None:
    admin = await headers_for(world.admin)

    again = await client.post(
        f"{API}/classes/{world.class_5b.id}/assistant-class-teachers",
        json={"teacher_user_id": str(world.teacher_a.id)},
        headers=admin,
    )
    assert again.status_code == 409, again.text

    the_lead = await client.post(
        f"{API}/classes/{world.class_5b.id}/assistant-class-teachers",
        json={"teacher_user_id": str(world.teacher_b.id)},
        headers=admin,
    )
    assert the_lead.status_code == 409, the_lead.text

    # A class with no lead yet takes no assistant.
    await session.execute(
        ClassTeacher.__table__.delete().where(ClassTeacher.class_id == world.class_4a.id)
    )
    await session.commit()
    leaderless = await client.post(
        f"{API}/classes/{world.class_4a.id}/assistant-class-teachers",
        json={"teacher_user_id": str(world.teacher_b.id)},
        headers=admin,
    )
    assert leaderless.status_code == 422, leaderless.text


async def test_removing_an_assistant_ends_their_access_and_the_lead_cant_be_removed(
    client: AsyncClient, world, headers_for, assistant
) -> None:
    admin = await headers_for(world.admin)

    lead = await client.delete(
        f"{API}/classes/{world.class_5b.id}/assistant-class-teachers/{world.teacher_b.id}",
        headers=admin,
    )
    assert lead.status_code == 422, lead.text

    removed = await client.delete(
        f"{API}/classes/{world.class_5b.id}/assistant-class-teachers/{world.teacher_a.id}",
        headers=admin,
    )
    assert removed.status_code == 204, removed.text

    response = await client.put(
        f"{API}/classes/{world.class_5b.id}/attendance",
        params=term(world),
        json={
            "rows": [
                {"pupil_id": str(world.pupils["chidi"].id), "times_present": 50, "times_absent": 10}
            ]
        },
        headers=await headers_for(world.teacher_a),
    )
    assert response.status_code == 403, response.text


async def test_making_an_assistant_the_lead_replaces_the_lead(
    client: AsyncClient, world, headers_for, session: AsyncSession, assistant
) -> None:
    response = await client.put(
        f"{API}/classes/{world.class_5b.id}/class-teacher",
        json={"teacher_user_id": str(world.teacher_a.id)},
        headers=await headers_for(world.admin),
    )
    assert response.status_code == 200, response.text
    assert response.json()["is_lead"] is True

    rows = (
        (
            await session.execute(
                select(ClassTeacher).where(ClassTeacher.class_id == world.class_5b.id)
            )
        )
        .scalars()
        .all()
    )
    assert [(row.teacher_user_id, row.is_lead) for row in rows] == [(world.teacher_a.id, True)]


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/classes/{class_id}/class-teachers"),
        ("POST", "/classes/{class_id}/assistant-class-teachers"),
        ("DELETE", "/classes/{class_id}/assistant-class-teachers/{teacher_id}"),
    ],
)
async def test_only_an_admin_manages_class_teachers(
    client: AsyncClient, world, headers_for, method: str, path: str
) -> None:
    url = API + path.format(class_id=world.class_5b.id, teacher_id=world.teacher_a.id)
    for user in (world.teacher_b, world.head, world.parent):
        response = await client.request(
            method,
            url,
            json={"teacher_user_id": str(world.teacher_a.id)} if method == "POST" else None,
            headers=await headers_for(user),
        )
        assert response.status_code == 403, (user.full_name, response.text)

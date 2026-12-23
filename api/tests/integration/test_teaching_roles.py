"""Head teachers and admins who teach (docs/DECISIONS.md D123).

Either can be made a class teacher or a subject teacher. The role grant is
scoped, so it lets them act only where an assignment names them. D123 also
kept a head teacher from approving a class they teach in; D141 dropped that,
so the head teacher and the admin each decide on every class.
"""

import uuid

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ClassTermState, ClassTermStatus

API = "/api/v1"


async def assign_subject(client, admin, class_subject_id, teacher_id) -> None:
    response = await client.put(
        f"{API}/class-subjects/{class_subject_id}/teacher",
        headers=admin,
        json={"teacher_user_id": str(teacher_id)},
    )
    assert response.status_code == 200, response.text


async def assign_class(client, admin, class_id, teacher_id) -> None:
    response = await client.put(
        f"{API}/classes/{class_id}/class-teacher",
        headers=admin,
        json={"teacher_user_id": str(teacher_id)},
    )
    assert response.status_code == 200, response.text


async def test_a_head_teacher_or_admin_can_be_assigned(
    client: AsyncClient, world, headers_for
) -> None:
    admin = await headers_for(world.admin)

    await assign_subject(client, admin, world.maths_4a.id, world.head.id)
    await assign_subject(client, admin, world.french_4a.id, world.admin.id)
    await assign_class(client, admin, world.class_5b.id, world.head.id)


async def test_my_work_is_only_what_is_assigned(client: AsyncClient, world, headers_for) -> None:
    """A school-wide scope must not turn "my work" into every class."""
    admin = await headers_for(world.admin)
    await assign_subject(client, admin, world.maths_4a.id, world.head.id)
    head = await headers_for(world.head)

    body = (await client.get(f"{API}/my/assignments", headers=head)).json()

    assert [row["class_subject_id"] for row in body["assignments"]] == [str(world.maths_4a.id)]
    assert body["class_teacher_of"] == []


async def test_an_unassigned_head_teacher_cannot_enter_scores(
    client: AsyncClient, world, headers_for
) -> None:
    head = await headers_for(world.head)
    pupil = next(iter(world.pupils.values()))
    period = str(uuid.uuid4())  # refused on the class-subject before the period matters

    response = await client.put(
        f"{API}/class-subjects/{world.maths_4a.id}/entries",
        headers=head,
        json={
            "assessment_period_id": period,
            "rows": [{"pupil_id": str(pupil.id), "ca_test_1": "5"}],
        },
    )

    assert response.status_code in (403, 404), response.text


async def test_a_head_teacher_decides_on_a_class_they_teach_in(
    client: AsyncClient, world, headers_for, session: AsyncSession
) -> None:
    """D141: teaching in a class, as class teacher or for a subject, no
    longer stops the head teacher approving it."""
    session.add(
        ClassTermStatus(
            school_id=world.school.id,
            class_id=world.class_4a.id,
            term_id=world.term.id,
            state=ClassTermState.SUBMITTED,
        )
    )
    await session.commit()
    admin = await headers_for(world.admin)
    await assign_class(client, admin, world.class_4a.id, world.head.id)
    await assign_subject(client, admin, world.maths_4a.id, world.head.id)
    head = await headers_for(world.head)
    params = {"term_id": str(world.term.id)}

    review = await client.get(
        f"{API}/classes/{world.class_4a.id}/review", headers=head, params=params
    )
    queue = (await client.get(f"{API}/review/queue", headers=head, params=params)).json()

    assert review.status_code == 200, review.text
    assert review.json()["decision_blocked"] is None
    assert all(row["decision_blocked"] is None for row in queue)


async def test_an_admin_decides_on_any_class(
    client: AsyncClient, world, headers_for, session: AsyncSession
) -> None:
    """D141: the admin approves or returns any class, alongside the head
    teacher, and sees every submitted class in their queue."""
    for klass in (world.class_4a, world.class_5b):
        session.add(
            ClassTermStatus(
                school_id=world.school.id,
                class_id=klass.id,
                term_id=world.term.id,
                state=ClassTermState.SUBMITTED,
            )
        )
    await session.commit()
    admin = await headers_for(world.admin)
    params = {"term_id": str(world.term.id)}

    review = await client.get(
        f"{API}/classes/{world.class_5b.id}/review", headers=admin, params=params
    )
    queue = (await client.get(f"{API}/review/queue", headers=admin, params=params)).json()

    assert review.status_code == 200, review.text
    assert review.json()["decision_blocked"] is None
    assert {row["class_id"] for row in queue} == {
        str(world.class_4a.id),
        str(world.class_5b.id),
    }

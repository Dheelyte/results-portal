"""D132: phrases filled in for a pupil, and no submission while a pupil's sex
isn't recorded.

Primary 5 in the shared `world` holds one pupil, Chidi (sex M); Teacher B is
its class teacher. Ada (F) is in Primary 4, Teacher A's class.
"""

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import CommentBank

API = settings.api_v1_prefix


async def test_the_picker_gets_phrases_filled_in_for_the_pupil(
    client: AsyncClient, world, headers_for, session: AsyncSession
) -> None:
    session.add(
        CommentBank(
            school_id=world.school.id,
            scope=world.work_habits.code,
            text="{name} keeps {his} desk tidy. {He} is ready for {topic}.",
        )
    )
    await session.commit()
    headers = await headers_for(world.teacher_b)

    filled = await client.get(
        f"{API}/phrases",
        params={"scope": world.work_habits.code, "pupil_id": str(world.pupils["chidi"].id)},
        headers=headers,
    )
    assert filled.status_code == 200, filled.text
    assert [row["text"] for row in filled.json()] == [
        "Chidi keeps his desk tidy. He is ready for {topic}."
    ]

    plain = await client.get(
        f"{API}/phrases", params={"scope": world.work_habits.code}, headers=headers
    )
    assert plain.json()[0]["text"].startswith("{name} keeps {his}")


async def test_a_pupil_outside_the_teachers_classes_is_a_404(
    client: AsyncClient, world, headers_for
) -> None:
    response = await client.get(
        f"{API}/phrases",
        params={"pupil_id": str(world.pupils["ada"].id)},
        headers=await headers_for(world.teacher_b),
    )
    assert response.status_code == 404, response.text


async def test_a_pupil_with_no_sex_recorded_holds_the_class_back(
    client: AsyncClient, world, headers_for, session: AsyncSession
) -> None:
    chidi = world.pupils["chidi"]
    chidi.sex = None
    await session.commit()

    progress = await client.get(
        f"{API}/classes/{world.class_5b.id}/progress",
        params={"term_id": str(world.term.id)},
        headers=await headers_for(world.teacher_b),
    )
    assert progress.status_code == 200, progress.text
    body = progress.json()
    row = next(pupil for pupil in body["pupils"] if pupil["pupil_id"] == str(chidi.id))
    assert row["has_sex"] is False
    assert row["is_complete"] is False
    assert any(
        "sex not recorded" in item["what"] and item["pupil_id"] == str(chidi.id)
        for item in body["outstanding"]
    )

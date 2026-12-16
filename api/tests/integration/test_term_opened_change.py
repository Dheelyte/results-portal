"""Changing a term's `times_school_opened` once attendance is in (D133).

The figure may change: attendance that no longer adds up is flagged on the
class's progress page and blocks submission until the class teacher
corrects it. A class already submitted or approved can't be corrected, so
there the change is refused with a 409 the admin can read.
"""

from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import ClassTermState, ClassTermStatus

API = settings.api_v1_prefix


def term(world) -> dict[str, str]:
    return {"term_id": str(world.term.id)}


async def _attendance(client: AsyncClient, world, headers_for, present: int, absent: int):
    return await client.put(
        f"{API}/classes/{world.class_5b.id}/attendance",
        params=term(world),
        json={
            "rows": [
                {
                    "pupil_id": str(world.pupils["chidi"].id),
                    "times_present": present,
                    "times_absent": absent,
                }
            ]
        },
        headers=await headers_for(world.teacher_b),
    )


async def _change_opened(client: AsyncClient, world, headers_for, opened: int):
    return await client.patch(
        f"{API}/terms/{world.term.id}",
        json={"times_school_opened": opened},
        headers=await headers_for(world.admin),
    )


def _chidi(world, progress: dict) -> dict:
    pupil_id = str(world.pupils["chidi"].id)
    return next(row for row in progress["pupils"] if row["pupil_id"] == pupil_id)


async def test_the_figure_changes_and_attendance_out_of_step_is_flagged(
    client: AsyncClient, world, headers_for
) -> None:
    opened = world.term.times_school_opened
    assert (await _attendance(client, world, headers_for, opened - 2, 2)).status_code == 200

    response = await _change_opened(client, world, headers_for, opened + 5)
    assert response.status_code == 200, response.text
    assert response.json()["times_school_opened"] == opened + 5

    progress = await client.get(
        f"{API}/classes/{world.class_5b.id}/progress",
        params=term(world),
        headers=await headers_for(world.teacher_b),
    )
    assert progress.status_code == 200, progress.text
    chidi = _chidi(world, progress.json())
    assert chidi["has_attendance"] is True
    assert chidi["attendance_adds_up"] is False
    assert chidi["is_complete"] is False
    assert any(
        "attendance no longer adds up" in item["what"] for item in progress.json()["outstanding"]
    )

    # The class teacher corrects it against the new figure, and the flag clears.
    assert (await _attendance(client, world, headers_for, opened + 3, 2)).status_code == 200
    progress = await client.get(
        f"{API}/classes/{world.class_5b.id}/progress",
        params=term(world),
        headers=await headers_for(world.teacher_b),
    )
    assert _chidi(world, progress.json())["attendance_adds_up"] is True


async def test_a_row_written_after_the_change_must_add_up_to_the_new_figure(
    client: AsyncClient, world, headers_for
) -> None:
    opened = world.term.times_school_opened
    await _attendance(client, world, headers_for, opened - 2, 2)
    await _change_opened(client, world, headers_for, opened + 5)

    stale = await _attendance(client, world, headers_for, opened - 2, 2)
    assert stale.status_code == 422, stale.text


async def test_a_submitted_class_out_of_step_refuses_the_change(
    client: AsyncClient, world, headers_for, session: AsyncSession
) -> None:
    opened = world.term.times_school_opened
    await _attendance(client, world, headers_for, opened - 2, 2)
    # Saving attendance started the class; mark it submitted.
    await session.execute(
        update(ClassTermStatus)
        .where(
            ClassTermStatus.class_id == world.class_5b.id,
            ClassTermStatus.term_id == world.term.id,
        )
        .values(state=ClassTermState.SUBMITTED)
    )
    await session.commit()

    response = await _change_opened(client, world, headers_for, opened + 5)
    assert response.status_code == 409, response.text
    assert "1 class(es) already submitted or approved" in response.json()["detail"]

    same = await _change_opened(client, world, headers_for, opened)
    assert same.status_code == 200, same.text

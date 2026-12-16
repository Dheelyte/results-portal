"""Changing a term's `times_school_opened` once attendance is in (R9).

Migration 0003's trigger refuses it; the service refuses it first, with a
409 the admin can read, rather than letting the trigger's error escape as a
500 the browser reports only as "Failed to fetch".
"""

from httpx import AsyncClient

from app.config import settings

API = settings.api_v1_prefix


async def _record_attendance(client: AsyncClient, world, headers_for) -> int:
    opened = world.term.times_school_opened
    response = await client.put(
        f"{API}/classes/{world.class_5b.id}/attendance",
        params={"term_id": str(world.term.id)},
        json={
            "rows": [
                {
                    "pupil_id": str(world.pupils["chidi"].id),
                    "times_present": opened - 2,
                    "times_absent": 2,
                }
            ]
        },
        headers=await headers_for(world.teacher_b),
    )
    assert response.status_code == 200, response.text
    return opened


async def test_a_change_attendance_no_longer_adds_up_to_is_refused_readably(
    client: AsyncClient, world, headers_for
) -> None:
    opened = await _record_attendance(client, world, headers_for)

    response = await client.patch(
        f"{API}/terms/{world.term.id}",
        json={"times_school_opened": opened + 5},
        headers=await headers_for(world.admin),
    )

    assert response.status_code == 409, response.text
    detail = response.json()["detail"]
    assert "1 pupil(s)" in detail and str(opened + 5) in detail
    assert "Chidi" not in detail


async def test_saving_the_same_figure_again_is_fine(
    client: AsyncClient, world, headers_for
) -> None:
    opened = await _record_attendance(client, world, headers_for)

    response = await client.patch(
        f"{API}/terms/{world.term.id}",
        json={"times_school_opened": opened},
        headers=await headers_for(world.admin),
    )

    assert response.status_code == 200, response.text
    assert response.json()["times_school_opened"] == opened


async def test_before_any_attendance_the_figure_changes_freely(
    client: AsyncClient, world, headers_for
) -> None:
    response = await client.patch(
        f"{API}/terms/{world.term.id}",
        json={"times_school_opened": 61},
        headers=await headers_for(world.admin),
    )

    assert response.status_code == 200, response.text
    assert response.json()["times_school_opened"] == 61

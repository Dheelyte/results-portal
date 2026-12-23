"""Staff signatures on the report card (docs/DECISIONS.md D143).

An admin uploads them; approval freezes the lead class teacher's and the
head teacher's onto the class's term, so a later upload or removal never
changes a card already approved.
"""

import base64
import io

import pytest
from httpx import AsyncClient
from PIL import Image, ImageDraw
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog, ClassTermStatus, TermHalf, UserRole
from app.pdf import render
from app.services import reportcard, signatures
from app.services.errors import Invalid
from tests.integration import test_review as review

# The review suite's submitted class, reused rather than rebuilt. Assigned
# rather than imported, as test_prepublish_backup.py explains.
submitted_class = review.submitted_class
head = review.head
approve = review.approve
API = review.API


def photo(*, ink: bool = True, pen: int = 14) -> bytes:
    """A phone photo of a signature: off-white paper, a dark scrawl."""
    picture = Image.new("RGB", (1200, 600), (236, 232, 225))
    if ink:
        draw = ImageDraw.Draw(picture)
        draw.line([(200, 400), (420, 180), (600, 380), (900, 200)], fill=(30, 30, 40), width=pen)
    out = io.BytesIO()
    picture.save(out, format="JPEG")
    return out.getvalue()


def upload(raw: bytes) -> dict:
    return {"image": "data:image/jpeg;base64," + base64.b64encode(raw).decode()}


# --- Cleaning ----------------------------------------------------------------


def test_a_photo_becomes_a_cropped_transparent_png() -> None:
    cleaned = Image.open(io.BytesIO(signatures.clean(photo())))

    assert cleaned.format == "PNG" and cleaned.mode == "RGBA"
    assert cleaned.height == signatures.STORED_HEIGHT_PX
    # Cropped to the ink: the scrawl is ~2.6 times as wide as tall, so the
    # paper around it has gone.
    assert 2.0 < cleaned.width / cleaned.height < 3.2
    # The paper is transparent; the ink is not.
    alphas = cleaned.getchannel("A").getextrema()
    assert alphas[0] == 0 and alphas[1] > 200


def test_blank_paper_is_refused() -> None:
    with pytest.raises(Invalid, match="No signature could be found"):
        signatures.clean(photo(ink=False))


def test_a_file_that_is_not_a_picture_is_refused() -> None:
    with pytest.raises(Invalid, match="not a picture"):
        signatures.clean(b"%PDF-1.7 not an image")


# --- Uploading ---------------------------------------------------------------


@pytest.fixture
async def admin(make_user, headers_for) -> dict[str, str]:
    return await headers_for(await make_user(UserRole.ADMIN, email="admin@sshms.test"))


async def test_an_admin_uploads_and_reads_back_a_signature(
    client: AsyncClient, admin, submitted_class, session: AsyncSession
) -> None:
    url = f"{API}/users/{submitted_class.class_teacher.id}/signature"

    assert (await client.get(url, headers=admin)).json() is None
    saved = await client.put(url, json=upload(photo()), headers=admin)
    read = await client.get(url, headers=admin)

    assert saved.status_code == 200, saved.text
    assert read.json()["image"].startswith("data:image/png;base64,")
    audited = await session.scalar(select(AuditLog).where(AuditLog.action == "signature.set"))
    assert audited is not None and audited.entity_id == submitted_class.class_teacher.id


async def test_a_parent_has_no_signature(client: AsyncClient, admin, make_user) -> None:
    parent = await make_user(UserRole.PARENT, email="parent@sshms.test")

    response = await client.put(
        f"{API}/users/{parent.id}/signature", json=upload(photo()), headers=admin
    )

    assert response.status_code == 422
    assert "member of staff" in response.json()["detail"]


async def test_a_bad_upload_says_why(client: AsyncClient, admin, submitted_class) -> None:
    url = f"{API}/users/{submitted_class.class_teacher.id}/signature"

    garbled = await client.put(url, json={"image": "not base64!"}, headers=admin)
    blank = await client.put(url, json=upload(photo(ink=False)), headers=admin)

    assert garbled.status_code == 422 and "intact" in garbled.json()["detail"]
    assert blank.status_code == 422 and "No signature" in blank.json()["detail"]


# --- On the card -------------------------------------------------------------


async def card_signatures(session: AsyncSession, submitted_class) -> tuple:
    return await signatures.for_card(
        session,
        submitted_class.klass.school_id,
        class_id=submitted_class.klass.id,
        term=submitted_class.term,
    )


async def test_before_approval_the_card_prints_the_current_signatures(
    client: AsyncClient, admin, submitted_class, session: AsyncSession
) -> None:
    for person in (submitted_class.class_teacher, submitted_class.head):
        await client.put(f"{API}/users/{person.id}/signature", json=upload(photo()), headers=admin)

    teacher, head_teacher = await card_signatures(session, submitted_class)

    assert teacher and teacher.startswith("data:image/png;base64,")
    assert head_teacher and head_teacher.startswith("data:image/png;base64,")


async def test_approval_freezes_the_signatures(
    client: AsyncClient,
    admin,
    head,
    submitted_class,
    session: AsyncSession,
) -> None:
    teacher_url = f"{API}/users/{submitted_class.class_teacher.id}/signature"
    await client.put(teacher_url, json=upload(photo()), headers=admin)
    await client.put(
        f"{API}/users/{submitted_class.head.id}/signature", json=upload(photo()), headers=admin
    )
    response = await approve(client, head, submitted_class)
    assert response.status_code == 200, response.text
    before = await card_signatures(session, submitted_class)

    # A new signature for the class teacher, and the head teacher's removed.
    await client.put(teacher_url, json=upload(photo(pen=28)), headers=admin)
    await client.delete(f"{API}/users/{submitted_class.head.id}/signature", headers=admin)
    status = await session.scalar(
        select(ClassTermStatus)
        .where(ClassTermStatus.class_id == submitted_class.klass.id)
        .execution_options(populate_existing=True)
    )
    assert status.class_teacher_signature_id and status.head_teacher_signature_id
    assert await card_signatures(session, submitted_class) == before
    assert (await client.get(teacher_url, headers=admin)).json()["image"] != before[0]


async def test_a_class_approved_without_signatures_keeps_its_blank_lines(
    client: AsyncClient,
    admin,
    head,
    submitted_class,
    session: AsyncSession,
) -> None:
    await approve(client, head, submitted_class)
    await client.put(
        f"{API}/users/{submitted_class.class_teacher.id}/signature",
        json=upload(photo()),
        headers=admin,
    )

    assert await card_signatures(session, submitted_class) == (None, None)


async def test_the_pdf_carries_the_signature(
    client: AsyncClient, admin, submitted_class, session: AsyncSession
) -> None:
    await client.put(
        f"{API}/users/{submitted_class.class_teacher.id}/signature",
        json=upload(photo()),
        headers=admin,
    )
    pupil = next(iter(submitted_class.pupils.values()))
    card = await reportcard.build(
        session,
        submitted_class.head,
        pupil_id=pupil.id,
        term_id=submitted_class.term.id,
        half=TermHalf.SECOND_HALF,
    )

    html = render.render_html(card)

    assert card.class_teacher_signature in html
    assert card.head_teacher_signature is None
    assert html.count('<span class="slot">') == 2  # both lines print either way


# --- Classes approved before signatures existed ------------------------------


async def test_sign_approved_fills_in_a_class_approved_without_signatures(
    client: AsyncClient, admin, head, submitted_class, session: AsyncSession
) -> None:
    from app import sign_approved

    await approve(client, head, submitted_class)
    await client.put(
        f"{API}/users/{submitted_class.class_teacher.id}/signature",
        json=upload(photo()),
        headers=admin,
    )

    assert await sign_approved.sign(session, term_id=None, dry_run=True) == (1, 1)
    # A dry run rolls back, which expires what the test had loaded.
    for record in (submitted_class.term, submitted_class.klass):
        await session.refresh(record)
    assert await card_signatures(session, submitted_class) == (None, None)
    assert await sign_approved.sign(session, term_id=None, dry_run=False) == (1, 1)
    teacher, head_teacher = await card_signatures(session, submitted_class)
    assert teacher is not None and head_teacher is None
    # Signed once; a second run leaves it alone.
    assert await sign_approved.sign(session, term_id=None, dry_run=False) == (0, 1)

"""Staff signatures on the report card (docs/DECISIONS.md D143).

An admin uploads a photo or scan of a member of staff's signature. It is
cleaned here — paper made transparent, the ink cropped and scaled — so the
card prints the same neat mark whatever the camera did.

**Frozen at approval.** `freeze_for_class` records, on the class's term
status, the lead class teacher's and the head teacher's signatures in use at
that moment; a card for an approved class prints exactly those, so a later
upload never changes a card already published. Before approval the card
(only staff see it then) prints the current ones. A class approved before
signatures existed prints the blank lines it always had.

A new upload never deletes the old one, and removing a signature only marks
it superseded: an approved class may still point at it.
"""

import asyncio
import base64
import binascii
import datetime as dt
import io
import uuid

from PIL import Image, ImageChops, ImageFilter, ImageOps, UnidentifiedImageError
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.authz import scope
from app.models import (
    AuditAction,
    ClassTeacher,
    ClassTermState,
    ClassTermStatus,
    Signature,
    Term,
    User,
    UserRole,
)
from app.services import audit
from app.services.errors import Invalid
from app.services.support import one_or_404

# A phone photo is a few megabytes; a scan rarely more. Anything larger is
# almost certainly not a signature.
MAX_UPLOAD_BYTES = 8 * 1024 * 1024
# The longest side the photo is worked on at: plenty of detail for a
# signature, and fast.
WORKING_SIDE_PX = 1200
# Stored this tall, which prints sharp at the card's ~17mm line.
STORED_HEIGHT_PX = 240
# How much darker than the paper around it a pixel must be to count as ink
# (0–255). Only thin marks are measured at all (`_thin_dark_lines`), so a
# shadow or uneven light never counts, however dark.
INK_CONTRAST = 28
# Wider than any pen stroke at WORKING_SIDE_PX, narrower than a shadow (odd).
STROKE_PX = 17
# A photo's outer edge is often the table or the paper's own edge, not the
# signature; that fraction of each side is ignored when finding the ink.
EDGE_MARGIN = 0.03
# Ink further than this (a fraction of the width or height) from the rest is
# a stray mark, not part of the signature.
GAP = 0.12
# Ink spanning less than this fraction of the photo is a dot or a speck,
# not a signature.
SMALLEST = 0.04
# Around the cropped ink, as a fraction of its height.
PADDING = 0.06
# The ink is reprinted in one dark blue-black, so a grey pencil photo and a
# black scan look alike on the card.
INK = (24, 32, 64)

STAFF_ROLES = {UserRole.ADMIN, UserRole.HEAD_TEACHER, UserRole.TEACHER}


def clean(raw: bytes) -> bytes:
    """A transparent PNG of the signature in `raw`, tightly cropped.

    Raises `Invalid` for anything that is not a picture, is too large, or has
    no ink on it.
    """
    if len(raw) > MAX_UPLOAD_BYTES:
        raise Invalid("That picture is too large. Use one under 8 MB.")
    try:
        with Image.open(io.BytesIO(raw)) as opened:
            opened.load()
            picture = ImageOps.exif_transpose(opened)
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise Invalid("That file is not a picture. Upload a PNG or JPEG photo or scan.") from exc

    # A transparent pixel in a PNG counts as paper.
    rgba = picture.convert("RGBA")
    flat = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
    flat.alpha_composite(rgba)
    # Each pixel's brightest channel, not its luminance: blue or black ink is
    # dark in every channel, while a ruled line in light blue or a red margin
    # is bright in at least one, so lined paper reads as paper.
    red, green, blue, _ = flat.split()
    grey = ImageChops.lighter(red, ImageChops.lighter(green, blue))
    grey.thumbnail((WORKING_SIDE_PX, WORKING_SIDE_PX), Image.Resampling.LANCZOS)

    darkness = _thin_dark_lines(grey)
    mask = darkness.point(lambda v: 255 if v >= INK_CONTRAST else 0).filter(
        ImageFilter.MedianFilter(3)  # specks of grain and JPEG noise
    )
    box = _signature_box(mask)
    smallest = max(grey.width, grey.height) * SMALLEST
    if box is None or max(box[2] - box[0], box[3] - box[1]) < smallest:
        raise Invalid(
            "No signature could be found in that picture. Sign in dark ink on "
            "plain white paper and photograph it in good light."
        )

    left, top, right, bottom = box
    pad = max(2, round((bottom - top) * PADDING))
    box = (
        max(0, left - pad),
        max(0, top - pad),
        min(grey.width, right + pad),
        min(grey.height, bottom + pad),
    )
    # Soft edges: full ink well above the threshold, fading out at it, and
    # nothing outside the cleaned mask (so grain never comes back).
    alpha = darkness.crop(box).point(
        lambda v: 0 if v < INK_CONTRAST * 0.6 else min(255, round((v - INK_CONTRAST * 0.6) * 4))
    )
    alpha = ImageChops.multiply(alpha, mask.crop(box).filter(ImageFilter.MaxFilter(3)))

    ink = Image.new("RGBA", alpha.size, (*INK, 0))
    ink.putalpha(alpha)
    if ink.height != STORED_HEIGHT_PX:
        width = max(1, round(ink.width * STORED_HEIGHT_PX / ink.height))
        ink = ink.resize((width, STORED_HEIGHT_PX), Image.Resampling.LANCZOS)

    out = io.BytesIO()
    ink.save(out, format="PNG", optimize=True)
    return out.getvalue()


def _thin_dark_lines(grey: Image.Image) -> Image.Image:
    """How much darker each pixel is than its surroundings, for thin marks only.

    A morphological closing (the brightest value nearby, then the darkest)
    paints over anything thinner than `STROKE_PX` — a pen stroke — but leaves
    a broad shadow, a gradient of light or the step to a table's edge where
    it was. Subtracting the photo leaves the pen strokes alone.
    """
    # A square filter of side 2n+1 is n passes of a 3x3 one, and much faster.
    passes = STROKE_PX // 2
    closed = grey
    for _ in range(passes):
        closed = closed.filter(ImageFilter.MaxFilter(3))
    for _ in range(passes):
        closed = closed.filter(ImageFilter.MinFilter(3))
    return ImageChops.subtract(closed, grey)


def _signature_box(mask: Image.Image) -> tuple[int, int, int, int] | None:
    """The box around the main body of ink in `mask`, or None if there is none.

    Ink near the photo's edge is ignored, and so is ink separated from the
    largest cluster by a wide gap: a stray mark or a smudge doesn't stretch
    the crop.
    """
    edge_x, edge_y = round(mask.width * EDGE_MARGIN), round(mask.height * EDGE_MARGIN)
    inner = Image.new("L", mask.size, 0)
    inner.paste(
        mask.crop((edge_x, edge_y, mask.width - edge_x, mask.height - edge_y)), (edge_x, edge_y)
    )
    columns = _profile(inner, horizontal=True)
    span_x = _main_run(columns, gap=round(mask.width * GAP))
    if span_x is None:
        return None
    # Rows counted only within the chosen columns, so a mark elsewhere on the
    # page doesn't add rows.
    band = inner.crop((span_x[0], 0, span_x[1], inner.height))
    span_y = _main_run(_profile(band, horizontal=False), gap=round(mask.height * GAP))
    if span_y is None:
        return None
    return span_x[0], span_y[0], span_x[1], span_y[1]


def _profile(mask: Image.Image, *, horizontal: bool) -> list[int]:
    """How much ink is in each column (horizontal) or row, 0–255 scaled."""
    size = (mask.width, 1) if horizontal else (1, mask.height)
    squashed = mask.resize(size, Image.Resampling.BOX)
    return list(squashed.tobytes())  # one byte per pixel in mode "L"


def _main_run(profile: list[int], *, gap: int) -> tuple[int, int] | None:
    """[start, end) of the cluster of inked positions holding the most ink.

    Positions with ink closer than `gap` apart belong to one cluster.
    """
    runs: list[list[int]] = []  # [start, end, ink]
    for index, value in enumerate(profile):
        if value == 0:
            continue
        if runs and index - runs[-1][1] <= gap:
            runs[-1][1] = index + 1
            runs[-1][2] += value
        else:
            runs.append([index, index + 1, value])
    if not runs:
        return None
    start, end, _ = max(runs, key=lambda run: run[2])
    return start, end


def decode_upload(data: str) -> bytes:
    """The bytes of a base64 upload, with or without a `data:` prefix."""
    if data.startswith("data:"):
        data = data.partition(",")[2]
    try:
        return base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise Invalid("The picture did not arrive intact. Try uploading it again.") from exc


def data_uri(image: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(image).decode("ascii")


async def _staff_member(db: AsyncSession, actor: User, user_id: uuid.UUID) -> User:
    user = await one_or_404(db, scope.scoped_users(actor).where(User.id == user_id), "user")
    if user.role not in STAFF_ROLES:
        raise Invalid("Only a member of staff has a signature on the report card.")
    return user


async def current(db: AsyncSession, actor: User, user_id: uuid.UUID) -> Signature | None:
    await _staff_member(db, actor, user_id)
    return await db.scalar(
        select(Signature).where(
            Signature.school_id == actor.school_id,
            Signature.user_id == user_id,
            Signature.superseded_at.is_(None),
        )
    )


async def _supersede(db: AsyncSession, school_id: uuid.UUID, user_id: uuid.UUID) -> bool:
    result = await db.execute(
        update(Signature)
        .where(
            Signature.school_id == school_id,
            Signature.user_id == user_id,
            Signature.superseded_at.is_(None),
        )
        .values(superseded_at=_now())
    )
    return bool(result.rowcount)


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


async def set_signature(
    db: AsyncSession,
    actor: User,
    user_id: uuid.UUID,
    *,
    raw: bytes,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> Signature:
    """Replace this person's signature with a cleaned copy of `raw`."""
    user = await _staff_member(db, actor, user_id)
    # A second or so of image work: off the event loop, so other requests
    # aren't held up behind it.
    image = await asyncio.to_thread(clean, raw)
    replaced = await _supersede(db, actor.school_id, user.id)
    signature = Signature(
        school_id=actor.school_id, user_id=user.id, image=image, created_by=actor.id
    )
    db.add(signature)
    await db.flush()
    await audit.record(
        db,
        school_id=actor.school_id,
        action=AuditAction.SIGNATURE_SET,
        entity_type="user",
        entity_id=user.id,
        actor_id=actor.id,
        after={"signature_id": str(signature.id), "replaced": replaced},
        ip_address=ip_address,
        user_agent=user_agent,
    )
    await db.commit()
    await db.refresh(signature)
    return signature


async def remove_signature(
    db: AsyncSession,
    actor: User,
    user_id: uuid.UUID,
    *,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> None:
    """Stop printing this person's signature on cards approved from now on.

    Cards already approved keep it: the row is superseded, not deleted.
    """
    user = await _staff_member(db, actor, user_id)
    if await _supersede(db, actor.school_id, user.id):
        await audit.record(
            db,
            school_id=actor.school_id,
            action=AuditAction.SIGNATURE_REMOVED,
            entity_type="user",
            entity_id=user.id,
            actor_id=actor.id,
            ip_address=ip_address,
            user_agent=user_agent,
        )
    await db.commit()


async def _current_ids(
    db: AsyncSession, school_id: uuid.UUID, *, class_id: uuid.UUID, academic_session_id: uuid.UUID
) -> tuple[uuid.UUID | None, uuid.UUID | None]:
    """(lead class teacher's, head teacher's) current signature ids.

    The head teacher is the school's active head teacher account; with more
    than one, the longest-standing (D143).
    """
    live = Signature.superseded_at.is_(None)
    lead = (
        select(Signature.id)
        .join(ClassTeacher, ClassTeacher.teacher_user_id == Signature.user_id)
        .where(
            Signature.school_id == school_id,
            live,
            ClassTeacher.school_id == school_id,
            ClassTeacher.class_id == class_id,
            ClassTeacher.academic_session_id == academic_session_id,
            ClassTeacher.is_lead.is_(True),
        )
        .limit(1)
    )
    head_user = (
        select(User.id)
        .where(
            User.school_id == school_id,
            User.role == UserRole.HEAD_TEACHER,
            User.is_active.is_(True),
        )
        .order_by(User.created_at, User.id)
        .limit(1)
        .scalar_subquery()
    )
    head = select(Signature.id).where(
        Signature.school_id == school_id, live, Signature.user_id == head_user
    )
    return await db.scalar(lead), await db.scalar(head)


async def freeze_for_class(
    db: AsyncSession, status: ClassTermStatus, *, academic_session_id: uuid.UUID
) -> None:
    """Record on `status` the signatures this class's cards will print.

    Called as the class is approved, in the same transaction.
    """
    status.class_teacher_signature_id, status.head_teacher_signature_id = await _current_ids(
        db, status.school_id, class_id=status.class_id, academic_session_id=academic_session_id
    )


async def for_card(
    db: AsyncSession, school_id: uuid.UUID, *, class_id: uuid.UUID, term: Term
) -> tuple[str | None, str | None]:
    """(class teacher's, head teacher's) signature as data URIs, or None.

    Read by school rather than through the caller's scope: reaching here
    means the card may be read, and its signatures are part of it (the same
    gate as D88).
    """
    status = await db.scalar(
        select(ClassTermStatus).where(
            ClassTermStatus.school_id == school_id,
            ClassTermStatus.class_id == class_id,
            ClassTermStatus.term_id == term.id,
        )
    )
    if status is not None and status.state is ClassTermState.APPROVED:
        ids = (status.class_teacher_signature_id, status.head_teacher_signature_id)
    else:
        ids = await _current_ids(
            db, school_id, class_id=class_id, academic_session_id=term.academic_session_id
        )
    wanted = [id_ for id_ in ids if id_ is not None]
    images = (
        dict(
            (
                await db.execute(
                    select(Signature.id, Signature.image).where(
                        Signature.school_id == school_id, Signature.id.in_(wanted)
                    )
                )
            ).all()
        )
        if wanted
        else {}
    )
    first, second = (data_uri(images[id_]) if id_ in images else None for id_ in ids)
    return first, second

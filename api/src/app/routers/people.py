"""Admin setup: pupils, accounts and the guardian link (§7).

N8, answered: everything here is typed in by hand. There is no import
endpoint, and §7 marks the CSV route descoped rather than impossible.
"""

import uuid

from fastapi import APIRouter, Query, status

from app.auth.dependencies import Context, DbSession
from app.authz.dependencies import AcademicStructureAdmin, PupilProposer, UserAdmin
from app.models import UserRole
from app.schemas.auth import MessageResponse
from app.schemas.people import (
    AccountRead,
    CreatedAccountRead,
    EnrollmentRead,
    EnrollmentSave,
    GuardianChildrenSave,
    PupilCreate,
    PupilPageRead,
    PupilProposal,
    PupilRead,
    PupilUpdate,
    SignatureRead,
    SignatureUpload,
    UserCreate,
    UserUpdate,
)
from app.services import accounts as accounts_service
from app.services import pupils as pupils_service
from app.services import signatures as signatures_service

router = APIRouter(tags=["admin: people"])


# ---------------------------------------------------------------------------
# Pupils
# ---------------------------------------------------------------------------


@router.get("/pupils", response_model=PupilPageRead, summary="List pupils")
async def list_pupils(
    db: DbSession,
    admin: AcademicStructureAdmin,
    class_id: uuid.UUID | None = None,
    academic_session_id: uuid.UUID | None = None,
    search: str | None = Query(default=None, max_length=100),
    include_inactive: bool = False,
    pending: bool = Query(
        default=False, description="Only pupils a class teacher added, awaiting approval."
    ),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> PupilPageRead:
    """A page of the roll, filterable by class and searchable by name or number."""
    page = await pupils_service.list_pupils(
        db,
        admin,
        class_id=class_id,
        academic_session_id=academic_session_id,
        search=search,
        include_inactive=include_inactive,
        pending=pending,
        limit=limit,
        offset=offset,
    )
    return PupilPageRead(
        items=[PupilRead.model_validate(pupil) for pupil in page.items],
        total=page.total,
        limit=page.limit,
        offset=page.offset,
    )


@router.post(
    "/pupils",
    response_model=PupilRead,
    status_code=status.HTTP_201_CREATED,
    summary="Add a pupil",
)
async def create_pupil(
    payload: PupilCreate,
    db: DbSession,
    admin: AcademicStructureAdmin,
    context: Context,
) -> PupilRead:
    record = await pupils_service.create_pupil(
        db,
        admin,
        admission_number=payload.admission_number,
        first_name=payload.first_name,
        last_name=payload.last_name,
        middle_name=payload.middle_name,
        sex=payload.sex,
        date_of_birth=payload.date_of_birth,
        house_id=payload.house_id,
        class_id=payload.class_id,
        joined_on=payload.joined_on,
        academic_session_id=payload.academic_session_id,
        ip_address=context.ip_address,
        user_agent=context.user_agent,
    )
    return PupilRead.model_validate(record)


@router.put(
    "/pupils/{pupil_id}/enrollment",
    response_model=EnrollmentRead,
    summary="Place a pupil in a class",
)
async def set_enrollment(
    pupil_id: uuid.UUID,
    payload: EnrollmentSave,
    db: DbSession,
    admin: AcademicStructureAdmin,
    context: Context,
) -> EnrollmentRead:
    """Enrol a pupil, or move them to another class this session.

    Not in §7's list, which assumed enrolment always happened alongside pupil
    creation. A roll typed in before the classes were settled needs placing,
    and pupils do change class mid-year (docs/DECISIONS.md D37).
    """
    record = await pupils_service.set_enrollment(
        db,
        admin,
        pupil_id,
        class_id=payload.class_id,
        joined_on=payload.joined_on,
        academic_session_id=payload.academic_session_id,
        ip_address=context.ip_address,
        user_agent=context.user_agent,
    )
    return EnrollmentRead.model_validate(record)


# ---------------------------------------------------------------------------
# Accounts
# ---------------------------------------------------------------------------


@router.get("/users", response_model=list[AccountRead], summary="List accounts")
async def list_users(
    db: DbSession,
    admin: UserAdmin,
    role: UserRole | None = None,
    include_inactive: bool = True,
    pending: bool = Query(default=False, description="Only parents waiting for approval."),
) -> list[AccountRead]:
    records = await accounts_service.list_users(
        db, admin, role=role, include_inactive=include_inactive, pending=pending
    )
    return [AccountRead.model_validate(record) for record in records]


@router.post(
    "/users",
    response_model=CreatedAccountRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create an account",
)
async def create_user(
    payload: UserCreate,
    db: DbSession,
    admin: UserAdmin,
    context: Context,
) -> CreatedAccountRead:
    """Create an account and return its temporary password **once**.

    §5.1: accounts are admin-created and never self-registered. The temporary
    password is shown here and nowhere else — it is not stored readably, not
    logged and not audited. The holder must change it before the portal will
    let them do anything else.
    """
    created = await accounts_service.create_user(
        db,
        admin,
        role=payload.role,
        full_name=payload.full_name,
        email=payload.email,
        phone=payload.phone,
        ip_address=context.ip_address,
        user_agent=context.user_agent,
    )
    return CreatedAccountRead(
        user=AccountRead.model_validate(created.user),
        temporary_password=created.temporary_password,
    )


@router.post(
    "/users/{user_id}/reset-password",
    response_model=CreatedAccountRead,
    summary="Reset someone's password",
)
async def reset_password(
    user_id: uuid.UUID,
    db: DbSession,
    admin: UserAdmin,
    context: Context,
) -> CreatedAccountRead:
    """Issue a fresh temporary password and revoke every live session.

    What an admin does when a parent's phone is lost or a password has been
    passed around. Audited, as §4.9 requires of every reset.
    """
    created = await accounts_service.reset_password(
        db,
        admin,
        user_id,
        ip_address=context.ip_address,
        user_agent=context.user_agent,
    )
    return CreatedAccountRead(
        user=AccountRead.model_validate(created.user),
        temporary_password=created.temporary_password,
    )


@router.get(
    "/guardians/{guardian_user_id}/children",
    response_model=list[PupilRead],
    summary="A parent's children",
)
async def list_children(
    guardian_user_id: uuid.UUID, db: DbSession, admin: UserAdmin
) -> list[PupilRead]:
    records = await accounts_service.list_children(db, admin, guardian_user_id)
    return [PupilRead.model_validate(record) for record in records]


@router.post(
    "/guardians/{guardian_user_id}/children",
    response_model=list[PupilRead],
    summary="Attach children to a parent account",
)
async def link_children(
    guardian_user_id: uuid.UUID,
    payload: GuardianChildrenSave,
    db: DbSession,
    admin: UserAdmin,
    context: Context,
) -> list[PupilRead]:
    """Attach pupils to a parent account.

    This is the link §5.2's most important filter rests on: a parent sees
    exactly the pupils named here. Additive, so adding a second child later
    does not detach the first.
    """
    records = await accounts_service.link_children(
        db,
        admin,
        guardian_user_id,
        children=[
            (child.pupil_id, child.relationship, child.is_primary) for child in payload.children
        ],
        ip_address=context.ip_address,
        user_agent=context.user_agent,
    )
    return [PupilRead.model_validate(record) for record in records]


# ---------------------------------------------------------------------------
# Editing and deleting (docs/DECISIONS.md D121)
# ---------------------------------------------------------------------------


@router.patch("/pupils/{pupil_id}", response_model=PupilRead, summary="Update a pupil")
async def update_pupil(
    pupil_id: uuid.UUID,
    payload: PupilUpdate,
    db: DbSession,
    admin: AcademicStructureAdmin,
    context: Context,
) -> PupilRead:
    """Correct a pupil's details, or deactivate a pupil who has left."""
    record = await pupils_service.update_pupil(
        db,
        admin,
        pupil_id,
        changes=payload.model_dump(exclude_unset=True),
        ip_address=context.ip_address,
        user_agent=context.user_agent,
    )
    return PupilRead.model_validate(record)


@router.delete(
    "/pupils/{pupil_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a pupil with no records",
)
async def delete_pupil(
    pupil_id: uuid.UUID,
    db: DbSession,
    admin: AcademicStructureAdmin,
    context: Context,
) -> None:
    """Delete a pupil nothing was recorded for, such as a duplicate. Refused with 409, naming what
    is in the way, once anything depends on it (D121).
    """
    await pupils_service.delete_pupil(
        db,
        admin,
        pupil_id,
        ip_address=context.ip_address,
        user_agent=context.user_agent,
    )


@router.patch("/users/{user_id}", response_model=AccountRead, summary="Update an account")
async def update_user(
    user_id: uuid.UUID,
    payload: UserUpdate,
    db: DbSession,
    admin: UserAdmin,
    context: Context,
) -> AccountRead:
    """Correct a name or sign-in details, or deactivate the account."""
    record = await accounts_service.update_user(
        db,
        admin,
        user_id,
        changes=payload.model_dump(exclude_unset=True),
        ip_address=context.ip_address,
        user_agent=context.user_agent,
    )
    return AccountRead.model_validate(record)


@router.delete(
    "/users/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete an unused account",
)
async def delete_user(
    user_id: uuid.UUID,
    db: DbSession,
    admin: UserAdmin,
    context: Context,
) -> None:
    """Delete an account that was never used. Refused with 409, naming what is in the way, once
    anything depends on it (D121).
    """
    await accounts_service.delete_user(
        db,
        admin,
        user_id,
        ip_address=context.ip_address,
        user_agent=context.user_agent,
    )


# ---------------------------------------------------------------------------
# Pupils added by a class teacher (D125)
# ---------------------------------------------------------------------------


@router.post(
    "/classes/{class_id}/pupils",
    response_model=PupilRead,
    status_code=status.HTTP_201_CREATED,
    summary="Add a pupil to my class, for an admin to approve",
)
async def propose_pupil(
    class_id: uuid.UUID,
    payload: PupilProposal,
    db: DbSession,
    teacher: PupilProposer,
    context: Context,
) -> PupilRead:
    """The class teacher of this class only. The pupil stays off every list,
    sheet and card until an admin approves them."""
    record = await pupils_service.propose_pupil(
        db,
        teacher,
        class_id,
        first_name=payload.first_name,
        last_name=payload.last_name,
        middle_name=payload.middle_name,
        sex=payload.sex,
        date_of_birth=payload.date_of_birth,
        admission_number=payload.admission_number,
        ip_address=context.ip_address,
        user_agent=context.user_agent,
    )
    return PupilRead.model_validate(record)


@router.get(
    "/classes/{class_id}/pupils/proposed",
    response_model=list[PupilRead],
    summary="Pupils I added that are still waiting",
)
async def proposed_pupils(
    class_id: uuid.UUID, db: DbSession, teacher: PupilProposer
) -> list[PupilRead]:
    records = await pupils_service.proposed_for_class(db, teacher, class_id)
    return [PupilRead.model_validate(record) for record in records]


@router.post(
    "/pupils/{pupil_id}/approve", response_model=PupilRead, summary="Approve an added pupil"
)
async def approve_pupil(
    pupil_id: uuid.UUID,
    db: DbSession,
    admin: AcademicStructureAdmin,
    context: Context,
) -> PupilRead:
    """Rejecting is `DELETE /pupils/{id}`: nothing is ever recorded for a
    pupil who was never approved, so the delete always goes through."""
    record = await pupils_service.approve_pupil(
        db, admin, pupil_id, ip_address=context.ip_address, user_agent=context.user_agent
    )
    return PupilRead.model_validate(record)


# ---------------------------------------------------------------------------
# Parents who signed themselves up (D126)
# ---------------------------------------------------------------------------


@router.post("/users/{user_id}/approve", response_model=AccountRead, summary="Approve a sign-up")
async def approve_user(
    user_id: uuid.UUID, db: DbSession, admin: UserAdmin, context: Context
) -> AccountRead:
    record = await accounts_service.approve_user(
        db, admin, user_id, ip_address=context.ip_address, user_agent=context.user_agent
    )
    return AccountRead.model_validate(record)


@router.post(
    "/users/{user_id}/reject",
    response_model=MessageResponse,
    summary="Turn a sign-up away",
)
async def reject_user(
    user_id: uuid.UUID, db: DbSession, admin: UserAdmin, context: Context
) -> MessageResponse:
    """Deleted where possible, so they can sign up again; otherwise kept
    deactivated (D121 keeps an account with sign-in attempts on record)."""
    deleted = await accounts_service.reject_user(
        db, admin, user_id, ip_address=context.ip_address, user_agent=context.user_agent
    )
    return MessageResponse(
        detail="Sign-up turned away and removed."
        if deleted
        else "Sign-up turned away. The account is kept, deactivated, because it has sign-in "
        "attempts on record."
    )


# --- Card signatures (D143) --------------------------------------------------


@router.get(
    "/users/{user_id}/signature",
    response_model=SignatureRead | None,
    summary="A member of staff's card signature",
)
async def get_signature(
    user_id: uuid.UUID, db: DbSession, admin: UserAdmin
) -> SignatureRead | None:
    """The signature printed on cards, or null if none has been uploaded."""
    signature = await signatures_service.current(db, admin, user_id)
    if signature is None:
        return None
    return SignatureRead(
        image=signatures_service.data_uri(signature.image), uploaded_at=signature.created_at
    )


@router.put(
    "/users/{user_id}/signature",
    response_model=SignatureRead,
    summary="Upload a member of staff's card signature",
)
async def set_signature(
    user_id: uuid.UUID,
    payload: SignatureUpload,
    db: DbSession,
    admin: UserAdmin,
    context: Context,
) -> SignatureRead:
    """Replace the signature with a cleaned copy of the uploaded photo or scan.

    Cards of classes already approved keep the signature they were approved
    with; this one prints from the next approval (D143).
    """
    signature = await signatures_service.set_signature(
        db,
        admin,
        user_id,
        raw=signatures_service.decode_upload(payload.image),
        ip_address=context.ip_address,
        user_agent=context.user_agent,
    )
    return SignatureRead(
        image=signatures_service.data_uri(signature.image), uploaded_at=signature.created_at
    )


@router.delete(
    "/users/{user_id}/signature",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove a member of staff's card signature",
)
async def remove_signature(
    user_id: uuid.UUID, db: DbSession, admin: UserAdmin, context: Context
) -> None:
    """Cards approved from now on print a blank line; approved ones keep theirs."""
    await signatures_service.remove_signature(
        db, admin, user_id, ip_address=context.ip_address, user_agent=context.user_agent
    )

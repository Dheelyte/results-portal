"""Staff signatures for the report card (docs/DECISIONS.md D143).

An admin uploads a member of staff's signature; the card prints the lead
class teacher's and the head teacher's on its signature lines. A new upload
never overwrites the old one: the old row is marked superseded, and a class
approved earlier keeps pointing at the signature in use then
(`class_term_status.*_signature_id`), so a published card never changes.
"""

import datetime as dt
import uuid

from sqlalchemy import DateTime, ForeignKey, Index, LargeBinary, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, utc_now_column, uuid_pk


class Signature(Base):
    __tablename__ = "signatures"
    __table_args__ = (
        # One current signature per person; superseded ones are kept.
        Index(
            "uq_signatures_one_current",
            "user_id",
            unique=True,
            postgresql_where=text("superseded_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    school_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("schools.id"), nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    # A PNG with a transparent background, cropped and scaled by
    # services/signatures.py. Tens of kilobytes; read only to print.
    image: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    created_at: Mapped[dt.datetime] = utc_now_column(nullable=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    superseded_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))

    def __repr__(self) -> str:
        return f"<Signature user={self.user_id} current={self.superseded_at is None}>"

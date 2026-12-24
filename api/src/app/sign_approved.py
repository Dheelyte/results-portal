"""Give classes approved before signatures existed the current ones (D143).

A class's cards print the signatures frozen when it was approved. A class
approved before any signature was uploaded froze none, so its cards print
blank lines. Once the signatures are uploaded, this fills them in for the
current term's approved classes — the term being published as signatures
arrive — and nothing else:

    docker compose exec api python -m app.sign_approved --dry-run
    docker compose exec api python -m app.sign_approved

Only a class with **neither** signature frozen is touched, so a class
approved since D143 (with whatever was uploaded then) is never changed, and
running it twice changes nothing the second time. Pass --term to name a
different term by id.

**--replace** re-freezes every approved class in the term with the
signatures uploaded now, whatever it froze before. It is for a signature
that printed badly and has been uploaded again (D144); a signature that
has since been removed leaves its line blank.

Published cards change when they are next opened: a blank line gains a
signature. Nothing else on the card moves.
"""

import argparse
import asyncio
import uuid

from sqlalchemy import select

from app.db import SessionLocal
from app.models import ClassTermState, ClassTermStatus, Term
from app.services import signatures


async def sign(
    session, *, term_id: uuid.UUID | None, dry_run: bool, replace: bool = False
) -> tuple[int, int]:
    """(classes signed, classes approved in the term)."""
    term_filter = Term.id == term_id if term_id else Term.is_current.is_(True)
    rows = (
        await session.execute(
            select(ClassTermStatus, Term.academic_session_id)
            .join(Term, Term.id == ClassTermStatus.term_id)
            .where(term_filter, ClassTermStatus.state == ClassTermState.APPROVED)
        )
    ).all()
    signed = 0
    for status, academic_session_id in rows:
        before = (status.class_teacher_signature_id, status.head_teacher_signature_id)
        if any(before) and not replace:
            continue
        await signatures.freeze_for_class(session, status, academic_session_id=academic_session_id)
        if (status.class_teacher_signature_id, status.head_teacher_signature_id) != before:
            signed += 1
    if dry_run:
        await session.rollback()
    else:
        await session.commit()
    return signed, len(rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--term", help="A term by id, instead of the current term.")
    parser.add_argument(
        "--dry-run", action="store_true", help="Report what would change without writing."
    )
    parser.add_argument(
        "--replace",
        action="store_true",
        help="Re-freeze every approved class with today's signatures (D144).",
    )
    args = parser.parse_args(argv)
    term_id = uuid.UUID(args.term) if args.term else None

    async def run() -> tuple[int, int]:
        async with SessionLocal() as session:
            return await sign(session, term_id=term_id, dry_run=args.dry_run, replace=args.replace)

    signed, approved = asyncio.run(run())
    print(f"{'Would sign' if args.dry_run else 'Signed'}: {signed} of {approved} approved classes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

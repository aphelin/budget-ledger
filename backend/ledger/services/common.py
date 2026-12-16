"""Helpers the service workflows share: stored-original purges and review restarts."""

from __future__ import annotations

import logging
from uuid import UUID

from psycopg import Connection
from pydantic import ValidationError

from ledger import db
from ledger.approval import ApprovalFlow
from ledger.categorize import infer_category
from ledger.schemas import DraftValues
from ledger.storage import Originals

logger = logging.getLogger(__name__)


class OriginalsPurge:
    """Stored originals to delete once the transaction that freed their digests commits.

    Pass ``digests`` to the database writes that collect freed digests, then call ``seal``
    inside the transaction and ``run`` after it commits.
    """

    def __init__(self) -> None:
        self.digests: list[str] = []
        self._legacy: set[str] = set()

    def add(self, digest: str) -> None:
        self.digests.append(digest)

    def seal(self, connection: Connection) -> None:
        # Originals stored before keys carried the owner can be deleted only once no user's
        # document references the digest.
        self._legacy = {
            digest for digest in self.digests if not db.has_any_document_digest(connection, digest)
        }

    def run(self, originals: Originals, user_id: UUID) -> None:
        for digest in self.digests:
            originals.delete(digest, user_id=user_id, delete_legacy=digest in self._legacy)


def with_inferred_category(draft: DraftValues) -> DraftValues:
    """Replace a missing or generic category with the one the counterparty implies."""
    inferred = infer_category(
        draft.counterparty, draft.description, draft.direction, draft.category
    )
    if inferred and inferred != draft.category:
        return draft.model_copy(update={"category": inferred})
    return draft


def document_draft(raw: object) -> DraftValues:
    """Parse a stored document draft, falling back to an empty one for unreadable legacy rows."""
    if not raw:
        return DraftValues()
    try:
        return DraftValues.model_validate(raw)
    except ValidationError:
        logger.warning("Ignoring a stored draft that no longer validates.")
        return DraftValues()


def restart_reviews(approval: ApprovalFlow, reverted_documents: list[dict]) -> None:
    """Reopen the review threads of documents a ledger change put back to pending.

    Pass the flow bound to the transaction that reverted them, so the threads and the
    document statuses commit together.
    """
    for document in reverted_documents:
        approval.restart(document["id"], document_draft(document["draft"]))

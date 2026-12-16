"""Document upload, original file streaming, and human review endpoints."""

from __future__ import annotations

from hashlib import sha256
from urllib.parse import quote
from uuid import UUID, uuid4

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, Depends, HTTPException, Request, Response, UploadFile
from pydantic import ValidationError

from ledger import db, search
from ledger.approval import ALREADY_REVIEWED, ApprovalConflict
from ledger.categorize import infer_category, taxonomy_category_ids
from ledger.documents import (
    MAX_FILE_BYTES,
    DocumentError,
    clean_filename,
    contains_excerpt,
    read_document,
)
from ledger.providers import (
    ModelError,
    ProviderRateLimitError,
    TokenBudgetExceededError,
)
from ledger.routers.deps import (
    _RATE_LIMIT_UPLOAD_PER_MIN,
    _delete_original,
    _enforce_user_and_ip_rate_limit,
    _get_original,
    _heavy_work_slot,
    _put_original,
    get_state,
    provider_http_exception,
    rate_limit_writes,
    require_user_id,
)
from ledger.schemas import Document, DocumentList, DraftValues, ReviewRequest
from ledger.tracing import observe

router = APIRouter(tags=["documents"], dependencies=[Depends(rate_limit_writes)])


@router.get("/api/documents")
def list_uploads(request: Request) -> DocumentList:
    user_id = require_user_id(request)
    with get_state(request).pool.connection() as connection:
        return DocumentList(documents=db.list_documents(connection, user_id=user_id))


@router.post("/api/documents", status_code=201)
def upload_file(request: Request, file: UploadFile) -> Document:
    state = get_state(request)
    user_id = require_user_id(request)
    _enforce_user_and_ip_rate_limit(
        request,
        "documents_upload",
        _RATE_LIMIT_UPLOAD_PER_MIN,
        user_id,
    )
    try:
        filename = clean_filename(file.filename)
        data = file.file.read(MAX_FILE_BYTES + 1)
        if len(data) > MAX_FILE_BYTES:
            raise DocumentError("The maximum upload size is 8 MiB.", 413)
        digest = sha256(data).hexdigest()

        with state.pool.connection() as connection:
            if db.has_original(connection, digest, user_id=user_id):
                raise HTTPException(status_code=409, detail="This file has already been uploaded.")
            taxonomy, _is_custom = db.get_user_categories(connection, user_id=user_id)

        with _heavy_work_slot(request):
            with observe(state.settings, "document.parse", {"byte_count": len(data)}):
                media_type, pages = read_document(filename, data)
            text = "\n\n".join(f"[{page.label}]\n{page.text}" for page in pages)
            with observe(state.settings, "document.extract", {"page_count": len(pages)}):
                draft = state.provider.extract(text, categories=taxonomy_category_ids(taxonomy))
            inferred = infer_category(
                draft.counterparty, draft.description, draft.direction, draft.category
            )
            if inferred and inferred != draft.category:
                draft = draft.model_copy(update={"category": inferred})
            with observe(state.settings, "document.index", {"page_count": len(pages)}):
                chunk_rows = search.embed_chunks(pages, filename, state.embedder)

        source = next(
            (
                page
                for page in pages
                if draft.evidence and contains_excerpt(page, draft.evidence)
            ),
            None,
        )
        if source is None:
            source = pages[0]
            draft = draft.model_copy(update={"evidence": None})

        # Stored before the transaction so no lock waits on S3. The key is the user and content
        # digest, so if the transaction fails the object is an orphan that the next upload of the
        # same file overwrites, and nothing needs undoing.
        _put_original(state.originals, digest, data, media_type, user_id)

        document_id = uuid4()
        with state.pool.connection() as connection:
            db.lock(connection, f"document:{user_id}:{digest}")
            if db.has_original(connection, digest, user_id=user_id):
                raise HTTPException(status_code=409, detail="This file has already been uploaded.")
            approval = state.approval.in_transaction(connection)
            for old_id in db.delete_rejected_originals(connection, digest, user_id=user_id):
                approval.reset(old_id)

            document = db.insert_document(
                connection,
                document_id,
                filename,
                media_type,
                digest,
                draft,
                source,
                user_id=user_id,
            )
            search.insert_chunks(connection, document_id, chunk_rows)
            approval.start(document_id, draft)
        return document
    except DocumentError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    except (
        TokenBudgetExceededError,
        ProviderRateLimitError,
        ModelError,
        ValidationError,
    ) as exc:
        raise provider_http_exception(
            exc, model_error_detail="The model could not process this document."
        ) from exc
    except (BotoCoreError, ClientError) as exc:
        raise HTTPException(
            status_code=503, detail="The original file could not be stored."
        ) from exc
    finally:
        file.file.close()


@router.get("/api/documents/{document_id}/file")
def original_file(request: Request, document_id: UUID, download: bool = False) -> Response:
    state = get_state(request)
    user_id = require_user_id(request)
    with state.pool.connection() as connection:
        row = db.find_document(connection, document_id, user_id=user_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    try:
        data = _get_original(state.originals, row["sha256"], user_id)
    except (BotoCoreError, ClientError) as exc:
        if (
            row.get("media_type") == "text/plain"
            and row.get("source_text")
            and row.get("source_label") in ("Recurring subscription", "Manual entry")
        ):
            data = str(row["source_text"]).encode("utf-8")
        else:
            raise HTTPException(
                status_code=503, detail="The original file could not be opened."
            ) from exc
    inline_types = ("application/pdf", "image/png", "image/jpeg", "text/plain")
    disposition = (
        "inline"
        if not download and row["media_type"].startswith(inline_types)
        else "attachment"
    )
    return Response(
        content=data,
        media_type=row["media_type"],
        headers={
            "Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(row['filename'], safe='')}",
            "Content-Security-Policy": (
                "default-src 'none'; img-src 'self' data:; style-src 'unsafe-inline'; "
                "frame-ancestors 'self'; sandbox"
            ),
            "X-Frame-Options": "SAMEORIGIN",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


@router.post("/api/documents/{document_id}/review")
def review(request: Request, document_id: UUID, payload: ReviewRequest) -> Document:
    state = get_state(request)
    user_id = require_user_id(request)
    try:
        draft = payload.draft.confirmed(state.settings.currency) if payload.draft else None
    except (ValueError, OverflowError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    purged: list[str] = []
    legacy: set[str] = set()
    with state.pool.connection() as connection:
        row = db.find_document(connection, document_id, for_update=True, user_id=user_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Document not found.")
        document = db.document_from_row(row)
        if (
            draft
            and draft.evidence
            and (not document.source or not contains_excerpt(document.source, draft.evidence))
        ):
            raise HTTPException(
                status_code=422, detail="The evidence must appear in the source text."
            )
        # The row lock serialises submits. The checkpoint holds the decision that reached the
        # ledger, so it answers a retry and refuses any other decision. Recording it first is
        # safe: the write commits or rolls back with the ledger changes below.
        approval = state.approval.in_transaction(connection)
        pending_draft = (document.draft or DraftValues()) if document.status == "pending" else None
        try:
            if not approval.resume(
                document_id, payload.decision, draft, pending_draft=pending_draft
            ):
                return document
        except ApprovalConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        if document.status != "pending":
            raise HTTPException(status_code=409, detail=ALREADY_REVIEWED)

        try:
            reviewed = db.apply_review(
                connection,
                document_id,
                payload.decision,
                draft,
                user_id=user_id,
                purged_digests=purged,
            )
        except db.InvoiceConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except (ValueError, OverflowError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if payload.decision == "reject" and row.get("sha256"):
            digest_str = str(row["sha256"])
            if not db.has_original(connection, digest_str, user_id=user_id):
                purged.append(digest_str)
        legacy = {digest for digest in purged if not db.has_any_document_digest(connection, digest)}

    # Approving a recurring receipt can replace an auto-billed cycle, whose note is purged too.
    for digest in purged:
        _delete_original(state.originals, digest, user_id, delete_legacy=digest in legacy)
    return reviewed

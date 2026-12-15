"use client";

import type { DragEvent, FormEvent, RefObject } from "react";

import { fileKindBadge, formatBytes, monthLabel, type LedgerDocument } from "@/lib/ledger";
import { CollapseChevron } from "./primitives";
import type { QueuedUploadFile, ReadyPendingDoc, UploadBatchProgress } from "./types";

export type UploadCardProps = {
  collapsible: boolean;
  uploadCollapsed: boolean;
  onToggleCollapse: () => void;
  uploadCardRef: RefObject<HTMLElement | null>;
  fileInputRef: RefObject<HTMLInputElement | null>;
  pendingDocs: LedgerDocument[];
  readyPendingDocs: ReadyPendingDoc[];
  activeReviewDoc: LedgerDocument | null;
  queuedFiles: QueuedUploadFile[];
  dragging: boolean;
  uploading: boolean;
  reviewing: boolean;
  approvingAllPending: boolean;
  uploadBatchProgress: UploadBatchProgress | null;
  uploadElapsed: number;
  uploadError: string;
  uploadMessage: string;
  jumpMonth: string | null;
  onSetDragging: (next: boolean) => void;
  onDrop: (event: DragEvent<HTMLDivElement>) => void;
  onQueueFiles: (files: File[]) => void;
  onRemoveQueuedFile: (id: string) => void;
  onUploadSubmit: (event: FormEvent<HTMLFormElement>) => void;
  onOpenReview: (docId: string) => void;
  onApproveAllReadyPending: () => void;
  onSelectMonth: (nextMonth: string) => void;
};

export function UploadCard({
  collapsible,
  uploadCollapsed,
  onToggleCollapse,
  uploadCardRef,
  fileInputRef,
  pendingDocs,
  readyPendingDocs,
  activeReviewDoc,
  queuedFiles,
  dragging,
  uploading,
  reviewing,
  approvingAllPending,
  uploadBatchProgress,
  uploadElapsed,
  uploadError,
  uploadMessage,
  jumpMonth,
  onSetDragging,
  onDrop,
  onQueueFiles,
  onRemoveQueuedFile,
  onUploadSubmit,
  onOpenReview,
  onApproveAllReadyPending,
  onSelectMonth,
}: UploadCardProps) {
  const collapsed = collapsible && uploadCollapsed;

  return (
    <section
      ref={uploadCardRef}
      className="card intake-card"
      id="documents"
      aria-labelledby="documents-heading"
    >
      <div className="card-head intake-head">
        <div className="card-title-group">
          <h2 id="documents-heading">Upload invoice or receipt</h2>
          {pendingDocs.length > 0 && (
            <button
              type="button"
              className="pending-alert-pill"
              onClick={() => onOpenReview(pendingDocs[0].id)}
            >
              {pendingDocs.length} to review
            </button>
          )}
        </div>

        {collapsible && (
          <button
            type="button"
            className={"panel-collapse-btn" + (collapsed ? " is-collapsed" : "")}
            aria-expanded={!collapsed}
            aria-label={collapsed ? "Expand upload panel" : "Minimize upload panel"}
            title={collapsed ? "Expand upload panel" : "Minimize upload panel"}
            onClick={onToggleCollapse}
          >
            <CollapseChevron />
          </button>
        )}
      </div>

      <div
        className={"panel-collapsible" + (collapsed ? " is-collapsed" : "")}
        aria-hidden={collapsed || undefined}
      >
        <div className="panel-collapsible-inner">
          <form className="upload-form" onSubmit={onUploadSubmit} aria-label="Upload document">
            <div
              className={"dropzone is-compact" + (dragging ? " is-dragging" : "")}
              onDragOver={(event) => {
                event.preventDefault();
                onSetDragging(true);
              }}
              onDragLeave={() => onSetDragging(false)}
              onDrop={onDrop}
            >
              <input
                ref={fileInputRef}
                id="invoice"
                name="file"
                type="file"
                multiple
                className="file-input-hidden"
                accept=".pdf,.docx,.txt,.jpeg,.jpg,.png"
                aria-describedby="file-types"
                disabled={uploading || reviewing}
                onChange={(event) => {
                  const chosen = Array.from(event.target.files ?? []);
                  onQueueFiles(chosen);
                }}
              />

              <div className="drop-compact-row">
                <div className="drop-icon" aria-hidden="true">
                  <svg width="20" height="20" viewBox="0 0 24 24" fill="none">
                    <path
                      d="M14 3.5H7.5A2 2 0 0 0 5.5 5.5v13a2 2 0 0 0 2 2h9a2 2 0 0 0 2-2V8.5L14 3.5Z"
                      stroke="currentColor"
                      strokeWidth="1.7"
                      strokeLinejoin="round"
                    />
                    <path
                      d="M14 3.5v5h4.5"
                      stroke="currentColor"
                      strokeWidth="1.7"
                      strokeLinejoin="round"
                    />
                    <path
                      d="M12 16.5v-5m0 0-2 2m2-2 2 2"
                      stroke="currentColor"
                      strokeWidth="1.7"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    />
                  </svg>
                </div>
                <div className="drop-compact-copy">
                  <label className="drop-label" htmlFor="invoice">
                    Invoice or receipt
                  </label>
                  {queuedFiles.length === 1 ? (
                    <p className="drop-selected-line" id="file-types">
                      {queuedFiles[0].file.name} · {formatBytes(queuedFiles[0].file.size)}
                    </p>
                  ) : queuedFiles.length > 1 ? (
                    <p className="drop-selected-line" id="file-types">
                      {queuedFiles.length} files queued ·{" "}
                      {formatBytes(queuedFiles.reduce((sum, item) => sum + item.file.size, 0))}{" "}
                      total
                    </p>
                  ) : (
                    <p className="drop-hint" id="file-types">
                      PDF, PNG, JPG, DOCX, or TXT. Categories fill in automatically.
                    </p>
                  )}
                </div>
              </div>

              {(queuedFiles.length > 1 || queuedFiles.some((q) => q.status === "error")) && (
                <ul className="upload-queue-list" aria-label="Queued files for upload">
                  {queuedFiles.map((item) => (
                    <li key={item.id} className={"upload-queue-item is-" + item.status}>
                      <div className="upload-queue-main">
                        <span className="kind-badge">{fileKindBadge(item.file.name)}</span>
                        <span className="upload-queue-name" title={item.error || item.file.name}>
                          {item.file.name}
                        </span>
                        <span className="upload-queue-size">{formatBytes(item.file.size)}</span>
                      </div>
                      <div className="upload-queue-right">
                        <span
                          className={"upload-queue-status is-" + item.status}
                          title={item.error}
                        >
                          {item.status === "queued"
                            ? "Queued"
                            : item.status === "extracting"
                              ? "Extracting…"
                              : item.status === "ready"
                                ? "Ready"
                                : item.error
                                  ? item.error
                                  : "Error"}
                        </span>
                        {!uploading && (
                          <button
                            type="button"
                            className="upload-queue-remove"
                            aria-label={`Remove ${item.file.name}`}
                            onClick={() => onRemoveQueuedFile(item.id)}
                          >
                            ×
                          </button>
                        )}
                      </div>
                    </li>
                  ))}
                </ul>
              )}

              <button
                className="btn btn-dark drop-submit-full"
                type="submit"
                disabled={uploading || reviewing}
              >
                {uploading
                  ? uploadBatchProgress
                    ? `Uploading ${uploadBatchProgress.current} of ${uploadBatchProgress.total}…`
                    : `Reading… (${uploadElapsed}s)`
                  : "Upload file"}
              </button>
            </div>

            {uploadError && (
              <p className="msg-error" role="alert">
                {uploadError}
              </p>
            )}

            {uploadMessage && (
              <div className="msg-success" role="status">
                <span>{uploadMessage}</span>
                {jumpMonth && (
                  <button
                    type="button"
                    className="text-link-btn"
                    onClick={() => onSelectMonth(jumpMonth)}
                  >
                    View {monthLabel(jumpMonth)}
                  </button>
                )}
              </div>
            )}

            {pendingDocs.length > 0 && !activeReviewDoc && (
              <div className="pending-queue-strip">
                <span>
                  {pendingDocs.length === 1
                    ? "1 draft ready for review"
                    : `${pendingDocs.length} drafts ready for review`}
                </span>
                <div className="pending-queue-actions">
                  {readyPendingDocs.length >= 2 && (
                    <button
                      type="button"
                      className="btn-compact btn-compact-brand"
                      disabled={approvingAllPending || reviewing || uploading}
                      onClick={onApproveAllReadyPending}
                    >
                      {approvingAllPending
                        ? "Approving…"
                        : `Approve all ready (${readyPendingDocs.length})`}
                    </button>
                  )}
                  <button
                    type="button"
                    className="text-link-btn"
                    onClick={() => onOpenReview(pendingDocs[0].id)}
                  >
                    Review draft
                  </button>
                </div>
              </div>
            )}
          </form>
        </div>
      </div>
    </section>
  );
}

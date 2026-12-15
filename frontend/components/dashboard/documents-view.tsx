"use client";

import {
  fileKindBadge,
  money,
  monthLabel,
  originalUrl,
  type LedgerDocument,
} from "@/lib/ledger";
import { CheckCircleIcon, DocumentsNavIcon } from "../nav-icons";
import { DOCUMENT_STATUS_LABELS, PAGE_SIZE, monthPattern } from "./helpers";
import { SkeletonDocsList } from "./primitives";
import type {
  DocStatusFilter,
  DocVaultStats,
  InspectorOpenOptions,
  WorkspaceView,
} from "./types";
import { UploadCard, type UploadCardProps } from "./upload-card";

const DOC_STATUS_TABS = [
  { id: "all", label: "All" },
  { id: "pending", label: "Pending" },
  { id: "approved", label: "Approved" },
  { id: "rejected", label: "Rejected" },
] as const;

export type DocumentsViewProps = {
  documents: LedgerDocument[] | null;
  filteredDocuments: LedgerDocument[];
  visibleDocuments: LedgerDocument[];
  docVaultStats: DocVaultStats;
  docStatusFilter: DocStatusFilter;
  onSetDocStatusFilter: (next: DocStatusFilter) => void;
  documentsError: string;
  documentsErrorStatus: number | null;
  onOpenAuth?: (mode: "login" | "signup") => void;
  onRetryDocuments: () => void;
  month: string;
  reviewing: boolean;
  uploading: boolean;
  onSelectMonth: (nextMonth: string) => void;
  onNavigate: (view: WorkspaceView) => void;
  onOpenInspector: (documentId: string, opts?: InspectorOpenOptions) => void;
  onOpenReview: (docId: string) => void;
  onLoadMoreDocuments: () => void;
  onShowAllDocuments: () => void;
  onShowLessDocuments: () => void;
  uploadCardProps: Omit<UploadCardProps, "collapsible">;
};

export function DocumentsView({
  documents,
  filteredDocuments,
  visibleDocuments,
  docVaultStats,
  docStatusFilter,
  onSetDocStatusFilter,
  documentsError,
  documentsErrorStatus,
  onOpenAuth,
  onRetryDocuments,
  month,
  reviewing,
  uploading,
  onSelectMonth,
  onNavigate,
  onOpenInspector,
  onOpenReview,
  onLoadMoreDocuments,
  onShowAllDocuments,
  onShowLessDocuments,
  uploadCardProps,
}: DocumentsViewProps) {
  return (
    <div className="documents-view-stage">
      <section className="kpi-deck view-bento-strip is-docs" aria-label="Document vault summary">
        <div className="kpi-card is-hero is-compact-tile">
          <div className="kpi-card-top">
            <span className="kpi-label">Vault files</span>
            <span className="hero-status-pill is-pos">{docVaultStats.approved} approved</span>
          </div>
          <div className="kpi-hero-figure is-compact-val">{docVaultStats.total}</div>
          <p className="hero-foot-meta">
            Originals stored for receipts, invoices &amp; statements
          </p>
        </div>

        <div className="kpi-card is-inflow is-compact-tile">
          <div className="kpi-card-top">
            <span className="kpi-label">Approved</span>
            <span className="kpi-icon-badge is-in" aria-hidden="true">
              <CheckCircleIcon size={15} />
            </span>
          </div>
          <div className="kpi-figure is-in">{docVaultStats.approved}</div>
          <p className="kpi-caption">Saved to your ledger</p>
        </div>

        <div className="kpi-card is-unpaid is-compact-tile">
          <div className="kpi-card-top">
            <span className="kpi-label">Pending review</span>
            <span className="kpi-icon-badge is-open" aria-hidden="true">
              <DocumentsNavIcon size={15} />
            </span>
          </div>
          <div className="kpi-figure is-open">{docVaultStats.pending}</div>
          <p className="kpi-caption">
            {docVaultStats.pending > 0 ? "Waiting for approval" : "Review queue clear"}
          </p>
        </div>

        <div className="kpi-card is-outflow is-compact-tile">
          <div className="kpi-card-top">
            <span className="kpi-label">Rejected</span>
            <span className="kpi-icon-badge is-out" aria-hidden="true">
              <svg width="14" height="14" viewBox="0 0 16 16" fill="none">
                <path
                  d="M4.5 4.5l7 7M11.5 4.5l-7 7"
                  stroke="currentColor"
                  strokeWidth="1.8"
                  strokeLinecap="round"
                />
              </svg>
            </span>
          </div>
          <div className="kpi-figure is-out">{docVaultStats.rejected}</div>
          <p className="kpi-caption">Excluded from totals</p>
        </div>
      </section>

      <UploadCard collapsible={false} {...uploadCardProps} />

      <section className="card docs-vault-card" aria-labelledby="docs-vault-heading">
        <div className="card-head">
          <div className="card-title-group">
            <h2 id="docs-vault-heading">Uploaded files</h2>
            <span className="count-pill">{filteredDocuments.length}</span>
          </div>

          <div className="filter-pills" role="group" aria-label="Filter uploaded files">
            {DOC_STATUS_TABS.map((tab) => (
              <button
                key={tab.id}
                type="button"
                className={"filter-pill" + (docStatusFilter === tab.id ? " is-active" : "")}
                aria-pressed={docStatusFilter === tab.id}
                onClick={() => onSetDocStatusFilter(tab.id)}
              >
                {tab.label}
              </button>
            ))}
          </div>
        </div>

        {documentsError && (
          <div className="msg-error" role="alert">
            <span>{documentsError} </span>
            {documentsErrorStatus === 401 && onOpenAuth ? (
              <button className="text-link-btn" type="button" onClick={() => onOpenAuth("login")}>
                Sign in
              </button>
            ) : (
              <button className="text-link-btn" type="button" onClick={onRetryDocuments}>
                Retry
              </button>
            )}
          </div>
        )}
        {!documents && !documentsError && <SkeletonDocsList />}
        {documents && filteredDocuments.length === 0 && (
          <div className="empty-box">
            <p>
              {documents.length === 0
                ? "No files uploaded yet. Drop a receipt or invoice above."
                : "No files match this status filter."}
            </p>
          </div>
        )}
        {documents && filteredDocuments.length > 0 && (
          <>
            <ul className="doc-list">
              {visibleDocuments.map((doc) => {
                const docMonth =
                  (doc.draft?.paid_on ?? doc.draft?.issued_on)?.slice(0, 7) ?? null;
                return (
                  <li className="doc-row" key={doc.id}>
                    <div className="doc-row-main">
                      <div className="doc-row-title">
                        <span className="kind-badge">{fileKindBadge(doc.filename)}</span>
                        <a
                          className="entry-link"
                          href={originalUrl(doc.id)}
                          target="_blank"
                          rel="noreferrer"
                        >
                          {doc.filename}
                        </a>
                      </div>
                      <div className="doc-row-meta">
                        <span
                          className={
                            "status-pill " +
                            (doc.status === "approved"
                              ? "is-paid"
                              : doc.status === "pending"
                                ? "is-open"
                                : "is-rejected")
                          }
                        >
                          {DOCUMENT_STATUS_LABELS[doc.status]}
                        </span>
                        {doc.draft?.counterparty && <span>{doc.draft.counterparty}</span>}
                        {doc.draft?.amount && (
                          <span>{money(doc.draft.amount, doc.draft.currency)}</span>
                        )}
                      </div>
                    </div>
                    <div className="doc-row-actions">
                      {doc.status === "approved" &&
                        docMonth &&
                        monthPattern.test(docMonth) &&
                        docMonth !== month && (
                          <button
                            type="button"
                            className="text-link-btn"
                            onClick={() => {
                              onSelectMonth(docMonth);
                              onNavigate("transactions");
                            }}
                          >
                            Show {monthLabel(docMonth)}
                          </button>
                        )}
                      <button
                        type="button"
                        className="view-file-btn"
                        onClick={() =>
                          onOpenInspector(doc.id, {
                            fallbackName: doc.filename,
                            tab: "document",
                          })
                        }
                      >
                        Preview
                      </button>
                      {doc.status === "pending" && (
                        <button
                          type="button"
                          className="btn-compact btn-compact-secondary"
                          disabled={reviewing || uploading}
                          onClick={() => onOpenReview(doc.id)}
                        >
                          Review draft
                        </button>
                      )}
                    </div>
                  </li>
                );
              })}
            </ul>

            {filteredDocuments.length > PAGE_SIZE && (
              <div
                className="list-pagination-bar"
                role="navigation"
                aria-label="Documents pagination"
              >
                <span className="pagination-summary">
                  Showing {visibleDocuments.length} of {filteredDocuments.length} files
                </span>
                <div className="pagination-actions">
                  {visibleDocuments.length < filteredDocuments.length ? (
                    <>
                      <button
                        type="button"
                        className="btn-compact btn-compact-secondary"
                        onClick={onLoadMoreDocuments}
                      >
                        Load more (+
                        {Math.min(PAGE_SIZE, filteredDocuments.length - visibleDocuments.length)})
                      </button>
                      <button
                        type="button"
                        className="btn-compact btn-compact-ghost"
                        onClick={onShowAllDocuments}
                      >
                        Show all
                      </button>
                    </>
                  ) : (
                    <button
                      type="button"
                      className="btn-compact btn-compact-ghost"
                      onClick={onShowLessDocuments}
                    >
                      Show less
                    </button>
                  )}
                </div>
              </div>
            )}
          </>
        )}
      </section>
    </div>
  );
}

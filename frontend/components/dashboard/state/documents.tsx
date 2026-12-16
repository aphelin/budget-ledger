"use client";

import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";

import { inferClientCategory } from "@/lib/categories";
import {
  api,
  buildApprovableDraft,
  errorMessage,
  getErrorStatus,
  type LedgerDocument,
} from "@/lib/ledger";
import { PAGE_SIZE, monthPattern } from "../helpers";
import type { DocStatusFilter, DocVaultStats, ReadyPendingDoc } from "../types";
import { createWorkspaceContext } from "./context";
import { useOverview } from "./overview";
import { useWorkspaceRoute } from "./route";
import { useWorkspaceSync } from "./sync";

export type DocumentsState = {
  documents: LedgerDocument[] | null;
  error: string;
  errorStatus: number | null;
  retry: () => void;
  reload: () => void;
  /** Puts a document the API just returned into the list without waiting for a refetch. */
  storeDocument: (document: LedgerDocument) => void;
  pendingDocs: LedgerDocument[];
  readyPendingDocs: ReadyPendingDoc[];
  reviewId: string | null;
  setReviewId: (id: string | null) => void;
  activeReviewDoc: LedgerDocument | null;
  statusFilter: DocStatusFilter;
  setStatusFilter: (next: DocStatusFilter) => void;
  filteredDocuments: LedgerDocument[];
  visibleDocuments: LedgerDocument[];
  setVisibleCount: (next: number | ((count: number) => number)) => void;
  vaultStats: DocVaultStats;
  /** Months with entries, newest first, for the period pickers. */
  recordedMonths: string[];
};

const [DocumentsContext, useDocuments] = createWorkspaceContext<DocumentsState>("Documents");
export { useDocuments };

export function DocumentsProvider({ children }: { children: ReactNode }) {
  const { refreshKey } = useWorkspaceSync();
  const { filters, replaceQuery } = useWorkspaceRoute();
  const { meta, activeCurrency, fxRates } = useOverview();
  const statusFilter = filters.docStatusFilter;

  const [documents, setDocuments] = useState<LedgerDocument[] | null>(null);
  const [error, setError] = useState("");
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [version, setVersion] = useState(0);
  const [reviewId, setReviewId] = useState<string | null>(null);
  // A page count belongs to the filter it was expanded on; another filter starts at one page.
  const [page, setPage] = useState({ filter: statusFilter, count: PAGE_SIZE });
  const visibleCount = page.filter === statusFilter ? page.count : PAGE_SIZE;

  useEffect(() => {
    const controller = new AbortController();
    setError("");
    setErrorStatus(null);
    api<{ documents: LedgerDocument[] }>("/documents", { signal: controller.signal })
      .then((data) => {
        if (!controller.signal.aborted) setDocuments(data.documents);
      })
      .catch((reason) => {
        if (controller.signal.aborted) return;
        setError(errorMessage(reason));
        setErrorStatus(getErrorStatus(reason));
      });
    return () => controller.abort();
  }, [refreshKey, version]);

  const storeDocument = useCallback((document: LedgerDocument) => {
    setDocuments((current) => {
      if (!current) return [document];
      if (current.some((existing) => existing.id === document.id)) {
        return current.map((existing) => (existing.id === document.id ? document : existing));
      }
      return [document, ...current];
    });
  }, []);

  const pendingDocs = useMemo(
    () => (documents ?? []).filter((doc) => doc.status === "pending"),
    [documents],
  );
  const readyPendingDocs = useMemo<ReadyPendingDoc[]>(() => {
    const list: ReadyPendingDoc[] = [];
    for (const doc of pendingDocs) {
      const inferred = !doc.draft?.category
        ? inferClientCategory(
            doc.draft?.counterparty ?? "",
            doc.draft?.description ?? "",
            doc.draft?.direction ?? "",
          )
        : null;
      const draft = buildApprovableDraft(doc, activeCurrency, inferred, fxRates);
      if (draft) list.push({ doc, draft });
    }
    return list;
  }, [pendingDocs, activeCurrency, fxRates]);
  const activeReviewDoc = useMemo(
    () => pendingDocs.find((doc) => doc.id === reviewId) ?? null,
    [pendingDocs, reviewId],
  );

  const filteredDocuments = useMemo(() => {
    const list = documents ?? [];
    return statusFilter === "all" ? list : list.filter((doc) => doc.status === statusFilter);
  }, [documents, statusFilter]);
  const visibleDocuments = useMemo(
    () => filteredDocuments.slice(0, visibleCount),
    [filteredDocuments, visibleCount],
  );
  const vaultStats = useMemo<DocVaultStats>(() => {
    const list = documents ?? [];
    let approved = 0;
    let pending = 0;
    let rejected = 0;
    for (const doc of list) {
      if (doc.status === "approved") approved += 1;
      else if (doc.status === "pending") pending += 1;
      else rejected += 1;
    }
    return { total: list.length, approved, pending, rejected };
  }, [documents]);

  const recordedMonths = useMemo(() => {
    const months = new Set<string>(meta?.recorded_months ?? []);
    for (const doc of documents ?? []) {
      if (doc.status === "approved" && doc.draft) {
        const docMonth = (doc.draft.paid_on ?? doc.draft.issued_on)?.slice(0, 7) ?? "";
        if (monthPattern.test(docMonth)) months.add(docMonth);
      }
    }
    return Array.from(months).sort().reverse();
  }, [meta, documents]);

  const setStatusFilter = useCallback(
    (next: DocStatusFilter) => replaceQuery({ docStatusFilter: next }),
    [replaceQuery],
  );
  const setVisibleCount = useCallback(
    (next: number | ((count: number) => number)) =>
      setPage((prev) => {
        const count = prev.filter === statusFilter ? prev.count : PAGE_SIZE;
        return { filter: statusFilter, count: typeof next === "function" ? next(count) : next };
      }),
    [statusFilter],
  );
  const reload = useCallback(() => setVersion((v) => v + 1), []);

  const value = useMemo<DocumentsState>(
    () => ({
      documents,
      error,
      errorStatus,
      retry: reload,
      reload,
      storeDocument,
      pendingDocs,
      readyPendingDocs,
      reviewId,
      setReviewId,
      activeReviewDoc,
      statusFilter,
      setStatusFilter,
      filteredDocuments,
      visibleDocuments,
      setVisibleCount,
      vaultStats,
      recordedMonths,
    }),
    [
      documents,
      error,
      errorStatus,
      reload,
      storeDocument,
      pendingDocs,
      readyPendingDocs,
      reviewId,
      activeReviewDoc,
      statusFilter,
      setStatusFilter,
      filteredDocuments,
      visibleDocuments,
      setVisibleCount,
      vaultStats,
      recordedMonths,
    ],
  );
  return <DocumentsContext value={value}>{children}</DocumentsContext>;
}

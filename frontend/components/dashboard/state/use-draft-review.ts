"use client";

import { useRef, useState } from "react";

import {
  api,
  errorMessage,
  json,
  money,
  monthLabel,
  type Draft,
  type LedgerDocument,
} from "@/lib/ledger";
import { useToast } from "../../toast";
import { monthPattern } from "../helpers";
import { useCopilot } from "./copilot";
import { useDocuments } from "./documents";
import { useOverview } from "./overview";
import { useWorkspaceSync } from "./sync";
import { useLatestCallback } from "./use-latest-callback";
import type { SessionGuard } from "./use-session-guard";

export type DraftReviewScope = {
  session: SessionGuard;
  setUploadMessage: (message: string) => void;
  setUploadError: (message: string) => void;
};

/** Approving or rejecting extracted drafts from the review card and the upload card. */
export function useDraftReview({ session, setUploadMessage, setUploadError }: DraftReviewScope) {
  const { toast } = useToast();
  const { refreshAll } = useWorkspaceSync();
  const overview = useOverview();
  const documents = useDocuments();
  const { markConfirmation } = useCopilot();
  const [reviewing, setReviewing] = useState(false);
  const [reviewError, setReviewError] = useState("");
  const [approvingAllPending, setApprovingAllPending] = useState(false);
  const reviewingRef = useRef(false);

  const openReview = useLatestCallback((docId: string) => {
    setReviewError("");
    documents.setReviewId(docId);
  });

  function announceApproval(
    document: LedgerDocument,
    draft: Draft | null,
    entryMonth: string | null,
  ) {
    const cpLabel = draft?.counterparty || document.filename;
    const amtLabel = money(draft?.amount ?? null, draft?.currency ?? overview.activeCurrency);
    if (!entryMonth || !monthPattern.test(entryMonth) || entryMonth === overview.month) {
      setUploadMessage("Entry saved to the ledger.");
      toast({ tone: "success", title: "Saved to ledger", description: `${cpLabel} · ${amtLabel}` });
      return;
    }
    const { currentOverview } = overview;
    if (!overview.userChangedMonth && (!currentOverview || currentOverview.entries.length === 0)) {
      overview.showMonth(entryMonth);
      setUploadMessage("Entry saved. Now viewing " + monthLabel(entryMonth) + ".");
      toast({
        tone: "success",
        title: "Saved to ledger",
        description: `${cpLabel} (${amtLabel}) · ${monthLabel(entryMonth)}`,
      });
      return;
    }
    overview.setJumpMonth(entryMonth);
    setUploadMessage("Entry saved to " + monthLabel(entryMonth) + ".");
    toast({
      tone: "success",
      title: "Saved to ledger",
      description: `${cpLabel} (${amtLabel}) in ${monthLabel(entryMonth)}.`,
      action: {
        label: `View ${monthLabel(entryMonth)}`,
        onClick: () => overview.selectMonth(entryMonth),
      },
    });
  }

  const review = useLatestCallback(
    async (id: string, decision: "approve" | "reject", draft: Draft | null) => {
      if (reviewingRef.current || reviewing) return;
      const startSession = session.generation();
      reviewingRef.current = true;
      setReviewing(true);
      setReviewError("");
      setUploadMessage("");
      overview.setJumpMonth(null);
      try {
        const document = await api<LedgerDocument>(
          "/documents/" + encodeURIComponent(id) + "/review",
          json({ decision, draft }),
        );
        if (session.generation() !== startSession) return;
        documents.storeDocument(document);
        documents.setReviewId(null);
        refreshAll();
        const entryMonth = (draft?.paid_on ?? draft?.issued_on)?.slice(0, 7) ?? null;
        markConfirmation(id, {
          document,
          status: decision === "approve" ? "approved" : "rejected",
          error: undefined,
          savedMonth: decision === "approve" ? entryMonth : null,
        });
        if (decision === "approve") {
          announceApproval(document, draft, entryMonth);
        } else {
          setUploadMessage("Draft rejected.");
          toast({
            tone: "info",
            title: "Draft rejected",
            description: `Discarded ${document.filename} from review.`,
          });
        }
      } catch (error) {
        if (session.generation() !== startSession) return;
        const errText = errorMessage(error);
        setReviewError(errText);
        toast({ tone: "warning", title: "Review failed", description: errText });
      } finally {
        if (session.generation() === startSession) {
          reviewingRef.current = false;
          setReviewing(false);
        }
      }
    },
  );

  const approveAllReadyPending = useLatestCallback(async () => {
    const ready = documents.readyPendingDocs;
    if (approvingAllPending || ready.length === 0) return;
    setApprovingAllPending(true);
    setUploadError("");
    setUploadMessage("");
    let approvedCount = 0;
    let firstError = "";
    try {
      for (const item of ready) {
        try {
          const updated = await api<LedgerDocument>(
            "/documents/" + encodeURIComponent(item.doc.id) + "/review",
            json({ decision: "approve", draft: item.draft }),
          );
          documents.storeDocument(updated);
          approvedCount += 1;
          markConfirmation(item.doc.id, {
            document: updated,
            status: "approved",
            error: undefined,
            savedMonth: (item.draft.paid_on ?? item.draft.issued_on)?.slice(0, 7) ?? null,
          });
        } catch (error) {
          firstError ||= errorMessage(error);
        }
      }
      if (approvedCount > 0) {
        documents.setReviewId(null);
        refreshAll();
        const plural = approvedCount === 1 ? "draft" : "drafts";
        setUploadMessage(`Approved ${approvedCount} ${plural} and saved to the ledger.`);
        toast({
          tone: "success",
          title: `Saved ${approvedCount} ${plural}`,
          description: "Updated your ledger totals and budgets.",
        });
      }
      if (firstError) {
        setUploadError(firstError);
        toast({
          tone: "warning",
          title: "Some drafts could not be saved",
          description: firstError,
        });
      }
    } finally {
      setApprovingAllPending(false);
    }
  });

  return {
    reviewing,
    reviewError,
    setReviewError,
    approvingAllPending,
    openReview,
    review,
    approveAllReadyPending,
  };
}

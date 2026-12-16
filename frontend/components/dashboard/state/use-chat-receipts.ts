"use client";

import { useRef, useState } from "react";

import {
  api,
  buildApprovableDraft,
  errorMessage,
  fileKindBadge,
  getErrorStatus,
  json,
  money,
  monthLabel,
  type Draft,
  type LedgerDocument,
} from "@/lib/ledger";
import { useToast } from "../../toast";
import {
  confirmAllSummary,
  confirmAllToast,
  inferredCategory,
  receiptSummary,
} from "../chat-receipt-text";
import { monthPattern } from "../helpers";
import type { ChatConfirmationState, ChatMessage, ChatUploadProgress } from "../types";
import { assistantMessage, messageId, patchConfirmation, type ChatScope } from "./chat-thread";
import { useDocuments } from "./documents";
import { useOverview } from "./overview";
import { useWorkspaceRoute } from "./route";
import { useWorkspaceSync } from "./sync";
import { useTaxonomy } from "./taxonomy";
import { useLatestCallback } from "./use-latest-callback";

const MAX_UPLOAD_BYTES = 8 * 1024 * 1024;

/** Receipts dropped into the chat: upload, the confirmation cards, and saving them. */
export function useChatReceipts(
  { setMessages, setAskError, session, threadRef }: ChatScope,
  messages: ChatMessage[],
) {
  const { toast } = useToast();
  const { refreshAll } = useWorkspaceSync();
  const { navigate } = useWorkspaceRoute();
  const { month, activeCurrency, fxRates, reloadMeta, selectMonth } = useOverview();
  const { taxonomy } = useTaxonomy();
  const documents = useDocuments();
  const [chatUploadProgress, setChatUploadProgress] = useState<ChatUploadProgress | null>(null);
  const [confirmingAll, setConfirmingAll] = useState(false);
  const uploadingRef = useRef(false);
  const inFlightRef = useRef<Set<string>>(new Set());

  const uploadFiles = useLatestCallback(async (rawFiles: File[]) => {
    if (uploadingRef.current || Boolean(chatUploadProgress)) return;
    setAskError("");
    const validFiles: File[] = [];
    for (const file of rawFiles) {
      if (!file.size) setAskError(`"${file.name}" is empty and was skipped.`);
      else if (file.size > MAX_UPLOAD_BYTES) setAskError(`"${file.name}" exceeds 8 MB and was skipped.`);
      else validFiles.push(file);
    }
    if (validFiles.length === 0) return;

    const startSession = session.generation();
    const startThread = threadRef.current;
    const live = () => session.generation() === startSession;
    const sameThread = () => live() && threadRef.current === startThread;
    const controller = session.track();
    uploadingRef.current = true;
    setMessages((prev) => [
      ...prev,
      {
        id: messageId("u"),
        role: "user",
        content: validFiles.length === 1 ? "Uploaded 1 file" : `Uploaded ${validFiles.length} files`,
        attachments: validFiles.map((file) => ({
          name: file.name,
          size: file.size,
          kind: fileKindBadge(file.name),
        })),
      },
    ]);

    try {
      for (let idx = 0; idx < validFiles.length; idx += 1) {
        if (!sameThread() || controller.signal.aborted) break;
        const file = validFiles[idx];
        setChatUploadProgress({ current: idx + 1, total: validFiles.length, filename: file.name });
        const body = new FormData();
        body.append("file", file);
        try {
          const doc = await api<LedgerDocument>("/documents", {
            method: "POST",
            body,
            signal: controller.signal,
          });
          if (!live()) break;
          documents.storeDocument(doc);
          documents.reload();
          reloadMeta();
          if (!sameThread()) break;
          setMessages((prev) => [
            ...prev,
            {
              id: messageId("c"),
              role: "assistant",
              content: receiptSummary(doc, taxonomy, activeCurrency),
              confirmation: { document: doc, status: "pending" },
            },
          ]);
        } catch (error) {
          if (!sameThread() || controller.signal.aborted) break;
          setMessages((prev) => [
            ...prev,
            assistantMessage(`Could not read **${file.name}**: ${errorMessage(error)}`),
          ]);
          const status = getErrorStatus(error);
          if (status === 401 || status === 429) break;
        }
      }
    } finally {
      session.release(controller);
      if (live()) {
        uploadingRef.current = false;
        setChatUploadProgress(null);
      }
    }
  });

  const editDraft = useLatestCallback((msgId: string, nextDraft: Draft) =>
    setMessages((prev) =>
      prev.map((m) =>
        m.id === msgId && m.confirmation
          ? {
              ...m,
              confirmation: {
                ...m.confirmation,
                error: undefined,
                document: { ...m.confirmation.document, draft: nextDraft },
              },
            }
          : m,
      ),
    ),
  );

  async function review(
    msgId: string,
    docId: string,
    draft: Draft | null,
  ): Promise<{ updated: LedgerDocument; startThread: number } | null> {
    const startSession = session.generation();
    const startThread = threadRef.current;
    inFlightRef.current.add(msgId);
    setMessages((prev) => patchConfirmation(prev, msgId, { status: "saving", error: undefined }));
    try {
      const updated = await api<LedgerDocument>(
        "/documents/" + encodeURIComponent(docId) + "/review",
        json({ decision: draft ? "approve" : "reject", draft }),
      );
      if (session.generation() !== startSession) return null;
      documents.storeDocument(updated);
      if (documents.reviewId === docId) documents.setReviewId(null);
      refreshAll();
      return { updated, startThread };
    } catch (error) {
      if (session.generation() !== startSession) return null;
      if (threadRef.current === startThread) {
        setMessages((prev) =>
          patchConfirmation(prev, msgId, { status: "pending", error: errorMessage(error) }),
        );
      }
      throw error;
    } finally {
      inFlightRef.current.delete(msgId);
    }
  }

  async function approve(msgId: string, docId: string, draft: Draft, quiet: boolean) {
    if (inFlightRef.current.has(msgId)) return false;
    let result: Awaited<ReturnType<typeof review>>;
    try {
      result = await review(msgId, docId, draft);
    } catch (error) {
      if (!quiet) {
        toast({
          tone: "warning",
          title: "Could not save receipt",
          description: errorMessage(error),
        });
      }
      return false;
    }
    if (!result) return false;
    const { updated, startThread } = result;
    const savedMonth = (draft.paid_on ?? draft.issued_on)?.slice(0, 7) ?? null;
    const cpLabel = draft.counterparty || updated.filename;
    const amtLabel = money(draft.amount, draft.currency ?? activeCurrency);
    const knownMonth = savedMonth && monthPattern.test(savedMonth) ? savedMonth : null;
    const periodText = knownMonth ? monthLabel(knownMonth) : "your ledger";
    if (!quiet) {
      toast({
        tone: "success",
        title: "Saved to ledger",
        description: `${cpLabel} (${amtLabel}) · ${periodText}`,
        action:
          knownMonth && knownMonth !== month
            ? {
                label: `View ${monthLabel(knownMonth)}`,
                onClick: () => {
                  selectMonth(knownMonth);
                  navigate("transactions");
                },
              }
            : undefined,
      });
    }
    if (threadRef.current === startThread) {
      setMessages((prev) => {
        const next = patchConfirmation(prev, msgId, {
          document: updated,
          status: "approved",
          error: undefined,
          savedMonth,
        });
        if (quiet) return next;
        return [
          ...next,
          assistantMessage(
            `Saved **${cpLabel}** (${amtLabel}) to ${periodText} and updated your totals and budgets.`,
          ),
        ];
      });
    }
    return true;
  }

  const confirmDoc = useLatestCallback((msgId: string, docId: string, draft: Draft) =>
    approve(msgId, docId, draft, false),
  );

  const rejectDoc = useLatestCallback(async (msgId: string, docId: string) => {
    if (inFlightRef.current.has(msgId)) return;
    let result: Awaited<ReturnType<typeof review>>;
    try {
      result = await review(msgId, docId, null);
    } catch (error) {
      toast({ tone: "warning", title: "Could not reject draft", description: errorMessage(error) });
      return;
    }
    if (!result) return;
    const { updated, startThread } = result;
    toast({ tone: "info", title: "Draft rejected", description: `Discarded ${updated.filename}.` });
    if (threadRef.current !== startThread) return;
    setMessages((prev) => [
      ...patchConfirmation(prev, msgId, {
        document: updated,
        status: "rejected",
        error: undefined,
      }),
      assistantMessage(`Rejected **${updated.filename}**. It was not added to your ledger.`),
    ]);
  });

  const confirmAllDocs = useLatestCallback(async () => {
    const pendingMsgs = messages.filter((m) => m.confirmation?.status === "pending");
    if (pendingMsgs.length === 0 || confirmingAll) return;
    setConfirmingAll(true);
    let saved = 0;
    let skipped = 0;
    let failed = 0;
    try {
      for (const msg of pendingMsgs) {
        const doc = msg.confirmation!.document;
        const approvable = buildApprovableDraft(
          doc,
          activeCurrency,
          inferredCategory(doc.draft),
          fxRates,
        );
        if (!approvable) {
          skipped += 1;
          setMessages((prev) =>
            patchConfirmation(prev, msg.id, {
              error: "Click Edit to add the missing amount or date before saving.",
            }),
          );
          continue;
        }
        if (await approve(msg.id, doc.id, approvable, true)) saved += 1;
        else failed += 1;
      }
      toast(confirmAllToast(saved, pendingMsgs.length, failed, skipped));
      setMessages((prev) => [...prev, assistantMessage(confirmAllSummary(saved, failed, skipped))]);
    } finally {
      setConfirmingAll(false);
    }
  });

  const markConfirmation = useLatestCallback(
    (docId: string, patch: Partial<ChatConfirmationState>) =>
      setMessages((prev) =>
        prev.map((m) =>
          m.confirmation && m.confirmation.document.id === docId
            ? { ...m, confirmation: { ...m.confirmation, ...patch } }
            : m,
        ),
      ),
  );

  function reset() {
    uploadingRef.current = false;
    setChatUploadProgress(null);
  }

  return {
    chatUploadProgress,
    confirmingAll,
    uploadFiles,
    editDraft,
    confirmDoc,
    rejectDoc,
    confirmAllDocs,
    markConfirmation,
    reset,
  };
}

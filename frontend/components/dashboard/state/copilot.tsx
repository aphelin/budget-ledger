"use client";

import { useEffect, useMemo, useRef, useState, type ReactNode, type RefObject } from "react";

import {
  api,
  errorMessage,
  json,
  type Answer,
  type ChatTurn,
  type Draft,
  type ProposedAction,
} from "@/lib/ledger";
import { useToast } from "../../toast";
import { chatHistory, routeChatReply, supersedePendingBatches } from "../helpers";
import type { ChatConfirmationState, ChatMessage, ChatUploadProgress } from "../types";
import { assistantMessage, messageId, type ChatScope } from "./chat-thread";
import { createWorkspaceContext } from "./context";
import { useOverview } from "./overview";
import { usePanels } from "./panels";
import { useWorkspaceRoute } from "./route";
import { useChatActionBatches } from "./use-chat-action-batches";
import { useChatReceipts } from "./use-chat-receipts";
import { useLatestCallback } from "./use-latest-callback";
import { useSessionGuard } from "./use-session-guard";

export type CopilotState = {
  messages: ChatMessage[];
  latestAssistantId: string | null;
  asking: boolean;
  askError: string;
  chatUploadProgress: ChatUploadProgress | null;
  pendingConfirmCount: number;
  confirmingAll: boolean;
  chatFeedRef: RefObject<HTMLDivElement | null>;
  /** The unsent question, shared by the docked and full-page panels without re-rendering them. */
  draftRef: RefObject<string>;
  /** Sends a question or a typed reply; false when the input should keep its text. */
  submit: (text: string) => boolean;
  uploadFiles: (files: File[]) => void;
  editDraft: (msgId: string, draft: Draft) => void;
  confirmDoc: (msgId: string, docId: string, draft: Draft) => Promise<boolean>;
  rejectDoc: (msgId: string, docId: string) => Promise<void>;
  confirmAllDocs: () => Promise<void>;
  applyActions: (
    msgId: string,
    actions: ProposedAction[],
    paidDateOverride?: string,
  ) => Promise<void>;
  cancelActions: (msgId: string) => void;
  newChat: () => void;
  /** Keeps a receipt card in step with a review made outside the chat. */
  markConfirmation: (docId: string, patch: Partial<ChatConfirmationState>) => void;
  /** Keeps entries quoted in answers in step with a payment made outside the chat. */
  markEntryPaid: (entryId: string, paidOn: string) => void;
};

const [CopilotContext, useCopilot] = createWorkspaceContext<CopilotState>("Copilot");
export { useCopilot };

export function CopilotProvider({ children }: { children: ReactNode }) {
  const { toast } = useToast();
  const { view } = useWorkspaceRoute();
  const { month, bounds, reloadMeta } = useOverview();
  const { copilotMinimized } = usePanels();
  const session = useSessionGuard();

  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [asking, setAsking] = useState(false);
  const [askError, setAskError] = useState("");
  const chatFeedRef = useRef<HTMLDivElement | null>(null);
  const draftRef = useRef("");
  const threadRef = useRef(0);
  const askingRef = useRef(false);
  const scope: ChatScope = { setMessages, setAskError, session, threadRef };
  const receipts = useChatReceipts(scope, messages);
  const batches = useChatActionBatches(scope);

  useEffect(() => {
    const feed = chatFeedRef.current;
    if (!feed) return;
    const empty = messages.length === 0 && !asking && !receipts.chatUploadProgress;
    feed.scrollTop = empty ? 0 : feed.scrollHeight;
  }, [messages, asking, receipts.chatUploadProgress, view, copilotMinimized]);

  async function ask(text: string) {
    // A pending card stays actionable until the user answers it or a newer proposal replaces it.
    const history: ChatTurn[] = chatHistory(messages);
    const startSession = session.generation();
    const startThread = threadRef.current;
    const controller = session.track();
    const stale = () =>
      session.generation() !== startSession ||
      threadRef.current !== startThread ||
      controller.signal.aborted;
    askingRef.current = true;
    setMessages((prev) => [...prev, { id: messageId("u"), role: "user", content: text }]);
    setAsking(true);
    try {
      const payload: {
        question: string;
        month: string;
        start_date?: string;
        end_date?: string;
        history: ChatTurn[];
      } = { question: text, month, history };
      if (bounds?.isRange) {
        payload.start_date = bounds.startDate;
        payload.end_date = bounds.endDate;
      }
      const data = await api<Answer>("/ask", { ...json(payload), signal: controller.signal });
      if (stale()) return;
      const proposed = data.proposed_actions ?? [];
      const answer: ChatMessage = {
        id: messageId("a"),
        role: "assistant",
        content: data.answer || "Ledger totals for your question are shown below.",
        data,
        ...(proposed.length > 0
          ? { actionBatch: { actions: proposed, status: "pending" as const } }
          : {}),
      };
      setMessages((prev) => [
        ...(proposed.length > 0 ? supersedePendingBatches(prev) : prev),
        answer,
      ]);
      reloadMeta();
    } catch (error) {
      if (stale()) return;
      setAskError(errorMessage(error));
    } finally {
      session.release(controller);
      if (session.generation() === startSession) {
        askingRef.current = false;
        setAsking(false);
      }
    }
  }

  async function applyTypedConfirmation(msgId: string, actions: ProposedAction[]) {
    askingRef.current = true;
    setAsking(true);
    try {
      await batches.applyActions(msgId, actions);
    } finally {
      askingRef.current = false;
      setAsking(false);
    }
  }

  const submit = useLatestCallback((rawText: string): boolean => {
    if (askingRef.current || asking) return false;
    setAskError("");
    const text = rawText.trim();
    if (!text) {
      setAskError("Enter a question first.");
      return false;
    }
    if (!month) return false;

    const prevMessage = messages.length > 0 ? messages[messages.length - 1] : null;
    const route = routeChatReply(text, prevMessage);
    if (route === "ask") {
      void ask(text);
      return true;
    }

    setMessages((prev) => [...prev, { id: messageId("u"), role: "user", content: text }]);
    if (route === "cancel" && prevMessage) {
      batches.cancelActions(prevMessage.id);
    } else if (route === "click-required" || route === "review-card") {
      setMessages((prev) => [
        ...prev,
        assistantMessage(
          route === "click-required"
            ? "Destructive or multi-item changes require clicking the confirmation button on the card above."
            : "Please review the extracted fields and click **Confirm & Save** or **Reject** on the document card above.",
        ),
      ]);
    } else if (route === "apply" && prevMessage?.actionBatch) {
      void applyTypedConfirmation(prevMessage.id, prevMessage.actionBatch.actions);
    }
    return true;
  });

  const newChat = useLatestCallback(() => {
    threadRef.current += 1;
    session.abortAll();
    askingRef.current = false;
    receipts.reset();
    setAsking(false);
    setMessages([]);
    setAskError("");
    toast({
      tone: "info",
      title: "Started new chat",
      description: "Cleared the previous Copilot thread.",
    });
  });

  const markEntryPaid = useLatestCallback((entryId: string, paidOn: string) =>
    setMessages((prev) =>
      prev.map((msg) =>
        msg.data?.summary?.entries?.some((item) => item.id === entryId)
          ? {
              ...msg,
              data: {
                ...msg.data,
                summary: {
                  ...msg.data.summary,
                  entries: msg.data.summary.entries.map((item) =>
                    item.id === entryId ? { ...item, status: "paid", paid_on: paidOn } : item,
                  ),
                },
              },
            }
          : msg,
      ),
    ),
  );

  const latestAssistantId = useMemo(() => {
    for (let i = messages.length - 1; i >= 0; i -= 1) {
      if (messages[i].role === "assistant") return messages[i].id;
    }
    return null;
  }, [messages]);
  const pendingConfirmCount = useMemo(
    () => messages.filter((m) => m.confirmation?.status === "pending").length,
    [messages],
  );

  const { chatUploadProgress, confirmingAll, uploadFiles, editDraft, confirmDoc, rejectDoc } =
    receipts;
  const { confirmAllDocs, markConfirmation } = receipts;
  const { applyActions, cancelActions } = batches;
  const value = useMemo<CopilotState>(
    () => ({
      messages,
      latestAssistantId,
      asking,
      askError,
      chatUploadProgress,
      pendingConfirmCount,
      confirmingAll,
      chatFeedRef,
      draftRef,
      submit,
      uploadFiles: (files) => void uploadFiles(files),
      editDraft,
      confirmDoc,
      rejectDoc,
      confirmAllDocs,
      applyActions,
      cancelActions,
      newChat,
      markConfirmation,
      markEntryPaid,
    }),
    [
      messages,
      latestAssistantId,
      asking,
      askError,
      chatUploadProgress,
      pendingConfirmCount,
      confirmingAll,
      submit,
      uploadFiles,
      editDraft,
      confirmDoc,
      rejectDoc,
      confirmAllDocs,
      applyActions,
      cancelActions,
      newChat,
      markConfirmation,
      markEntryPaid,
    ],
  );
  return <CopilotContext value={value}>{children}</CopilotContext>;
}

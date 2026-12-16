"use client";

import { useRef } from "react";

import { errorMessage, isSubscriptionActionType, type ProposedAction } from "@/lib/ledger";
import { useToast } from "../../toast";
import {
  appliedBatchToast,
  emptyBatchProgress,
  runActionBatch,
  syncMessagesWithBatch,
} from "../chat-actions";
import { budgetsBlockBatch } from "../helpers";
import { assistantMessage, patchActionBatch, type ChatScope } from "./chat-thread";
import { useBudgets } from "./budgets";
import { useOverview } from "./overview";
import { useWorkspaceSync } from "./sync";
import { useLatestCallback } from "./use-latest-callback";

/** Changes Copilot proposed: applying them once confirmed, or cancelling them. */
export function useChatActionBatches({ setMessages, session, threadRef }: ChatScope) {
  const { toast } = useToast();
  const { refreshAll } = useWorkspaceSync();
  const { activeCurrency, fxRates } = useOverview();
  const { budgets, setBudgets } = useBudgets();
  const applyingRef = useRef<Set<string>>(new Set());

  const applyActions = useLatestCallback(
    async (msgId: string, actions: ProposedAction[], paidDateOverride?: string) => {
      if (applyingRef.current.has(msgId)) return;
      // Refuse up front rather than stop halfway with the earlier actions already applied.
      const blocked = budgetsBlockBatch(budgets !== null, actions);
      if (blocked) {
        setMessages((prev) => patchActionBatch(prev, msgId, { error: blocked }));
        return;
      }
      const startSession = session.generation();
      const startThread = threadRef.current;
      applyingRef.current.add(msgId);
      setMessages((prev) =>
        patchActionBatch(prev, msgId, { status: "applying", error: undefined }),
      );
      const progress = emptyBatchProgress();

      try {
        await runActionBatch(
          actions,
          { activeCurrency, fxRates, budgets, paidDateOverride, onBudgetsSaved: setBudgets },
          progress,
        );
        if (session.generation() !== startSession) return;
        refreshAll();
        toast(appliedBatchToast(actions, activeCurrency));
        if (threadRef.current !== startThread) return;
        const done =
          progress.summaries.length === 0
            ? "Done. Your ledger has been updated."
            : actions.some((a) => isSubscriptionActionType(a.action_type))
              ? `Done: ${progress.summaries.join("; ")}. Your subscriptions and ledger are up to date.`
              : `Done: ${progress.summaries.join("; ")}. Your totals and budgets are updated.`;
        setMessages((prev) => [
          ...patchActionBatch(syncMessagesWithBatch(prev, progress), msgId, {
            status: "applied",
            error: undefined,
          }),
          assistantMessage(done),
        ]);
      } catch (error) {
        if (session.generation() !== startSession) return;
        const errText = errorMessage(error);
        const { appliedCount } = progress;
        if (appliedCount === 0) {
          toast({ tone: "warning", title: "Action failed", description: errText });
          if (threadRef.current === startThread) {
            setMessages((prev) =>
              patchActionBatch(prev, msgId, { status: "pending", error: errText }),
            );
          }
          return;
        }
        const remaining = actions.slice(appliedCount);
        const remainingText = `${remaining.length} ${remaining.length === 1 ? "action" : "actions"}`;
        refreshAll();
        toast({
          tone: "warning",
          title: `Applied ${appliedCount} of ${actions.length} actions`,
          description: `Stopped on error: ${errText}`,
        });
        if (threadRef.current !== startThread) return;
        setMessages((prev) => [
          ...patchActionBatch(syncMessagesWithBatch(prev, progress), msgId, {
            actions: remaining,
            status: "pending",
            error: `Applied ${appliedCount} of ${actions.length} actions before an error: ${errText}. Only the remaining ${remaining.length} ${remaining.length === 1 ? "action is" : "actions are"} queued below.`,
          }),
          assistantMessage(
            `Partially applied (${appliedCount}/${actions.length}): ${progress.summaries.join("; ")}. The remaining ${remainingText} failed with: ${errText}`,
          ),
        ]);
      } finally {
        applyingRef.current.delete(msgId);
      }
    },
  );

  const cancelActions = useLatestCallback((msgId: string) => {
    setMessages((prev) => [
      ...patchActionBatch(prev, msgId, { status: "cancelled", error: undefined }),
      assistantMessage("Cancelled. No changes were made to your ledger."),
    ]);
    toast({ tone: "info", title: "Action cancelled", description: "No changes were made." });
  });

  return { applyActions, cancelActions };
}

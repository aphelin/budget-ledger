import type { Dispatch, RefObject, SetStateAction } from "react";

import type { ChatConfirmationState, ChatMessage } from "../types";
import type { SessionGuard } from "./use-session-guard";

/** What the Copilot hooks share: the thread, and the guards that tell whether work is stale. */
export type ChatScope = {
  setMessages: Dispatch<SetStateAction<ChatMessage[]>>;
  setAskError: (message: string) => void;
  session: SessionGuard;
  /** Bumped by New chat; work for an older thread must not add messages to the new one. */
  threadRef: RefObject<number>;
};

export function messageId(prefix: string): string {
  return prefix + "-" + Date.now() + "-" + Math.random().toString(36).slice(2, 7);
}

export function assistantMessage(content: string): ChatMessage {
  return { id: messageId("a"), role: "assistant", content };
}

export function patchConfirmation(
  messages: ChatMessage[],
  msgId: string,
  patch: Partial<ChatConfirmationState>,
): ChatMessage[] {
  return messages.map((m) =>
    m.id === msgId && m.confirmation ? { ...m, confirmation: { ...m.confirmation, ...patch } } : m,
  );
}

export function patchActionBatch(
  messages: ChatMessage[],
  msgId: string,
  patch: Partial<NonNullable<ChatMessage["actionBatch"]>>,
): ChatMessage[] {
  return messages.map((m) =>
    m.id === msgId && m.actionBatch ? { ...m, actionBatch: { ...m.actionBatch, ...patch } } : m,
  );
}

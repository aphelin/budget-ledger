"use client";

import { useRef, useState, type DragEvent } from "react";

import {
  formatBytes,
  isSubscriptionActionType,
  money,
  monthLabel,
} from "@/lib/ledger";
import { SubscriptionActionCard } from "../subscription-chat-card";
import {
  AssistantAnswerText,
  AssistantMessageContent,
  ChatActionCard,
  ChatConfirmCard,
} from "./chat-cards";
import { QUICK_PROMPTS, WELCOME_STARTERS } from "./helpers";
import { CopilotAvatarIcon } from "./primitives";
import type { CopilotPanelProps } from "./types";

export function CopilotPanel({
  variant,
  minimized,
  month,
  monthValid,
  rangeLabel,
  activeCurrency,
  fxRates,
  taxonomy,
  currentOverview,
  unpaidFormatted,
  indexedDocsCount,
  messages,
  latestAssistantId,
  initialQuestion,
  asking,
  askError,
  chatUploadProgress,
  pendingConfirmCount,
  confirmingAll,
  budgetsLoaded,
  chatFeedRef,
  onQuestionDraft,
  onAsk,
  onChatUploadFiles,
  onConfirmChatDoc,
  onRejectChatDoc,
  onEditChatDraft,
  onConfirmAllChatDocs,
  onApplyChatAction,
  onCancelChatAction,
  onJumpToMonth,
  onOpenSubscriptions,
  onOpenSettings,
  onNewChat,
  onMinimize,
  onOpenFullView,
  onExitFullView,
  onPreviewCitation,
}: CopilotPanelProps) {
  const isFull = variant === "full";
  const chatFileInputRef = useRef<HTMLInputElement | null>(null);
  const dragDepthRef = useRef(0);
  const [chatDragging, setChatDragging] = useState(false);
  // Typing stays inside the panel so a keystroke does not re-render the rest of the dashboard.
  const [question, setQuestion] = useState(initialQuestion);

  function changeQuestion(text: string) {
    setQuestion(text);
    onQuestionDraft(text);
  }

  function ask(text: string) {
    if (onAsk(text)) changeQuestion("");
  }

  const hasInFlightChatMutation = messages.some(
    (m) => m.actionBatch?.status === "applying" || m.confirmation?.status === "saving",
  );
  const chatBusy =
    asking || Boolean(chatUploadProgress) || confirmingAll || hasInFlightChatMutation;

  function handleFeedDragEnter(event: DragEvent<HTMLDivElement>) {
    if (!event.dataTransfer.types.includes("Files")) return;
    event.preventDefault();
    dragDepthRef.current += 1;
    setChatDragging(true);
  }

  function handleFeedDragOver(event: DragEvent<HTMLDivElement>) {
    if (!event.dataTransfer.types.includes("Files")) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = "copy";
  }

  function handleFeedDragLeave(event: DragEvent<HTMLDivElement>) {
    if (!event.dataTransfer.types.includes("Files")) return;
    event.preventDefault();
    dragDepthRef.current = Math.max(0, dragDepthRef.current - 1);
    if (dragDepthRef.current === 0) setChatDragging(false);
  }

  function handleFeedDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    dragDepthRef.current = 0;
    setChatDragging(false);
    const dropped = Array.from(event.dataTransfer.files ?? []);
    if (dropped.length > 0 && !chatBusy) {
      onChatUploadFiles(dropped);
    }
  }

  const chatBody = (
    <div className="copilot-main chat-studio-main">
      <div className="copilot-head">
        <div className="copilot-title-wrap">
          <span className="sparkle-badge" aria-hidden="true">
            <CopilotAvatarIcon size={32} />
          </span>
          <div className="copilot-heading-copy">
            <h2 id="questions-heading">Ask your ledger</h2>
            <p className="copilot-sub">
              {isFull ? "Searches all months, receipts, and totals" : "All months & receipts"}
            </p>
          </div>
        </div>

        <div className="copilot-actions">
          {messages.length > 0 && (
            <button
              type="button"
              className="btn-compact btn-compact-ghost"
              disabled={chatBusy}
              onClick={onNewChat}
            >
              New chat
            </button>
          )}
          {isFull ? (
            <button
              type="button"
              className="btn-compact btn-compact-secondary"
              onClick={onExitFullView}
            >
              Overview
            </button>
          ) : (
            <>
              <button
                type="button"
                className="btn-compact btn-compact-secondary"
                onClick={onOpenFullView}
              >
                Full view
              </button>
              <button
                type="button"
                className="copilot-icon-btn"
                aria-label="Minimize AI Copilot"
                title="Minimize AI Copilot"
                onClick={onMinimize}
              >
                <svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true">
                  <path
                    d="M6 3.5L10.5 8L6 12.5"
                    stroke="currentColor"
                    strokeWidth="1.65"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  />
                  <path
                    d="M12.5 3.5V12.5"
                    stroke="currentColor"
                    strokeWidth="1.5"
                    strokeLinecap="round"
                  />
                </svg>
              </button>
            </>
          )}
        </div>
      </div>

      {!isFull && (
        <div className="copilot-context-strip">
          {monthValid && month && (
            <p className="qa-default-month">Default month: {monthLabel(month)}</p>
          )}
          {rangeLabel && <span className="chat-range-pill">{rangeLabel}</span>}
        </div>
      )}

      <div
        className={"chat-feed" + (chatDragging ? " is-dragging" : "")}
        ref={chatFeedRef}
        aria-label="Conversation"
        onDragEnter={handleFeedDragEnter}
        onDragOver={handleFeedDragOver}
        onDragLeave={handleFeedDragLeave}
        onDrop={handleFeedDrop}
      >
        {chatDragging && (
          <div className="chat-drop-overlay" aria-live="polite">
            <div className="chat-drop-overlay-inner">
              <svg width="24" height="24" viewBox="0 0 24 24" fill="none" aria-hidden="true">
                <path
                  d="M12 16V6m0 0-3.5 3.5M12 6l3.5 3.5M5 17.5A2.5 2.5 0 0 0 7.5 20h9a2.5 2.5 0 0 0 2.5-2.5"
                  stroke="currentColor"
                  strokeWidth="1.8"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
              </svg>
              <span>Drop receipts or invoices here to review and save</span>
            </div>
          </div>
        )}

        {messages.length === 0 && !asking && !chatUploadProgress ? (
          <div className={"chat-welcome" + (isFull ? " is-full" : "")}>
            <div className="chat-welcome-head">
              <CopilotAvatarIcon size={28} />
              <h3 className="chat-welcome-title">AI Copilot</h3>
            </div>
            <p className="chat-welcome-copy">
              Drop a receipt here to pull out its details, or ask about your spending for any month.
            </p>
            <div
              className={"chat-starter-grid" + (isFull ? " is-two-col" : "")}
              role="group"
              aria-label="Starter prompts"
            >
              {WELCOME_STARTERS.map((starter) => (
                <button
                  key={starter.prompt}
                  type="button"
                  className="chat-starter-btn"
                  disabled={chatBusy || !month}
                  onClick={() => ask(starter.prompt)}
                >
                  <span className="chat-starter-label">{starter.title}</span>
                  <span className="chat-starter-prompt">{starter.prompt}</span>
                </button>
              ))}
            </div>
          </div>
        ) : (
          <div className="chat-messages">
            {messages.map((msg) => {
              if (msg.role === "user") {
                return (
                  <div className="chat-row is-user" key={msg.id}>
                    <div className="chat-user-bubble chat-bubble is-user">
                      {msg.attachments && msg.attachments.length > 0 && (
                        <div className="chat-attachment-list">
                          {msg.attachments.map((att, idx) => (
                            <span className="chat-attachment-pill" key={att.name + idx}>
                              <span className="chat-att-kind">{att.kind}</span>
                              <span className="chat-att-name">{att.name}</span>
                              <span className="chat-att-size">{formatBytes(att.size)}</span>
                            </span>
                          ))}
                        </div>
                      )}
                      {msg.content && <span className="chat-user-text">{msg.content}</span>}
                    </div>
                  </div>
                );
              }
              const isLatest = msg.id === latestAssistantId;
              const body = msg.data ? (
                <AssistantMessageContent
                  data={msg.data}
                  activeCurrency={activeCurrency}
                  fxRates={fxRates}
                  onPreviewCitation={onPreviewCitation}
                  onOpenSubscriptions={onOpenSubscriptions}
                />
              ) : (
                <AssistantAnswerText text={msg.content} />
              );
              const isSubscriptionBatch = Boolean(
                msg.actionBatch?.actions.some((a) => isSubscriptionActionType(a.action_type)),
              );
              return (
                <div className="chat-row is-assistant" key={msg.id}>
                  <span className="chat-avatar" aria-hidden="true">
                    <CopilotAvatarIcon size={26} />
                  </span>
                  <div className="chat-assistant-col">
                    {isLatest ? (
                      <article className="qa-answer chat-bubble is-assistant" aria-live="polite">
                        {body}
                      </article>
                    ) : (
                      <div className="qa-answer chat-bubble is-assistant is-history">{body}</div>
                    )}
                    {msg.confirmation && (
                      <ChatConfirmCard
                        msgId={msg.id}
                        confirmation={msg.confirmation}
                        currency={activeCurrency}
                        fxRates={fxRates}
                        taxonomy={taxonomy}
                        activeMonth={month}
                        busy={confirmingAll}
                        onConfirm={onConfirmChatDoc}
                        onReject={onRejectChatDoc}
                        onDraftEdit={onEditChatDraft}
                        onPreview={onPreviewCitation}
                        onJumpToMonth={onJumpToMonth}
                        onOpenSettings={onOpenSettings}
                      />
                    )}
                    {msg.actionBatch &&
                      (isSubscriptionBatch ? (
                        <SubscriptionActionCard
                          msgId={msg.id}
                          batch={msg.actionBatch}
                          currency={activeCurrency}
                          fxRates={fxRates}
                          taxonomy={taxonomy}
                          budgetsLoaded={budgetsLoaded}
                          onApply={(id, actions) => onApplyChatAction(id, actions)}
                          onCancel={onCancelChatAction}
                          onOpenSubscriptions={onOpenSubscriptions}
                        />
                      ) : (
                        <ChatActionCard
                          msgId={msg.id}
                          batch={msg.actionBatch}
                          currency={activeCurrency}
                          fxRates={fxRates}
                          budgetsLoaded={budgetsLoaded}
                          onApply={onApplyChatAction}
                          onCancel={onCancelChatAction}
                        />
                      ))}
                  </div>
                </div>
              );
            })}

            {(asking || chatUploadProgress) && (
              <div className="chat-row is-assistant" role="status" aria-live="polite">
                <span className="chat-avatar" aria-hidden="true">
                  <CopilotAvatarIcon size={26} />
                </span>
                <div className="chat-typing">
                  <span className="typing-dots" aria-hidden="true">
                    <span />
                    <span />
                    <span />
                  </span>
                  <span>
                    {chatUploadProgress
                      ? `Extracting ${chatUploadProgress.current} of ${chatUploadProgress.total} · ${chatUploadProgress.filename}…`
                      : "Thinking…"}
                  </span>
                </div>
              </div>
            )}
          </div>
        )}
      </div>

      {pendingConfirmCount >= 2 && (
        <div className="chat-confirm-all-bar" role="region" aria-label="Batch confirm receipts">
          <span className="chat-confirm-all-copy">
            {pendingConfirmCount} drafts ready to confirm
          </span>
          <button
            type="button"
            className="btn-confirm-all"
            disabled={chatBusy}
            onClick={() => void onConfirmAllChatDocs()}
          >
            {confirmingAll ? "Saving…" : `Confirm all (${pendingConfirmCount})`}
          </button>
        </div>
      )}

      {askError && (
        <div className="chat-error-wrap">
          <p className="msg-error" role="alert">
            {askError}
          </p>
        </div>
      )}

      <form
        className="chat-composer"
        onSubmit={(event) => {
          event.preventDefault();
          ask(question);
        }}
      >
        <input
          ref={chatFileInputRef}
          id="chat-invoice-input"
          type="file"
          multiple
          accept=".pdf,.docx,.txt,.jpeg,.jpg,.png"
          className="file-input-hidden"
          disabled={chatBusy}
          onChange={(event) => {
            const picked = Array.from(event.target.files ?? []);
            event.target.value = "";
            if (picked.length > 0) {
              onChatUploadFiles(picked);
            }
          }}
        />
        <div className="chat-composer-row">
          <button
            type="button"
            className="chat-attach-btn"
            aria-label="Attach invoices or receipts to chat"
            title="Attach invoices or receipts"
            disabled={chatBusy}
            onClick={() => chatFileInputRef.current?.click()}
          >
            <svg width="18" height="18" viewBox="0 0 20 20" fill="none" aria-hidden="true">
              <path
                d="M14.7 6.3 8.15 12.85a2.1 2.1 0 1 1-2.97-2.97l7.07-7.07a3.5 3.5 0 0 1 4.95 4.95l-7.07 7.07a4.9 4.9 0 0 1-6.93-6.93l6.55-6.55"
                stroke="currentColor"
                strokeWidth="1.65"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            </svg>
          </button>
          <label className="sr-only" htmlFor="question">
            Question
          </label>
          <input
            id="question"
            className="qa-input"
            type="text"
            placeholder={
              pendingConfirmCount > 0
                ? 'Reply "yes" to save, "no" to skip, or ask a question...'
                : isFull
                  ? "Ask across any month, vendor, or category..."
                  : "Ask any month or vendor..."
            }
            value={question}
            onChange={(event) => changeQuestion(event.target.value)}
            required
            maxLength={1500}
            disabled={chatBusy}
          />
        </div>
        <button className="btn btn-brand qa-submit" type="submit" disabled={chatBusy || !month}>
          {asking ? "Sending…" : "Ask"}
        </button>
      </form>
    </div>
  );

  if (isFull) {
    return (
      <section
        className="card chat-studio is-full-canvas is-full-view"
        id="questions"
        aria-labelledby="questions-heading"
      >
        <div className="chat-studio-grid">
          {chatBody}
          <aside className="chat-context-rail" aria-label="Chat context and quick prompts">
            <div className="chat-context-block">
              <h3 className="chat-rail-heading">Active context</h3>
              {monthValid && month && (
                <p className="qa-default-month">Default month: {monthLabel(month)}</p>
              )}
              {rangeLabel && <span className="chat-range-pill">{rangeLabel}</span>}
              <dl className="chat-context-stats">
                <div>
                  <dt>Cash in</dt>
                  <dd className="ctx-in">
                    {currentOverview
                      ? money(currentOverview.income, currentOverview.currency)
                      : "-"}
                  </dd>
                </div>
                <div>
                  <dt>Cash out</dt>
                  <dd>
                    {currentOverview
                      ? money(currentOverview.expenses, currentOverview.currency)
                      : "-"}
                  </dd>
                </div>
                <div>
                  <dt>Unpaid</dt>
                  <dd className="ctx-open">{unpaidFormatted ?? "-"}</dd>
                </div>
                <div>
                  <dt>Files indexed</dt>
                  <dd>{indexedDocsCount}</dd>
                </div>
              </dl>
            </div>

            <div className="chat-context-block">
              <h3 className="chat-rail-heading">Quick prompts</h3>
              <div className="chat-rail-prompts" role="group" aria-label="Suggested questions">
                {QUICK_PROMPTS.map((sample) => (
                  <button
                    key={sample}
                    type="button"
                    className="chat-rail-prompt"
                    disabled={chatBusy || !month}
                    onClick={() => ask(sample)}
                  >
                    {sample}
                  </button>
                ))}
              </div>
            </div>
          </aside>
        </div>
      </section>
    );
  }

  return (
    <aside
      className={"copilot-dock" + (minimized ? " is-minimized" : "")}
      id="questions"
      aria-labelledby="questions-heading"
      aria-hidden={minimized || undefined}
    >
      <div className="copilot-dock-inner">{chatBody}</div>
    </aside>
  );
}

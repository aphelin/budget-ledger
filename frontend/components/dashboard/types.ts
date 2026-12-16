import type { Dispatch, FormEvent, RefObject, SetStateAction } from "react";

import type { CategoryMainItem } from "@/lib/categories";
import type {
  Answer,
  AuthStatus,
  AuthUser,
  Draft,
  LedgerDocument,
  LedgerEntry,
  Overview,
  PeriodSelection,
  ProposedAction,
} from "@/lib/ledger";

export type WorkspaceView =
  | "overview"
  | "budgets"
  | "subscriptions"
  | "transactions"
  | "documents"
  | "copilot"
  | "settings";

export type EntryFilter = "all" | "expense" | "income" | "pending" | "recurring";
export type EntrySort = "newest" | "highest" | "counterparty";
export type DocStatusFilter = "all" | LedgerDocument["status"];

export type InspectorTarget = {
  documentId: string;
  filename: string;
  entry?: LedgerEntry | null;
  excerpt?: string | null;
  sourceText?: string | null;
  subtitle?: string | null;
  initialTab: "document" | "edit";
};

export type InspectorOpenOptions = {
  fallbackName?: string;
  entry?: LedgerEntry | null;
  excerpt?: string | null;
  tab?: "document" | "edit";
};

export type ChatAttachment = {
  name: string;
  size: number;
  kind: string;
};

export type ChatConfirmationState = {
  document: LedgerDocument;
  status: "pending" | "saving" | "approved" | "rejected";
  error?: string;
  savedMonth?: string | null;
};

export type ChatActionBatchState = {
  actions: ProposedAction[];
  status: "pending" | "applying" | "applied" | "cancelled";
  error?: string;
};

export type ChatMessage = {
  id: string;
  role: "user" | "assistant";
  content: string;
  data?: Answer;
  attachments?: ChatAttachment[];
  confirmation?: ChatConfirmationState;
  actionBatch?: ChatActionBatchState;
};

export type QueuedUploadFile = {
  id: string;
  file: File;
  status: "queued" | "extracting" | "ready" | "error";
  error?: string;
  documentId?: string;
};

export type UploadBatchProgress = {
  current: number;
  total: number;
};

export type ChatUploadProgress = {
  current: number;
  total: number;
  filename: string;
};

export type ReadyPendingDoc = {
  doc: LedgerDocument;
  draft: Draft;
};

export type KpiStats = {
  inflowCount: number;
  expenseCount: number;
  openCount: number;
  avgExpenseCents: number;
  savingsRate: number | null;
  inflowRatio: number;
  outflowRatio: number;
  flowTotal: number;
};

export type FilteredTxStats = {
  inflowCents: number;
  outflowCents: number;
  openCents: number;
  inflowCount: number;
  outflowCount: number;
  openCount: number;
  netCents: number;
  netSign: "positive" | "negative" | "zero";
  volumeCents: number;
};

export type DocVaultStats = {
  total: number;
  approved: number;
  pending: number;
  rejected: number;
};

export type AnswerTextBlock =
  | { kind: "paragraph"; text: string }
  | { kind: "ul"; items: string[] }
  | { kind: "ol"; items: string[] };

export type DashboardProps = {
  authUser?: AuthUser | null;
  onAuthChange?: (status: AuthStatus) => void;
  onOpenAuth?: (mode: "login" | "signup") => void;
  onOpenLanding?: () => void;
};

/** Where the user is and how the panels are arranged; none of it belongs to an account. */
export type WorkspaceLayout = {
  view: WorkspaceView;
  /** null keeps the default period, the ledger's current month. */
  period: PeriodSelection | null;
  /** Once the user picks a period, saving an entry no longer moves the view to its month. */
  userChangedMonth: boolean;
  sidebarCollapsed: boolean;
  copilotMinimized: boolean;
  analyticsCollapsed: boolean;
  uploadCollapsed: boolean;
  entrySort: EntrySort;
};

export type DashboardWorkspaceProps = DashboardProps & {
  layout: WorkspaceLayout;
  onLayoutChange: Dispatch<SetStateAction<WorkspaceLayout>>;
};

export type CopilotPanelProps = {
  variant: "docked" | "full";
  minimized: boolean;
  month: string;
  monthValid: boolean;
  activePeriodLabel: string;
  rangeLabel: string | null;
  activeCurrency: string;
  fxRates?: Record<string, number>;
  taxonomy?: readonly CategoryMainItem[];
  currentOverview: Overview | null;
  unpaidFormatted: string | null;
  indexedDocsCount: number;
  messages: ChatMessage[];
  latestAssistantId: string | null;
  question: string;
  asking: boolean;
  askError: string;
  chatUploadProgress: ChatUploadProgress | null;
  pendingConfirmCount: number;
  confirmingAll: boolean;
  /** set_budget replaces the saved list, so it waits until that list has loaded. */
  budgetsLoaded: boolean;
  chatFeedRef: RefObject<HTMLDivElement | null>;
  onQuestionChange: (val: string) => void;
  onAskSubmit: (event: FormEvent<HTMLFormElement>) => void;
  onRunPrompt: (prompt: string) => void;
  onChatUploadFiles: (files: File[]) => void;
  onConfirmChatDoc: (msgId: string, docId: string, draft: Draft) => Promise<boolean | void>;
  onRejectChatDoc: (msgId: string, docId: string) => Promise<void>;
  onEditChatDraft: (msgId: string, draft: Draft) => void;
  onConfirmAllChatDocs: () => Promise<void>;
  onApplyChatAction: (
    msgId: string,
    actions: ProposedAction[],
    paidDateOverride?: string,
  ) => Promise<void>;
  onCancelChatAction: (msgId: string) => void;
  onJumpToMonth: (targetMonth: string) => void;
  onOpenSubscriptions?: () => void;
  onOpenSettings?: () => void;
  onNewChat: () => void;
  onMinimize: () => void;
  onOpenFullView: () => void;
  onExitFullView: () => void;
  onPreviewCitation: (documentId: string, filename: string, excerpt: string) => void;
};

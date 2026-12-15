"use client";

import { useEffect, useMemo, useRef, useState, type DragEvent, type FormEvent } from "react";

import {
  getCategoryMeta,
  inferClientCategory,
  resolveTaxonomy,
  type CategoryMainItem,
  type CategoryTaxonomyResponse,
} from "@/lib/categories";
import {
  SUPPORTED_CURRENCY_COUNT,
  convertAmountClientStrict,
  isSupportedCurrency,
} from "../fx-converter";
import {
  api,
  apiDelete,
  apiPatch,
  apiPut,
  buildApprovableDraft,
  entryBaseCents,
  errorMessage,
  exportEntriesCsv,
  fileKindBadge,
  formatLongIsoDate,
  formatRateSuffix,
  getErrorStatus,
  isSubscriptionActionType,
  json,
  localMonth,
  money,
  monthLabel,
  netCash,
  normalizeAmountInput,
  overviewQuery,
  parseChatConfirmationIntent,
  parseFxRates,
  periodBounds,
  toCents,
  todayIso,
  totalUnpaid,
  type Answer,
  type AuthStatus,
  type BudgetList,
  type CategoryBudget,
  type ChatTurn,
  type Draft,
  type FxRatesResponse,
  type LedgerDocument,
  type LedgerEntry,
  type Overview,
  type PeriodSelection,
  type ProposedAction,
  type Subscription,
  type SubscriptionListResponse,
  type WorkspaceMeta,
} from "@/lib/ledger";
import { useToast } from "../toast";
import { useAnimatedPresence } from "../use-animated-presence";
import {
  DESTRUCTIVE_ACTION_TYPES,
  PAGE_SIZE,
  formatActionBatchForHistory,
  isPaidInPeriod,
  matchesCategoryFilter,
  monthPattern,
  syncSummaryEntriesWithMutations,
} from "./helpers";
import type {
  ChatMessage,
  ChatUploadProgress,
  CopilotPanelProps,
  DashboardProps,
  DocStatusFilter,
  DocVaultStats,
  EntryFilter,
  EntrySort,
  FilteredTxStats,
  InspectorOpenOptions,
  InspectorTarget,
  KpiStats,
  QueuedUploadFile,
  ReadyPendingDoc,
  UploadBatchProgress,
  WorkspaceView,
} from "./types";

export function useDashboardState({
  authUser = null,
  onAuthChange,
  onOpenAuth,
  onOpenLanding,
}: DashboardProps = {}) {
  const { toast } = useToast();
  const [period, setPeriod] = useState<PeriodSelection>({ mode: "month", month: "" });
  const [monthInput, setMonthInput] = useState("");
  const [userChangedMonth, setUserChangedMonth] = useState(false);
  const [jumpMonth, setJumpMonth] = useState<string | null>(null);

  const [activeView, setActiveView] = useState<WorkspaceView>("overview");
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [copilotMinimized, setCopilotMinimized] = useState(false);
  const [analyticsCollapsed, setAnalyticsCollapsed] = useState(false);
  const [uploadCollapsed, setUploadCollapsed] = useState(false);

  const [meta, setMeta] = useState<WorkspaceMeta | null>(null);
  const [metaVersion, setMetaVersion] = useState(0);
  const [fxRates, setFxRates] = useState<Record<string, number> | undefined>(undefined);
  const [fxPopoverOpen, setFxPopoverOpen] = useState(false);
  const [fxPopoverAlign, setFxPopoverAlign] = useState<"left" | "right">("left");
  const [mobileAccountOpen, setMobileAccountOpen] = useState(false);
  const [isCompactViewport, setIsCompactViewport] = useState(false);
  const [authBusy, setAuthBusy] = useState(false);

  const [budgets, setBudgets] = useState<CategoryBudget[]>([]);
  const [budgetsVersion, setBudgetsVersion] = useState(0);

  const [subscriptionsData, setSubscriptionsData] = useState<SubscriptionListResponse | null>(null);
  const [subscriptionsLoading, setSubscriptionsLoading] = useState(false);
  const [subscriptionsError, setSubscriptionsError] = useState("");
  const [subscriptionsVersion, setSubscriptionsVersion] = useState(0);

  const [taxonomy, setTaxonomy] = useState<CategoryMainItem[]>(() => resolveTaxonomy(null));
  const [taxonomyIsCustom, setTaxonomyIsCustom] = useState(false);
  const [taxonomyVersion, setTaxonomyVersion] = useState(0);

  const fxPopoverPresence = useAnimatedPresence(fxPopoverOpen, 165);
  const mobileAccountPresence = useAnimatedPresence(mobileAccountOpen, 165);

  const [overviewState, setOverviewState] = useState<{ query: string; data: Overview } | null>(
    null,
  );
  const [overviewError, setOverviewError] = useState("");
  const [overviewErrorStatus, setOverviewErrorStatus] = useState<number | null>(null);
  const [overviewVersion, setOverviewVersion] = useState(0);

  const [documents, setDocuments] = useState<LedgerDocument[] | null>(null);
  const [documentsError, setDocumentsError] = useState("");
  const [documentsErrorStatus, setDocumentsErrorStatus] = useState<number | null>(null);
  const [documentsVersion, setDocumentsVersion] = useState(0);
  const [docStatusFilter, setDocStatusFilter] = useState<DocStatusFilter>("all");
  const [docsVisibleCount, setDocsVisibleCount] = useState(PAGE_SIZE);

  const [queuedFiles, setQueuedFiles] = useState<QueuedUploadFile[]>([]);
  const [dragging, setDragging] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [uploadBatchProgress, setUploadBatchProgress] = useState<UploadBatchProgress | null>(null);
  const [uploadElapsed, setUploadElapsed] = useState(0);
  const [uploadError, setUploadError] = useState("");
  const [uploadMessage, setUploadMessage] = useState("");
  const [approvingAllPending, setApprovingAllPending] = useState(false);

  const [reviewId, setReviewId] = useState<string | null>(null);
  const [reviewing, setReviewing] = useState(false);
  const [reviewError, setReviewError] = useState("");

  const [entryFilter, setEntryFilter] = useState<EntryFilter>("all");
  const [entrySort, setEntrySort] = useState<EntrySort>("newest");
  const [categoryFilter, setCategoryFilter] = useState<string | null>(null);
  const [searchQuery, setSearchQuery] = useState("");
  const [entriesVisibleCount, setEntriesVisibleCount] = useState(PAGE_SIZE);
  const [markingPaidId, setMarkingPaidId] = useState<string | null>(null);
  const [entryActionError, setEntryActionError] = useState("");

  const [question, setQuestion] = useState("");
  const [asking, setAsking] = useState(false);
  const [askError, setAskError] = useState("");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [chatUploadProgress, setChatUploadProgress] = useState<ChatUploadProgress | null>(null);
  const [confirmingAllChat, setConfirmingAllChat] = useState(false);

  const [inspectorTarget, setInspectorTarget] = useState<InspectorTarget | null>(null);
  const [manualDrawerOpen, setManualDrawerOpen] = useState(false);

  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const uploadCardRef = useRef<HTMLElement | null>(null);
  const chatFeedRef = useRef<HTMLDivElement | null>(null);
  const fxPopoverRef = useRef<HTMLDivElement | null>(null);
  const fxTriggerBtnRef = useRef<HTMLButtonElement | null>(null);
  const mobileAccountRef = useRef<HTMLDivElement | null>(null);
  const prevAuthUserIdRef = useRef<string | null>(authUser?.id ?? null);
  const sessionGenRef = useRef(0);
  const chatGenRef = useRef(0);
  const imperativeControllersRef = useRef<Set<AbortController>>(new Set());
  const uploadingRef = useRef(false);
  const reviewingRef = useRef(false);
  const chatUploadingRef = useRef(false);
  const askingRef = useRef(false);
  const inFlightConfirmDocsRef = useRef<Set<string>>(new Set());
  const applyingBatchesRef = useRef<Set<string>>(new Set());

  function abortImperativeRequests() {
    for (const controller of imperativeControllersRef.current) {
      controller.abort();
    }
    imperativeControllersRef.current.clear();
  }

  function registerImperativeController(): AbortController {
    const controller = new AbortController();
    imperativeControllersRef.current.add(controller);
    return controller;
  }

  function releaseImperativeController(controller: AbortController) {
    imperativeControllersRef.current.delete(controller);
  }

  useEffect(() => {
    const currentMonth = localMonth();
    setPeriod({ mode: "month", month: currentMonth });
    setMonthInput(currentMonth);
  }, []);

  useEffect(() => {
    if (typeof window === "undefined" || typeof window.matchMedia !== "function") return;
    const mq = window.matchMedia("(max-width: 1024px)");
    const sync = () => {
      setIsCompactViewport(mq.matches);
      if (!mq.matches) setMobileAccountOpen(false);
    };
    sync();
    mq.addEventListener("change", sync);
    return () => mq.removeEventListener("change", sync);
  }, []);

  useEffect(() => {
    if (!mobileAccountOpen) return;
    function handleKeyDown(event: KeyboardEvent) {
      if (event.defaultPrevented) return;
      if (event.key === "Escape") setMobileAccountOpen(false);
    }
    function handlePointerDown(event: MouseEvent) {
      if (mobileAccountRef.current && !mobileAccountRef.current.contains(event.target as Node)) {
        setMobileAccountOpen(false);
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    document.addEventListener("mousedown", handlePointerDown);
    return () => {
      window.removeEventListener("keydown", handleKeyDown);
      document.removeEventListener("mousedown", handlePointerDown);
    };
  }, [mobileAccountOpen]);

  useEffect(() => {
    const nextId = authUser?.id ?? null;
    if (prevAuthUserIdRef.current !== nextId) {
      prevAuthUserIdRef.current = nextId;
      sessionGenRef.current += 1;
      chatGenRef.current += 1;
      abortImperativeRequests();
      uploadingRef.current = false;
      reviewingRef.current = false;
      chatUploadingRef.current = false;
      askingRef.current = false;
      inFlightConfirmDocsRef.current.clear();
      applyingBatchesRef.current.clear();
      setOverviewState(null);
      setOverviewError("");
      setOverviewErrorStatus(null);
      setDocuments(null);
      setDocumentsError("");
      setDocumentsErrorStatus(null);
      setMeta(null);
      setBudgets([]);
      setSubscriptionsData(null);
      setSubscriptionsError("");
      setTaxonomy(resolveTaxonomy(null));
      setTaxonomyIsCustom(false);
      setQueuedFiles([]);
      setUploading(false);
      setUploadBatchProgress(null);
      setReviewId(null);
      setReviewing(false);
      setReviewError("");
      setInspectorTarget(null);
      setManualDrawerOpen(false);
      setMessages([]);
      setAsking(false);
      setQuestion("");
      setAskError("");
      setChatUploadProgress(null);
      setUploadError("");
      setUploadMessage("");
      setEntryActionError("");
      setJumpMonth(null);
      setCategoryFilter(null);
      setSearchQuery("");
      setEntryFilter("all");
      setDocStatusFilter("all");
      setOverviewVersion((v) => v + 1);
      setDocumentsVersion((v) => v + 1);
      setMetaVersion((v) => v + 1);
      setBudgetsVersion((v) => v + 1);
      setSubscriptionsVersion((v) => v + 1);
      setTaxonomyVersion((v) => v + 1);
    }
  }, [authUser?.id]);

  useEffect(() => {
    if (!fxPopoverOpen) return;
    function updatePopoverAlign() {
      const root = fxPopoverRef.current;
      if (!root || window.innerWidth <= 1024) return;
      const rect = root.getBoundingClientRect();
      const popoverW = Math.min(356, window.innerWidth - 28);
      // Prefer opening rightward into the workspace so it never overlaps the left sidebar
      const fitsRight = rect.left + popoverW <= window.innerWidth - 16;
      const fitsLeft = rect.right - popoverW >= 256;
      if (fitsRight) {
        setFxPopoverAlign("left");
      } else if (fitsLeft) {
        setFxPopoverAlign("right");
      } else {
        setFxPopoverAlign("left");
      }
    }
    updatePopoverAlign();
    function handleKeyDown(event: KeyboardEvent) {
      if (event.defaultPrevented) return;
      if (event.key === "Escape") {
        setFxPopoverOpen(false);
        fxTriggerBtnRef.current?.focus();
      }
    }
    function handlePointerDown(event: MouseEvent) {
      if (fxPopoverRef.current && !fxPopoverRef.current.contains(event.target as Node)) {
        setFxPopoverOpen(false);
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    window.addEventListener("resize", updatePopoverAlign);
    document.addEventListener("mousedown", handlePointerDown);
    return () => {
      window.removeEventListener("keydown", handleKeyDown);
      window.removeEventListener("resize", updatePopoverAlign);
      document.removeEventListener("mousedown", handlePointerDown);
    };
  }, [fxPopoverOpen]);

  useEffect(() => {
    if (!uploading) {
      setUploadElapsed(0);
      return;
    }
    const timer = setInterval(() => setUploadElapsed((sec) => sec + 1), 1000);
    return () => clearInterval(timer);
  }, [uploading]);

  useEffect(() => {
    const controller = new AbortController();
    api<WorkspaceMeta>("/meta", { signal: controller.signal })
      .then((data) => {
        if (!controller.signal.aborted) setMeta(data);
      })
      .catch(() => {});
    api<FxRatesResponse>("/fx", { signal: controller.signal })
      .then((data) => {
        if (!controller.signal.aborted) {
          const parsed = parseFxRates(data);
          if (parsed) setFxRates(parsed);
        }
      })
      .catch(() => {});
    return () => controller.abort();
  }, [metaVersion]);

  useEffect(() => {
    const controller = new AbortController();
    api<BudgetList>("/budgets", { signal: controller.signal })
      .then((data) => {
        if (!controller.signal.aborted) setBudgets(data.budgets);
      })
      .catch(() => {});
    return () => controller.abort();
  }, [budgetsVersion]);

  useEffect(() => {
    const controller = new AbortController();
    setSubscriptionsLoading(true);
    setSubscriptionsError("");
    api<SubscriptionListResponse>("/subscriptions", { signal: controller.signal })
      .then((data) => {
        if (!controller.signal.aborted) {
          setSubscriptionsData(data);
          setSubscriptionsLoading(false);
        }
      })
      .catch((error) => {
        if (!controller.signal.aborted) {
          setSubscriptionsError(errorMessage(error));
          setSubscriptionsLoading(false);
        }
      });
    return () => controller.abort();
  }, [subscriptionsVersion]);

  useEffect(() => {
    const controller = new AbortController();
    api<CategoryTaxonomyResponse>("/categories", { signal: controller.signal })
      .then((resp) => {
        if (!controller.signal.aborted) {
          setTaxonomy(resolveTaxonomy(resp.categories));
          setTaxonomyIsCustom(Boolean(resp.is_custom));
        }
      })
      .catch(() => {});
    return () => controller.abort();
  }, [authUser?.id, taxonomyVersion]);

  const month =
    period.mode === "month"
      ? period.month
      : period.mode === "months"
        ? period.endMonth
        : period.endDate.slice(0, 7);

  const bounds = useMemo(() => (month ? periodBounds(period) : null), [period, month]);
  const activeQuery = useMemo(() => (month ? overviewQuery(period) : ""), [period, month]);

  useEffect(() => {
    setEntriesVisibleCount(PAGE_SIZE);
  }, [activeQuery, entryFilter, categoryFilter, searchQuery, entrySort]);

  useEffect(() => {
    setDocsVisibleCount(PAGE_SIZE);
  }, [docStatusFilter]);

  useEffect(() => {
    if (!activeQuery) return;
    const controller = new AbortController();
    setOverviewError("");
    setOverviewErrorStatus(null);
    api<Overview>(activeQuery, { signal: controller.signal })
      .then((data) => {
        if (!controller.signal.aborted) setOverviewState({ query: activeQuery, data });
      })
      .catch((error) => {
        if (!controller.signal.aborted) {
          setOverviewError(errorMessage(error));
          setOverviewErrorStatus(getErrorStatus(error));
        }
      });
    return () => controller.abort();
  }, [activeQuery, overviewVersion]);

  useEffect(() => {
    const controller = new AbortController();
    setDocumentsError("");
    setDocumentsErrorStatus(null);
    api<{ documents: LedgerDocument[] }>("/documents", { signal: controller.signal })
      .then((data) => {
        if (!controller.signal.aborted) setDocuments(data.documents);
      })
      .catch((error) => {
        if (!controller.signal.aborted) {
          setDocumentsError(errorMessage(error));
          setDocumentsErrorStatus(getErrorStatus(error));
        }
      });
    return () => controller.abort();
  }, [documentsVersion]);

  useEffect(() => {
    if (chatFeedRef.current) {
      if (messages.length === 0 && !asking && !chatUploadProgress) {
        chatFeedRef.current.scrollTop = 0;
      } else {
        chatFeedRef.current.scrollTop = chatFeedRef.current.scrollHeight;
      }
    }
  }, [messages, asking, chatUploadProgress, activeView, copilotMinimized]);

  useEffect(() => {
    window.scrollTo({ top: 0, behavior: "instant" as ScrollBehavior });
  }, []);

  function refreshAll() {
    setOverviewVersion((v) => v + 1);
    setDocumentsVersion((v) => v + 1);
    setMetaVersion((v) => v + 1);
    setBudgetsVersion((v) => v + 1);
    setSubscriptionsVersion((v) => v + 1);
    setTaxonomyVersion((v) => v + 1);
  }

  async function saveCategoryTaxonomy(nextCategories: CategoryMainItem[]) {
    const resp = await apiPut<CategoryTaxonomyResponse>("/categories", {
      categories: nextCategories,
    });
    setTaxonomy(resolveTaxonomy(resp.categories));
    setTaxonomyIsCustom(Boolean(resp.is_custom));
  }

  async function resetCategoryTaxonomy() {
    const resp = await apiDelete<CategoryTaxonomyResponse>("/categories");
    setTaxonomy(resolveTaxonomy(resp.categories));
    setTaxonomyIsCustom(Boolean(resp.is_custom));
  }

  function navigateTo(view: WorkspaceView) {
    setActiveView(view);
    if (view === "copilot") {
      setCopilotMinimized(false);
    }
    window.scrollTo({ top: 0, behavior: "instant" as ScrollBehavior });
  }

  function openSettingsView() {
    setManualDrawerOpen(false);
    setInspectorTarget(null);
    setMobileAccountOpen(false);
    setFxPopoverOpen(false);
    navigateTo("settings");
  }

  async function handleLogout() {
    if (authBusy) return;
    setAuthBusy(true);
    try {
      const response = await fetch("/api/auth/logout", {
        method: "POST",
        credentials: "same-origin",
      });
      if (!response.ok) {
        const body = await response.json().catch(() => null);
        const detail =
          typeof body?.detail === "string"
            ? body.detail
            : `Could not sign out (${response.status}).`;
        toast({
          tone: "warning",
          title: "Sign out failed",
          description: detail,
        });
        return;
      }
      toast({
        tone: "info",
        title: "Signed out",
        description: "Returned to the welcome screen.",
      });
      if (onAuthChange) {
        onAuthChange({
          authenticated: false,
          auto_demo: false,
          user: null,
        });
      }
      if (onOpenLanding) {
        onOpenLanding();
      }
    } catch (error) {
      toast({
        tone: "warning",
        title: "Sign out failed",
        description: errorMessage(error),
      });
    } finally {
      setAuthBusy(false);
    }
  }

  async function handleSwitchToDemo() {
    if (authBusy) return;
    setAuthBusy(true);
    try {
      const response = await fetch("/api/auth/guest", {
        method: "POST",
        credentials: "same-origin",
      });
      if (!response.ok) {
        const body = await response.json().catch(() => null);
        const detail =
          typeof body?.detail === "string"
            ? body.detail
            : `Could not switch to Guest Demo (${response.status}).`;
        toast({
          tone: "warning",
          title: "Could not switch workspace",
          description: detail,
        });
        return;
      }
      const nextStatus = (await response.json()) as AuthStatus;
      const sameUser = (nextStatus.user?.id ?? null) === (authUser?.id ?? null);
      onAuthChange?.(nextStatus);
      if (sameUser || !onAuthChange) {
        refreshAll();
      }
      toast({
        tone: "info",
        title: "Guest Demo ready",
        description: "Switched to the 2026 sample workspace.",
      });
    } catch (error) {
      toast({
        tone: "warning",
        title: "Could not switch workspace",
        description: errorMessage(error),
      });
    } finally {
      setAuthBusy(false);
    }
  }

  function selectMonth(nextMonth: string) {
    setUserChangedMonth(true);
    setJumpMonth(null);
    setCategoryFilter(null);
    setMonthInput(nextMonth);
    if (monthPattern.test(nextMonth)) {
      setPeriod({ mode: "month", month: nextMonth });
    }
  }

  function changePeriod(nextPeriod: PeriodSelection) {
    setUserChangedMonth(true);
    setJumpMonth(null);
    setCategoryFilter(null);
    setPeriod(nextPeriod);
    const nextMonth =
      nextPeriod.mode === "month"
        ? nextPeriod.month
        : nextPeriod.mode === "months"
          ? nextPeriod.endMonth
          : nextPeriod.endDate.slice(0, 7);
    setMonthInput(nextMonth);
  }

  function triggerQuickUpload() {
    if (activeView !== "overview" && activeView !== "documents") {
      setActiveView("documents");
      setTimeout(() => {
        fileInputRef.current?.click();
      }, 60);
      return;
    }
    if (activeView === "overview" && uploadCollapsed) {
      setUploadCollapsed(false);
    }
    uploadCardRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    fileInputRef.current?.click();
  }

  function storeDocument(document: LedgerDocument) {
    setDocuments((current) => {
      if (!current) return [document];
      if (current.some((existing) => existing.id === document.id)) {
        return current.map((existing) => (existing.id === document.id ? document : existing));
      }
      return [document, ...current];
    });
  }

  function queueInputFiles(files: File[]) {
    if (files.length === 0) {
      setQueuedFiles([]);
      return;
    }
    const items: QueuedUploadFile[] = files.map((file, idx) => ({
      id: "qf-" + Date.now() + "-" + idx + "-" + Math.random().toString(36).slice(2, 6),
      file,
      status: "queued",
    }));
    setQueuedFiles(items);
    setUploadError("");
  }

  function removeQueuedFile(id: string) {
    setQueuedFiles((prev) => {
      const next = prev.filter((item) => item.id !== id);
      if (fileInputRef.current && typeof DataTransfer !== "undefined") {
        const transfer = new DataTransfer();
        for (const item of next) transfer.items.add(item.file);
        fileInputRef.current.files = transfer.files;
      }
      return next;
    });
  }

  function handleDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setDragging(false);
    const dropped = Array.from(event.dataTransfer.files ?? []);
    if (dropped.length === 0) return;
    if (fileInputRef.current && typeof DataTransfer !== "undefined") {
      const transfer = new DataTransfer();
      for (const file of dropped) transfer.items.add(file);
      fileInputRef.current.files = transfer.files;
    }
    queueInputFiles(dropped);
  }

  const monthValid = monthPattern.test(monthInput);
  const currentOverview = overviewState?.query === activeQuery ? overviewState.data : null;
  const activeCurrency = currentOverview?.currency ?? meta?.currency ?? "USD";
  const activeEndDate = bounds?.endDate ?? currentOverview?.end_date ?? "";
  const activeStartDate = bounds?.startDate ?? currentOverview?.start_date ?? "";
  const activePeriodLabel =
    bounds?.label ?? currentOverview?.range_label ?? (month ? monthLabel(month) : "");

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

  const pendingChatConfirmCount = useMemo(
    () => messages.filter((m) => m.confirmation?.status === "pending").length,
    [messages],
  );

  const filteredDocuments = useMemo(() => {
    const list = documents ?? [];
    if (docStatusFilter === "all") return list;
    return list.filter((doc) => doc.status === docStatusFilter);
  }, [documents, docStatusFilter]);

  const visibleDocuments = useMemo(
    () => filteredDocuments.slice(0, docsVisibleCount),
    [filteredDocuments, docsVisibleCount],
  );

  const recordedMonths = useMemo(() => {
    const set = new Set<string>(meta?.recorded_months ?? []);
    for (const doc of documents ?? []) {
      if (doc.status === "approved" && doc.draft) {
        const m = (doc.draft.paid_on ?? doc.draft.issued_on)?.slice(0, 7) ?? "";
        if (monthPattern.test(m)) set.add(m);
      }
    }
    return Array.from(set).sort().reverse();
  }, [meta, documents]);

  const availableCategories = useMemo(() => {
    const set = new Set<string>();
    for (const entry of currentOverview?.entries ?? []) {
      const key = (
        entry.category?.trim() || (entry.direction === "income" ? "revenue" : "services")
      ).toLowerCase();
      set.add(key);
    }
    return Array.from(set).sort();
  }, [currentOverview]);

  const filteredEntries = useMemo(() => {
    const list = currentOverview?.entries ?? [];
    const q = searchQuery.trim().toLowerCase();

    const filtered = list.filter((entry) => {
      const paid = isPaidInPeriod(entry, activeEndDate, month);
      if (entryFilter === "expense" && entry.direction !== "expense") return false;
      if (entryFilter === "income" && entry.direction !== "income") return false;
      if (entryFilter === "pending" && paid) return false;
      if (entryFilter === "recurring" && !entry.subscription_id && !entry.is_recurring) {
        return false;
      }
      if (categoryFilter && !matchesCategoryFilter(entry, categoryFilter, taxonomy)) {
        return false;
      }
      if (q) {
        const catMeta = getCategoryMeta(entry.category, entry.direction, taxonomy);
        const haystack = [
          entry.counterparty,
          entry.description,
          entry.category,
          catMeta.label,
          catMeta.mainLabel,
          entry.reference,
        ]
          .filter(Boolean)
          .join(" ")
          .toLowerCase();
        if (!haystack.includes(q)) return false;
      }
      return true;
    });

    const sorted = [...filtered];
    if (entrySort === "highest") {
      sorted.sort((a, b) => entryBaseCents(b) - entryBaseCents(a));
    } else if (entrySort === "counterparty") {
      sorted.sort((a, b) =>
        (a.counterparty ?? a.description ?? "").localeCompare(
          b.counterparty ?? b.description ?? "",
          undefined,
          { sensitivity: "base" },
        ),
      );
    } else {
      sorted.sort((a, b) => {
        const da = (isPaidInPeriod(a, activeEndDate, month) ? a.paid_on : a.issued_on) ?? "";
        const db = (isPaidInPeriod(b, activeEndDate, month) ? b.paid_on : b.issued_on) ?? "";
        return db.localeCompare(da);
      });
    }
    return sorted;
  }, [
    currentOverview,
    activeEndDate,
    month,
    entryFilter,
    categoryFilter,
    searchQuery,
    entrySort,
    taxonomy,
  ]);

  const visibleEntries = useMemo(
    () => filteredEntries.slice(0, entriesVisibleCount),
    [filteredEntries, entriesVisibleCount],
  );

  const filteredTxStats = useMemo<FilteredTxStats>(() => {
    let inflowCents = 0;
    let outflowCents = 0;
    let openCents = 0;
    let inflowCount = 0;
    let outflowCount = 0;
    let openCount = 0;
    for (const entry of filteredEntries) {
      const cents = Math.max(0, entryBaseCents(entry));
      const paid = isPaidInPeriod(entry, activeEndDate, month);
      if (!paid) {
        openCents += cents;
        openCount += 1;
      } else if (entry.direction === "income") {
        inflowCents += cents;
        inflowCount += 1;
      } else {
        outflowCents += cents;
        outflowCount += 1;
      }
    }
    const netCents = inflowCents - outflowCents;
    const netSign: "positive" | "negative" | "zero" =
      netCents > 0 ? "positive" : netCents < 0 ? "negative" : "zero";
    return {
      inflowCents,
      outflowCents,
      openCents,
      inflowCount,
      outflowCount,
      openCount,
      netCents,
      netSign,
      volumeCents: inflowCents + outflowCents + openCents,
    };
  }, [filteredEntries, activeEndDate, month]);

  const docVaultStats = useMemo<DocVaultStats>(() => {
    const list = documents ?? [];
    let approved = 0;
    let pending = 0;
    let rejected = 0;
    for (const doc of list) {
      if (doc.status === "approved") approved += 1;
      else if (doc.status === "pending") pending += 1;
      else rejected += 1;
    }
    return {
      total: list.length,
      approved,
      pending,
      rejected,
    };
  }, [documents]);

  const recentEntries = useMemo(() => {
    const list = currentOverview?.entries ?? [];
    const byCategory = categoryFilter
      ? list.filter((entry) => matchesCategoryFilter(entry, categoryFilter, taxonomy))
      : list;
    return [...byCategory]
      .sort((a, b) => {
        const da = (isPaidInPeriod(a, activeEndDate, month) ? a.paid_on : a.issued_on) ?? "";
        const db = (isPaidInPeriod(b, activeEndDate, month) ? b.paid_on : b.issued_on) ?? "";
        return db.localeCompare(da);
      })
      .slice(0, 5);
  }, [currentOverview, activeEndDate, month, categoryFilter, taxonomy]);

  const kpiStats = useMemo<KpiStats | null>(() => {
    if (!currentOverview) return null;
    let inflowCount = 0;
    let expenseCount = 0;
    let expenseCentsSum = 0;
    let openCount = 0;
    for (const entry of currentOverview.entries) {
      const paid = isPaidInPeriod(entry, activeEndDate, month);
      if (!paid) {
        openCount += 1;
      } else if (entry.direction === "income") {
        inflowCount += 1;
      } else {
        expenseCount += 1;
        expenseCentsSum += Math.max(0, entryBaseCents(entry));
      }
    }
    const incomeCents = Math.max(0, toCents(currentOverview.income));
    const expenseCents = Math.max(0, toCents(currentOverview.expenses));
    const flowTotal = incomeCents + expenseCents;
    const inflowRatio = flowTotal > 0 ? Math.round((incomeCents / flowTotal) * 100) : 0;
    const outflowRatio = flowTotal > 0 ? 100 - inflowRatio : 0;
    const avgExpenseCents = expenseCount > 0 ? Math.round(expenseCentsSum / expenseCount) : 0;
    const savingsRate =
      incomeCents > 0 ? Math.round(((incomeCents - expenseCents) / incomeCents) * 100) : null;
    return {
      inflowCount,
      expenseCount,
      openCount,
      avgExpenseCents,
      savingsRate,
      inflowRatio,
      outflowRatio,
      flowTotal,
    };
  }, [currentOverview, activeEndDate, month]);

  const net = currentOverview
    ? netCash(currentOverview.income, currentOverview.expenses, currentOverview.currency)
    : null;
  const unpaid = currentOverview
    ? totalUnpaid(currentOverview.open_income, currentOverview.open_expenses, currentOverview.currency)
    : null;

  const latestAssistantId = useMemo(() => {
    for (let i = messages.length - 1; i >= 0; i -= 1) {
      if (messages[i].role === "assistant") return messages[i].id;
    }
    return null;
  }, [messages]);

  async function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (uploadingRef.current || uploading) return;
    const form = event.currentTarget;
    setUploadError("");
    setUploadMessage("");
    setJumpMonth(null);

    let items: QueuedUploadFile[] = queuedFiles.filter(
      (q) => q.status === "queued" || q.status === "error",
    );
    if (items.length === 0) {
      const inputFiles = Array.from(fileInputRef.current?.files ?? []);
      if (inputFiles.length > 0) {
        items = inputFiles.map((file, idx) => ({
          id: "qf-" + Date.now() + "-" + idx,
          file,
          status: "queued" as const,
        }));
        setQueuedFiles(items);
      }
    }

    if (items.length === 0) {
      setUploadError("Choose a non-empty file to upload.");
      return;
    }

    const emptyFile = items.find((item) => !item.file.size);
    if (emptyFile) {
      setUploadError(`"${emptyFile.file.name}" is empty. Choose a file with content.`);
      return;
    }
    const oversized = items.find((item) => item.file.size > 8 * 1024 * 1024);
    if (oversized) {
      setUploadError(`"${oversized.file.name}" exceeds 8 MB. Choose documents up to 8 MB.`);
      return;
    }

    const startSessionGen = sessionGenRef.current;
    const controller = registerImperativeController();
    uploadingRef.current = true;
    setUploading(true);

    // Single-file fast path (100% Playwright compatible)
    if (items.length === 1) {
      const item = items[0];
      const body = new FormData();
      body.append("file", item.file);
      try {
        const document = await api<LedgerDocument>("/documents", {
          method: "POST",
          body,
          signal: controller.signal,
        });
        if (sessionGenRef.current !== startSessionGen) return;
        storeDocument(document);
        setDocumentsVersion((version) => version + 1);
        setMetaVersion((version) => version + 1);
        setReviewError("");
        setReviewId(document.id);
        setUploadMessage("Draft ready for review.");
        toast({
          tone: "success",
          title: "Receipt parsed",
          description: `${document.filename} is ready to review.`,
        });
        setQueuedFiles([]);
        form.reset();
      } catch (error) {
        if (sessionGenRef.current !== startSessionGen || controller.signal.aborted) return;
        const errText = errorMessage(error);
        setUploadError(errText);
        toast({ tone: "warning", title: "Upload failed", description: errText });
      } finally {
        releaseImperativeController(controller);
        if (sessionGenRef.current === startSessionGen) {
          uploadingRef.current = false;
          setUploading(false);
        }
      }
      return;
    }

    // Multi-file sequential batch path with live queue progress
    let firstDocId: string | null = null;
    let succeededCount = 0;
    let failedCount = 0;
    let firstErrorText = "";
    const failedItems: QueuedUploadFile[] = [];

    try {
      for (let idx = 0; idx < items.length; idx += 1) {
        if (sessionGenRef.current !== startSessionGen || controller.signal.aborted) return;
        const item = items[idx];
        setUploadBatchProgress({ current: idx + 1, total: items.length });
        setQueuedFiles((prev) =>
          prev.map((q) =>
            q.id === item.id ? { ...q, status: "extracting", error: undefined } : q,
          ),
        );

        const body = new FormData();
        body.append("file", item.file);
        try {
          const document = await api<LedgerDocument>("/documents", {
            method: "POST",
            body,
            signal: controller.signal,
          });
          if (sessionGenRef.current !== startSessionGen) return;
          storeDocument(document);
          succeededCount += 1;
          if (!firstDocId) firstDocId = document.id;
          setQueuedFiles((prev) =>
            prev.map((q) =>
              q.id === item.id ? { ...q, status: "ready", documentId: document.id } : q,
            ),
          );
        } catch (error) {
          if (sessionGenRef.current !== startSessionGen || controller.signal.aborted) return;
          failedCount += 1;
          const errText = errorMessage(error);
          if (!firstErrorText) firstErrorText = errText;
          failedItems.push({ ...item, status: "error", error: errText });
          setQueuedFiles((prev) =>
            prev.map((q) => (q.id === item.id ? { ...q, status: "error", error: errText } : q)),
          );
          const status = getErrorStatus(error);
          if (status === 401 || status === 429) {
            const remaining = items.slice(idx + 1);
            for (const rem of remaining) {
              failedCount += 1;
              failedItems.push({ ...rem, status: "error", error: errText });
            }
            if (remaining.length > 0) {
              const remainingIds = new Set(remaining.map((r) => r.id));
              setQueuedFiles((prev) =>
                prev.map((q) =>
                  remainingIds.has(q.id) ? { ...q, status: "error", error: errText } : q,
                ),
              );
            }
            break;
          }
        }
      }

      if (sessionGenRef.current !== startSessionGen) return;

      if (succeededCount > 0) {
        setDocumentsVersion((version) => version + 1);
        setMetaVersion((version) => version + 1);
        setReviewError("");
        if (firstDocId) setReviewId(firstDocId);
        const batchMsg =
          failedCount > 0
            ? `${succeededCount} ${succeededCount === 1 ? "draft" : "drafts"} ready for review (${failedCount} failed).`
            : `${succeededCount} drafts ready for review.`;
        setUploadMessage(batchMsg);
        toast({
          tone: failedCount > 0 ? "warning" : "success",
          title: failedCount > 0 ? "Upload completed with issues" : "Drafts ready for review",
          description:
            failedCount > 0 && firstErrorText ? `${batchMsg} ${firstErrorText}` : batchMsg,
        });
      }
      if (failedCount === 0) {
        setQueuedFiles([]);
        form.reset();
      } else {
        setQueuedFiles(failedItems);
        const summaryErr = firstErrorText || "Could not extract the failed files.";
        setUploadError(
          succeededCount === 0
            ? summaryErr
            : `${failedCount} ${failedCount === 1 ? "file" : "files"} failed: ${summaryErr}`,
        );
        if (succeededCount === 0) {
          toast({
            tone: "warning",
            title: "Upload failed",
            description: summaryErr,
          });
        }
      }
    } finally {
      releaseImperativeController(controller);
      if (sessionGenRef.current === startSessionGen) {
        uploadingRef.current = false;
        setUploadBatchProgress(null);
        setUploading(false);
      }
    }
  }

  async function review(id: string, decision: "approve" | "reject", draft: Draft | null) {
    if (reviewingRef.current || reviewing) return;
    const startSessionGen = sessionGenRef.current;
    reviewingRef.current = true;
    setReviewing(true);
    setReviewError("");
    setUploadMessage("");
    setJumpMonth(null);
    try {
      const document = await api<LedgerDocument>(
        "/documents/" + encodeURIComponent(id) + "/review",
        json({ decision, draft }),
      );
      if (sessionGenRef.current !== startSessionGen) return;
      storeDocument(document);
      setReviewId(null);
      refreshAll();

      // Keep any matching in-chat confirmation card synced
      const entryMonth = (draft?.paid_on ?? draft?.issued_on)?.slice(0, 7) ?? null;
      setMessages((prev) =>
        prev.map((msg) =>
          msg.confirmation && msg.confirmation.document.id === id
            ? {
                ...msg,
                confirmation: {
                  ...msg.confirmation,
                  document,
                  status: decision === "approve" ? "approved" : "rejected",
                  error: undefined,
                  savedMonth: decision === "approve" ? entryMonth : null,
                },
              }
            : msg,
        ),
      );

      if (
        decision === "approve" &&
        entryMonth &&
        monthPattern.test(entryMonth) &&
        entryMonth !== month
      ) {
        const cpLabel = draft?.counterparty || document.filename;
        const amtLabel = money(draft?.amount ?? null, draft?.currency ?? activeCurrency);
        if (!userChangedMonth && (!currentOverview || currentOverview.entries.length === 0)) {
          setPeriod({ mode: "month", month: entryMonth });
          setMonthInput(entryMonth);
          setUploadMessage("Entry saved. Now viewing " + monthLabel(entryMonth) + ".");
          toast({
            tone: "success",
            title: "Saved to ledger",
            description: `${cpLabel} (${amtLabel}) · ${monthLabel(entryMonth)}`,
          });
        } else {
          setJumpMonth(entryMonth);
          setUploadMessage("Entry saved to " + monthLabel(entryMonth) + ".");
          toast({
            tone: "success",
            title: "Saved to ledger",
            description: `${cpLabel} (${amtLabel}) in ${monthLabel(entryMonth)}.`,
            action: {
              label: `View ${monthLabel(entryMonth)}`,
              onClick: () => selectMonth(entryMonth),
            },
          });
        }
      } else if (decision === "approve") {
        setUploadMessage("Entry saved to the ledger.");
        const cpLabel = draft?.counterparty || document.filename;
        const amtLabel = money(draft?.amount ?? null, draft?.currency ?? activeCurrency);
        toast({
          tone: "success",
          title: "Saved to ledger",
          description: `${cpLabel} · ${amtLabel}`,
        });
      } else {
        setUploadMessage("Draft rejected.");
        toast({
          tone: "info",
          title: "Draft rejected",
          description: `Discarded ${document.filename} from review.`,
        });
      }
    } catch (error) {
      if (sessionGenRef.current !== startSessionGen) return;
      const errText = errorMessage(error);
      setReviewError(errText);
      toast({ tone: "warning", title: "Review failed", description: errText });
    } finally {
      if (sessionGenRef.current === startSessionGen) {
        reviewingRef.current = false;
        setReviewing(false);
      }
    }
  }

  async function approveAllReadyPending() {
    if (approvingAllPending || readyPendingDocs.length === 0) return;
    setApprovingAllPending(true);
    setUploadError("");
    setUploadMessage("");
    let approvedCount = 0;
    let firstError = "";

    try {
      for (const item of readyPendingDocs) {
        try {
          const updated = await api<LedgerDocument>(
            "/documents/" + encodeURIComponent(item.doc.id) + "/review",
            json({ decision: "approve", draft: item.draft }),
          );
          storeDocument(updated);
          approvedCount += 1;
          const savedMonth = (item.draft.paid_on ?? item.draft.issued_on)?.slice(0, 7) ?? null;
          setMessages((prev) =>
            prev.map((msg) =>
              msg.confirmation && msg.confirmation.document.id === item.doc.id
                ? {
                    ...msg,
                    confirmation: {
                      ...msg.confirmation,
                      document: updated,
                      status: "approved",
                      error: undefined,
                      savedMonth,
                    },
                  }
                : msg,
            ),
          );
        } catch (error) {
          if (!firstError) firstError = errorMessage(error);
        }
      }

      if (approvedCount > 0) {
        setReviewId(null);
        refreshAll();
        const msg = `Approved ${approvedCount} ${approvedCount === 1 ? "draft" : "drafts"} and saved to the ledger.`;
        setUploadMessage(msg);
        toast({
          tone: "success",
          title: `Saved ${approvedCount} ${approvedCount === 1 ? "draft" : "drafts"}`,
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
  }

  async function handleChatUploadFiles(rawFiles: File[]) {
    if (chatUploadingRef.current || Boolean(chatUploadProgress)) return;
    setAskError("");
    const validFiles: File[] = [];
    for (const file of rawFiles) {
      if (!file.size) {
        setAskError(`"${file.name}" is empty and was skipped.`);
        continue;
      }
      if (file.size > 8 * 1024 * 1024) {
        setAskError(`"${file.name}" exceeds 8 MB and was skipped.`);
        continue;
      }
      validFiles.push(file);
    }
    if (validFiles.length === 0) return;

    const startSessionGen = sessionGenRef.current;
    const startChatGen = chatGenRef.current;
    const controller = registerImperativeController();
    chatUploadingRef.current = true;

    const userMsg: ChatMessage = {
      id: "u-" + Date.now() + "-" + Math.random().toString(36).slice(2, 7),
      role: "user",
      content: validFiles.length === 1 ? "Uploaded 1 file" : `Uploaded ${validFiles.length} files`,
      attachments: validFiles.map((file) => ({
        name: file.name,
        size: file.size,
        kind: fileKindBadge(file.name),
      })),
    };
    setMessages((prev) => [...prev, userMsg]);

    try {
      for (let idx = 0; idx < validFiles.length; idx += 1) {
        if (
          sessionGenRef.current !== startSessionGen ||
          chatGenRef.current !== startChatGen ||
          controller.signal.aborted
        ) {
          return;
        }
        const file = validFiles[idx];
        setChatUploadProgress({
          current: idx + 1,
          total: validFiles.length,
          filename: file.name,
        });

        const body = new FormData();
        body.append("file", file);

        try {
          const doc = await api<LedgerDocument>("/documents", {
            method: "POST",
            body,
            signal: controller.signal,
          });
          if (sessionGenRef.current !== startSessionGen) return;
          storeDocument(doc);
          setDocumentsVersion((v) => v + 1);
          setMetaVersion((v) => v + 1);
          if (chatGenRef.current !== startChatGen) return;

          const draft = doc.draft;
          const inferredCat = !draft?.category
            ? inferClientCategory(
                draft?.counterparty ?? "",
                draft?.description ?? "",
                draft?.direction ?? "",
              )
            : null;
          const catMeta = getCategoryMeta(
            draft?.category ??
              inferredCat ??
              (draft?.direction === "income" ? "revenue" : "services"),
            draft?.direction,
            taxonomy,
          );
          const cpLabel = draft?.counterparty?.trim() || draft?.description?.trim() || doc.filename;
          const amtLabel = draft?.amount
            ? money(draft.amount, draft.currency ?? activeCurrency)
            : "amount needs review";
          const statusDate =
            draft?.status === "paid"
              ? `Paid ${draft.paid_on ?? draft.issued_on ?? "date pending"}`
              : `Open · ${draft?.issued_on ?? "date pending"}`;

          const summaryText = `Read **${doc.filename}**: **${cpLabel}** (${amtLabel}, ${catMeta.label}, ${statusDate}). Save this to your ledger?`;

          const confirmMsg: ChatMessage = {
            id: "c-" + Date.now() + "-" + idx + "-" + Math.random().toString(36).slice(2, 6),
            role: "assistant",
            content: summaryText,
            confirmation: {
              document: doc,
              status: "pending",
            },
          };
          setMessages((prev) => [...prev, confirmMsg]);
        } catch (error) {
          if (
            sessionGenRef.current !== startSessionGen ||
            chatGenRef.current !== startChatGen ||
            controller.signal.aborted
          ) {
            return;
          }
          const errText = errorMessage(error);
          const errMsg: ChatMessage = {
            id: "e-" + Date.now() + "-" + idx + "-" + Math.random().toString(36).slice(2, 6),
            role: "assistant",
            content: `Could not read **${file.name}**: ${errText}`,
          };
          setMessages((prev) => [...prev, errMsg]);
          const status = getErrorStatus(error);
          if (status === 401 || status === 429) {
            break;
          }
        }
      }
    } finally {
      releaseImperativeController(controller);
      if (sessionGenRef.current === startSessionGen) {
        chatUploadingRef.current = false;
        setChatUploadProgress(null);
      }
    }
  }

  function handleEditChatDraft(msgId: string, nextDraft: Draft) {
    setMessages((prev) =>
      prev.map((m) =>
        m.id === msgId && m.confirmation
          ? {
              ...m,
              confirmation: {
                ...m.confirmation,
                error: undefined,
                document: {
                  ...m.confirmation.document,
                  draft: nextDraft,
                },
              },
            }
          : m,
      ),
    );
  }

  async function confirmChatDoc(
    msgId: string,
    docId: string,
    draft: Draft,
    quiet = false,
  ): Promise<boolean> {
    if (inFlightConfirmDocsRef.current.has(msgId)) return false;
    const startSessionGen = sessionGenRef.current;
    const startChatGen = chatGenRef.current;
    inFlightConfirmDocsRef.current.add(msgId);
    setMessages((prev) =>
      prev.map((m) =>
        m.id === msgId && m.confirmation
          ? { ...m, confirmation: { ...m.confirmation, status: "saving", error: undefined } }
          : m,
      ),
    );
    try {
      const updated = await api<LedgerDocument>(
        "/documents/" + encodeURIComponent(docId) + "/review",
        json({ decision: "approve", draft }),
      );
      if (sessionGenRef.current !== startSessionGen) return false;
      storeDocument(updated);
      if (reviewId === docId) setReviewId(null);
      refreshAll();

      const savedMonth = (draft.paid_on ?? draft.issued_on)?.slice(0, 7) ?? null;
      const cpLabel = draft.counterparty || updated.filename;
      const amtLabel = money(draft.amount, draft.currency ?? activeCurrency);
      const periodText =
        savedMonth && monthPattern.test(savedMonth) ? monthLabel(savedMonth) : "your ledger";
      if (!quiet) {
        toast({
          tone: "success",
          title: "Saved to ledger",
          description: `${cpLabel} (${amtLabel}) · ${periodText}`,
          action:
            savedMonth && monthPattern.test(savedMonth) && savedMonth !== month
              ? {
                  label: `View ${monthLabel(savedMonth)}`,
                  onClick: () => {
                    selectMonth(savedMonth);
                    navigateTo("transactions");
                  },
                }
              : undefined,
        });
      }
      if (chatGenRef.current === startChatGen) {
        setMessages((prev) => {
          const updatedList = prev.map((m) =>
            m.id === msgId && m.confirmation
              ? {
                  ...m,
                  confirmation: {
                    ...m.confirmation,
                    document: updated,
                    status: "approved" as const,
                    error: undefined,
                    savedMonth,
                  },
                }
              : m,
          );
          if (quiet) return updatedList;
          return [
            ...updatedList,
            {
              id: "a-" + Date.now() + "-" + Math.random().toString(36).slice(2, 7),
              role: "assistant",
              content: `Saved **${cpLabel}** (${amtLabel}) to ${periodText} and updated your totals and budgets.`,
            },
          ];
        });
      }
      return true;
    } catch (error) {
      if (sessionGenRef.current !== startSessionGen) return false;
      const errText = errorMessage(error);
      if (!quiet) {
        toast({ tone: "warning", title: "Could not save receipt", description: errText });
      }
      if (chatGenRef.current === startChatGen) {
        setMessages((prev) =>
          prev.map((m) =>
            m.id === msgId && m.confirmation
              ? { ...m, confirmation: { ...m.confirmation, status: "pending", error: errText } }
              : m,
          ),
        );
      }
      return false;
    } finally {
      inFlightConfirmDocsRef.current.delete(msgId);
    }
  }

  async function rejectChatDoc(msgId: string, docId: string) {
    if (inFlightConfirmDocsRef.current.has(msgId)) return;
    const startSessionGen = sessionGenRef.current;
    const startChatGen = chatGenRef.current;
    inFlightConfirmDocsRef.current.add(msgId);
    setMessages((prev) =>
      prev.map((m) =>
        m.id === msgId && m.confirmation
          ? { ...m, confirmation: { ...m.confirmation, status: "saving", error: undefined } }
          : m,
      ),
    );
    try {
      const updated = await api<LedgerDocument>(
        "/documents/" + encodeURIComponent(docId) + "/review",
        json({ decision: "reject", draft: null }),
      );
      if (sessionGenRef.current !== startSessionGen) return;
      storeDocument(updated);
      if (reviewId === docId) setReviewId(null);
      refreshAll();

      toast({
        tone: "info",
        title: "Draft rejected",
        description: `Discarded ${updated.filename}.`,
      });

      if (chatGenRef.current === startChatGen) {
        setMessages((prev) => {
          const updatedList = prev.map((m) =>
            m.id === msgId && m.confirmation
              ? {
                  ...m,
                  confirmation: {
                    ...m.confirmation,
                    document: updated,
                    status: "rejected" as const,
                    error: undefined,
                  },
                }
              : m,
          );
          return [
            ...updatedList,
            {
              id: "a-" + Date.now() + "-" + Math.random().toString(36).slice(2, 7),
              role: "assistant",
              content: `Rejected **${updated.filename}**. It was not added to your ledger.`,
            },
          ];
        });
      }
    } catch (error) {
      if (sessionGenRef.current !== startSessionGen) return;
      const errText = errorMessage(error);
      toast({ tone: "warning", title: "Could not reject draft", description: errText });
      if (chatGenRef.current === startChatGen) {
        setMessages((prev) =>
          prev.map((m) =>
            m.id === msgId && m.confirmation
              ? { ...m, confirmation: { ...m.confirmation, status: "pending", error: errText } }
              : m,
          ),
        );
      }
    } finally {
      inFlightConfirmDocsRef.current.delete(msgId);
    }
  }

  async function confirmAllChatDocs() {
    const pendingMsgs = messages.filter((m) => m.confirmation?.status === "pending");
    if (pendingMsgs.length === 0 || confirmingAllChat) return;

    setConfirmingAllChat(true);
    let savedCount = 0;
    let skippedCount = 0;
    let failedCount = 0;

    try {
      for (const msg of pendingMsgs) {
        const doc = msg.confirmation!.document;
        const inferredCat = !doc.draft?.category
          ? inferClientCategory(
              doc.draft?.counterparty ?? "",
              doc.draft?.description ?? "",
              doc.draft?.direction ?? "",
            )
          : null;
        const approvable = buildApprovableDraft(doc, activeCurrency, inferredCat, fxRates);
        if (!approvable) {
          skippedCount += 1;
          setMessages((prev) =>
            prev.map((m) =>
              m.id === msg.id && m.confirmation
                ? {
                    ...m,
                    confirmation: {
                      ...m.confirmation,
                      error: "Click Edit to add the missing amount or date before saving.",
                    },
                  }
                : m,
            ),
          );
          continue;
        }
        const ok = await confirmChatDoc(msg.id, doc.id, approvable, true);
        if (ok) {
          savedCount += 1;
        } else {
          failedCount += 1;
        }
      }

      if (savedCount > 0 || skippedCount > 0 || failedCount > 0) {
        const issues: string[] = [];
        if (failedCount > 0) {
          issues.push(
            `${failedCount} ${failedCount === 1 ? "receipt" : "receipts"} failed to save (check the error on each card above)`,
          );
        }
        if (skippedCount > 0) {
          issues.push(
            `${skippedCount} still ${skippedCount === 1 ? "needs" : "need"} a valid amount or date before saving`,
          );
        }

        const summary =
          savedCount > 0 && issues.length === 0
            ? `Saved all ${savedCount} ${savedCount === 1 ? "receipt" : "receipts"} to your ledger and updated your totals.`
            : savedCount > 0
              ? `Saved ${savedCount} ${savedCount === 1 ? "receipt" : "receipts"} to your ledger. ${issues.join("; ")}.`
              : `No receipts were saved. ${issues.join("; ")}.`;

        if (savedCount > 0 && failedCount === 0 && skippedCount === 0) {
          toast({
            tone: "success",
            title: `Saved ${savedCount} ${savedCount === 1 ? "receipt" : "receipts"}`,
            description: "Updated your ledger totals and budgets.",
          });
        } else if (savedCount > 0) {
          toast({
            tone: "warning",
            title: `Saved ${savedCount} of ${pendingMsgs.length} receipts`,
            description:
              failedCount > 0 && skippedCount > 0
                ? `${failedCount} failed and ${skippedCount} need review.`
                : failedCount > 0
                  ? `${failedCount} failed to save. Check the card errors.`
                  : `${skippedCount} still ${skippedCount === 1 ? "needs" : "need"} review.`,
          });
        } else if (failedCount > 0) {
          toast({
            tone: "danger",
            title: `Could not save ${failedCount} ${failedCount === 1 ? "receipt" : "receipts"}`,
            description:
              skippedCount > 0
                ? `All save requests failed and ${skippedCount} need review.`
                : "Check the error on each card above and try again.",
          });
        } else {
          toast({
            tone: "warning",
            title: "Drafts need review",
            description: `${skippedCount} ${skippedCount === 1 ? "draft needs" : "drafts need"} a valid amount or date first.`,
          });
        }

        setMessages((prev) => [
          ...prev,
          {
            id: "a-" + Date.now() + "-" + Math.random().toString(36).slice(2, 7),
            role: "assistant",
            content: summary,
          },
        ]);
      }
    } finally {
      setConfirmingAllChat(false);
    }
  }

  async function saveBudgets(nextBudgets: CategoryBudget[]) {
    try {
      const updated = await apiPut<BudgetList>("/budgets", { budgets: nextBudgets });
      setBudgets(updated.budgets);
      toast({
        tone: "success",
        title: "Budgets saved",
        description: `Updated ${updated.budgets.length} monthly category ${updated.budgets.length === 1 ? "limit" : "limits"}.`,
      });
    } catch (error) {
      toast({
        tone: "warning",
        title: "Could not save budgets",
        description: errorMessage(error),
      });
      throw error;
    }
  }

  async function handleQuickMarkPaid(entry: LedgerEntry) {
    if (markingPaidId) return;
    setEntryActionError("");
    setMarkingPaidId(entry.id);
    try {
      const paidDate = todayIso();
      await apiPatch<LedgerEntry>("/entries/" + encodeURIComponent(entry.id), {
        direction: entry.direction,
        status: "paid",
        counterparty: entry.counterparty,
        reference: entry.reference,
        description: entry.description,
        category: entry.category,
        amount: entry.amount,
        currency: entry.currency ?? currentOverview?.currency ?? meta?.currency ?? "USD",
        issued_on: entry.issued_on,
        paid_on: paidDate,
        evidence: entry.evidence,
      });
      refreshAll();
      // Keep any open entry row already shown inside chat messages synced to paid
      setMessages((prev) =>
        prev.map((msg) =>
          msg.data?.summary?.entries?.some((item) => item.id === entry.id)
            ? {
                ...msg,
                data: {
                  ...msg.data,
                  summary: {
                    ...msg.data.summary,
                    entries: msg.data.summary.entries.map((item) =>
                      item.id === entry.id ? { ...item, status: "paid", paid_on: paidDate } : item,
                    ),
                  },
                },
              }
            : msg,
        ),
      );
      const cpLabel = entry.counterparty || entry.description || "Entry";
      const amtLabel = money(
        entry.amount,
        entry.currency ?? currentOverview?.currency ?? meta?.currency ?? "USD",
      );
      toast({
        tone: "success",
        title: "Marked as paid",
        description: `${cpLabel} · ${amtLabel}`,
      });
    } catch (error) {
      const errText = errorMessage(error);
      setEntryActionError(errText);
      toast({ tone: "warning", title: "Could not mark as paid", description: errText });
    } finally {
      setMarkingPaidId(null);
    }
  }

  async function applyChatActionBatch(
    msgId: string,
    actions: ProposedAction[],
    paidDateOverride?: string,
  ) {
    if (applyingBatchesRef.current.has(msgId)) return;
    const startSessionGen = sessionGenRef.current;
    const startChatGen = chatGenRef.current;
    applyingBatchesRef.current.add(msgId);
    setMessages((prev) =>
      prev.map((m) =>
        m.id === msgId && m.actionBatch
          ? { ...m, actionBatch: { ...m.actionBatch, status: "applying", error: undefined } }
          : m,
      ),
    );

    const appliedSummaries: string[] = [];
    const updatedEntries = new Map<string, LedgerEntry>();
    const updatedByDocId = new Map<string, LedgerEntry>();
    const deletedEntryIds = new Set<string>();
    let runningBudgets: CategoryBudget[] = [...budgets];
    let appliedCount = 0;

    function syncMessagesWithEntryChanges(list: ChatMessage[]): ChatMessage[] {
      if (updatedEntries.size === 0 && deletedEntryIds.size === 0) return list;
      return list.map((m) => {
        let nextMsg = m;
        if (nextMsg.data?.summary) {
          const nextSummary = syncSummaryEntriesWithMutations(
            nextMsg.data.summary,
            updatedEntries,
            deletedEntryIds,
          );
          if (nextSummary !== nextMsg.data.summary) {
            nextMsg = {
              ...nextMsg,
              data: {
                ...nextMsg.data,
                summary: nextSummary,
              },
            };
          }
        }
        if (nextMsg.confirmation && updatedByDocId.has(nextMsg.confirmation.document.id)) {
          const patched = updatedByDocId.get(nextMsg.confirmation.document.id)!;
          const patchedMonth = (patched.paid_on ?? patched.issued_on)?.slice(0, 7) ?? null;
          nextMsg = {
            ...nextMsg,
            confirmation: {
              ...nextMsg.confirmation,
              savedMonth: patchedMonth ?? nextMsg.confirmation.savedMonth,
              document: {
                ...nextMsg.confirmation.document,
                draft: {
                  direction: patched.direction,
                  status: patched.status,
                  counterparty: patched.counterparty,
                  reference: patched.reference,
                  description: patched.description,
                  category: patched.category,
                  amount: patched.amount,
                  currency: patched.currency,
                  issued_on: patched.issued_on,
                  paid_on: patched.paid_on,
                  evidence: patched.evidence,
                },
              },
            },
          };
        }
        return nextMsg;
      });
    }

    try {
      for (let idx = 0; idx < actions.length; idx += 1) {
        const act = actions[idx];
        if (
          (act.action_type === "mark_paid" ||
            act.action_type === "mark_open" ||
            act.action_type === "update_entry") &&
          act.entry_id
        ) {
          const resolvedPaidOn =
            act.action_type === "mark_paid"
              ? paidDateOverride || act.paid_on || todayIso()
              : act.action_type === "mark_open"
                ? null
                : (act.paid_on ?? null);
          const resolvedStatus =
            act.action_type === "mark_paid"
              ? "paid"
              : act.action_type === "mark_open"
                ? "open"
                : (act.status ?? "paid");

          const patched = await apiPatch<LedgerEntry>(
            "/entries/" + encodeURIComponent(act.entry_id),
            {
              direction: act.direction ?? "expense",
              status: resolvedStatus,
              counterparty: act.counterparty ?? null,
              reference: act.reference ?? null,
              description: act.description ?? null,
              category: act.category ?? null,
              amount: act.amount ?? null,
              currency: (act.currency ?? activeCurrency).toUpperCase(),
              issued_on: act.issued_on ?? todayIso(),
              paid_on: resolvedPaidOn,
              evidence: act.evidence ?? null,
            },
          );
          updatedEntries.set(act.entry_id, patched);
          if (patched.document_id) {
            updatedByDocId.set(patched.document_id, patched);
          }
          const cpLabel = act.counterparty || "Entry";
          const amtLabel = money(act.amount ?? null, act.currency ?? activeCurrency);
          if (act.action_type === "mark_paid") {
            appliedSummaries.push(
              `marked **${cpLabel}** (${amtLabel}) as paid on ${resolvedPaidOn}`,
            );
          } else if (act.action_type === "mark_open") {
            appliedSummaries.push(`reopened **${cpLabel}** (${amtLabel}) as unpaid`);
          } else {
            appliedSummaries.push(`updated **${cpLabel}** (${act.change_summary || amtLabel})`);
          }
        } else if (act.action_type === "delete_entry" && act.entry_id) {
          await apiDelete<{ deleted: boolean; entry_id: string }>(
            "/entries/" + encodeURIComponent(act.entry_id),
          );
          deletedEntryIds.add(act.entry_id);
          const cpLabel = act.counterparty || "Entry";
          const amtLabel = money(act.amount ?? null, act.currency ?? activeCurrency);
          appliedSummaries.push(`deleted **${cpLabel}** (${amtLabel})`);
        } else if (act.action_type === "create_entry") {
          await api<LedgerEntry>(
            "/entries",
            json({
              direction: act.direction ?? "expense",
              status: act.status ?? "paid",
              counterparty: act.counterparty ?? null,
              reference: act.reference ?? null,
              description: act.description ?? act.counterparty ?? "Manual entry",
              category: act.category ?? "other",
              amount: act.amount ?? null,
              currency: (act.currency ?? activeCurrency).toUpperCase(),
              issued_on: act.issued_on ?? todayIso(),
              paid_on:
                act.status === "open" ? null : (act.paid_on ?? act.issued_on ?? todayIso()),
              evidence: null,
            }),
          );
          const cpLabel = act.counterparty || "Manual entry";
          const amtLabel = money(act.amount ?? null, act.currency ?? activeCurrency);
          appliedSummaries.push(`added **${cpLabel}** (${amtLabel})`);
        } else if (act.action_type === "set_budget" && act.category && act.monthly_limit) {
          const catKey = act.category.trim().toLowerCase();
          const normalizedLimit = normalizeAmountInput(act.monthly_limit) ?? act.monthly_limit;
          const rawNumeric = Number(normalizedLimit);
          if (!Number.isFinite(rawNumeric) || rawNumeric <= 0) {
            throw new Error(`Invalid monthly budget limit for ${catKey}.`);
          }
          const fromCurr = (act.currency ?? activeCurrency).trim().toUpperCase();
          const baseCurr = activeCurrency.trim().toUpperCase();
          if (!isSupportedCurrency(fromCurr, fxRates)) {
            throw new Error(
              `${fromCurr} is not in the ${SUPPORTED_CURRENCY_COUNT} supported FX currencies. Choose a supported currency for this budget.`,
            );
          }
          const convertedNumeric =
            fromCurr && baseCurr && fromCurr !== baseCurr
              ? convertAmountClientStrict(rawNumeric, fromCurr, baseCurr, fxRates)
              : rawNumeric;
          if (convertedNumeric === null) {
            throw new Error(`Could not convert ${fromCurr} to ${baseCurr} for this budget.`);
          }
          const nextLimit = convertedNumeric.toFixed(2);
          const exists = runningBudgets.some((b) => b.category.trim().toLowerCase() === catKey);
          const nextBudgets = exists
            ? runningBudgets.map((b) =>
                b.category.trim().toLowerCase() === catKey
                  ? { ...b, monthly_limit: nextLimit }
                  : b,
              )
            : [...runningBudgets, { category: catKey, monthly_limit: nextLimit }];
          const updated = await apiPut<BudgetList>("/budgets", { budgets: nextBudgets });
          runningBudgets = updated.budgets;
          setBudgets(updated.budgets);
          const fxNote =
            fromCurr && baseCurr && fromCurr !== baseCurr
              ? ` (${money(rawNumeric.toFixed(2), fromCurr)})`
              : "";
          appliedSummaries.push(
            `set **${catKey}** monthly budget to ${money(nextLimit, activeCurrency)}${fxNote}`,
          );
        } else if (act.action_type === "create_subscription") {
          const created = await api<Subscription>(
            "/subscriptions",
            json({
              counterparty: act.counterparty ?? act.description ?? "Subscription",
              description: act.description ?? act.counterparty ?? "Recurring subscription",
              category: act.category ?? (act.direction === "income" ? "revenue" : "software"),
              direction: act.direction ?? "expense",
              amount: act.amount ?? "0.00",
              currency: (act.currency ?? activeCurrency).toUpperCase(),
              cadence_unit: act.cadence_unit ?? "month",
              cadence_interval: act.cadence_interval ?? 1,
              billing_day: act.billing_day ?? null,
              billing_month: act.billing_month ?? null,
              start_on: act.start_on ?? act.issued_on ?? todayIso(),
              next_charge_on: act.next_charge_on ?? null,
            }),
          );
          appliedSummaries.push(
            `scheduled **${created.counterparty}** (${money(created.amount, created.currency)}${formatRateSuffix(created.cadence_unit, created.cadence_interval)}, next charge ${formatLongIsoDate(created.next_charge_on)})`,
          );
        } else if (act.action_type === "update_subscription" && act.subscription_id) {
          const patchPayload: Record<string, unknown> = {};
          if (act.counterparty) patchPayload.counterparty = act.counterparty;
          if (act.description) patchPayload.description = act.description;
          if (act.category) patchPayload.category = act.category;
          if (act.direction) patchPayload.direction = act.direction;
          if (act.amount) patchPayload.amount = act.amount;
          if (act.currency) patchPayload.currency = act.currency.toUpperCase();
          if (act.cadence_unit) patchPayload.cadence_unit = act.cadence_unit;
          if (act.cadence_interval !== null && act.cadence_interval !== undefined) {
            patchPayload.cadence_interval = act.cadence_interval;
          }
          if (act.billing_day !== null && act.billing_day !== undefined) {
            patchPayload.billing_day = act.billing_day;
          }
          if (act.billing_month !== null && act.billing_month !== undefined) {
            patchPayload.billing_month = act.billing_month;
          }
          if (act.next_charge_on) patchPayload.next_charge_on = act.next_charge_on;
          if (act.subscription_status) patchPayload.status = act.subscription_status;

          const updated = await apiPatch<Subscription>(
            "/subscriptions/" + encodeURIComponent(act.subscription_id),
            patchPayload,
          );
          appliedSummaries.push(
            `updated **${updated.counterparty}** to ${updated.cadence_label} (${money(updated.amount, updated.currency)}${formatRateSuffix(updated.cadence_unit, updated.cadence_interval)})`,
          );
        } else if (act.action_type === "pause_subscription" && act.subscription_id) {
          const updated = await apiPatch<Subscription>(
            "/subscriptions/" + encodeURIComponent(act.subscription_id),
            { status: "paused" },
          );
          appliedSummaries.push(`paused **${updated.counterparty}**`);
        } else if (act.action_type === "resume_subscription" && act.subscription_id) {
          const updated = await apiPatch<Subscription>(
            "/subscriptions/" + encodeURIComponent(act.subscription_id),
            {
              status: "active",
              ...(act.next_charge_on ? { next_charge_on: act.next_charge_on } : {}),
            },
          );
          appliedSummaries.push(
            `resumed **${updated.counterparty}** (next charge ${formatLongIsoDate(updated.next_charge_on)})`,
          );
        } else if (act.action_type === "cancel_subscription" && act.subscription_id) {
          const updated = await apiPatch<Subscription>(
            "/subscriptions/" + encodeURIComponent(act.subscription_id),
            { status: "cancelled" },
          );
          appliedSummaries.push(`cancelled **${updated.counterparty}** (past entries kept)`);
        } else if (act.action_type === "delete_subscription" && act.subscription_id) {
          await apiDelete<{ deleted: boolean; subscription_id: string }>(
            "/subscriptions/" + encodeURIComponent(act.subscription_id),
          );
          const cpLabel = act.counterparty || "Subscription";
          appliedSummaries.push(`deleted **${cpLabel}** subscription`);
        }
        appliedCount = idx + 1;
      }

      if (sessionGenRef.current !== startSessionGen) return;
      refreshAll();
      const firstType = actions[0]?.action_type;
      const allSameType = actions.every((a) => a.action_type === firstType);
      const isSubBatch = actions.some((a) => isSubscriptionActionType(a.action_type));
      if (allSameType && firstType === "delete_entry") {
        toast({
          tone: "danger",
          title: actions.length > 1 ? `Deleted ${actions.length} entries` : "Entry deleted",
          description:
            actions.length > 1
              ? `Removed ${actions.length} entries from your ledger.`
              : `${actions[0]?.counterparty || "Entry"} removed from your ledger.`,
        });
      } else if (allSameType && firstType === "delete_subscription") {
        toast({
          tone: "danger",
          title: "Subscription deleted",
          description: `${actions[0]?.counterparty || "Plan"} removed. Past ledger entries were kept.`,
        });
      } else if (allSameType && firstType === "cancel_subscription") {
        toast({
          tone: "info",
          title: "Subscription cancelled",
          description: `${actions[0]?.counterparty || "Plan"} stopped auto-billing.`,
        });
      } else if (allSameType && firstType === "pause_subscription") {
        toast({
          tone: "info",
          title: "Subscription paused",
          description: `${actions[0]?.counterparty || "Plan"} is paused until resumed.`,
        });
      } else if (allSameType && firstType === "create_subscription") {
        toast({
          tone: "success",
          title: "Subscription scheduled",
          description: `${actions[0]?.counterparty || "Plan"} · ${actions[0]?.cadence_label || "Recurring"}`,
        });
      } else if (
        allSameType &&
        (firstType === "update_subscription" || firstType === "resume_subscription")
      ) {
        toast({
          tone: "success",
          title:
            firstType === "resume_subscription" ? "Subscription resumed" : "Subscription updated",
          description: actions[0]?.label,
        });
      } else if (allSameType && firstType === "mark_paid") {
        toast({
          tone: "success",
          title: actions.length > 1 ? `Marked ${actions.length} entries paid` : "Marked as paid",
          description:
            actions.length === 1
              ? `${actions[0]?.counterparty || "Entry"} · ${money(actions[0]?.amount ?? null, actions[0]?.currency ?? activeCurrency)}`
              : "Updated your open balances and totals.",
        });
      } else if (allSameType && firstType === "mark_open") {
        toast({
          tone: "success",
          title: actions.length > 1 ? `Reopened ${actions.length} entries` : "Marked as open",
          description:
            actions.length === 1
              ? `${actions[0]?.counterparty || "Entry"} reopened as unpaid.`
              : "Updated your open balances and totals.",
        });
      } else if (allSameType && firstType === "set_budget") {
        toast({
          tone: "success",
          title: actions.length > 1 ? `Updated ${actions.length} budgets` : "Budget updated",
          description:
            actions.length > 1
              ? `Saved monthly limits for ${actions.length} categories.`
              : actions[0]?.label,
        });
      } else if (allSameType && firstType === "create_entry") {
        toast({
          tone: "success",
          title: actions.length > 1 ? `Added ${actions.length} entries` : "Entry added",
          description:
            actions.length > 1
              ? `Saved ${actions.length} new entries to your ledger.`
              : actions[0]?.label,
        });
      } else {
        toast({
          tone: "success",
          title: actions.length > 1 ? `Applied ${actions.length} updates` : "Ledger updated",
          description:
            actions.length > 1
              ? "Your ledger entries and budgets are up to date."
              : actions[0]?.label,
        });
      }

      if (chatGenRef.current === startChatGen) {
        setMessages((prev) => {
          const synced = syncMessagesWithEntryChanges(prev).map((m) =>
            m.id === msgId && m.actionBatch
              ? {
                  ...m,
                  actionBatch: { ...m.actionBatch, status: "applied" as const, error: undefined },
                }
              : m,
          );

          const summaryText =
            appliedSummaries.length > 0
              ? isSubBatch
                ? `Done: ${appliedSummaries.join("; ")}. Your subscriptions and ledger are up to date.`
                : `Done: ${appliedSummaries.join("; ")}. Your totals and budgets are updated.`
              : "Done. Your ledger has been updated.";
          return [
            ...synced,
            {
              id: "a-" + Date.now() + "-" + Math.random().toString(36).slice(2, 7),
              role: "assistant",
              content: summaryText,
            },
          ];
        });
      }
    } catch (error) {
      if (sessionGenRef.current !== startSessionGen) return;
      const errText = errorMessage(error);
      const remainingActions = actions.slice(appliedCount);
      if (appliedCount > 0) {
        refreshAll();
        toast({
          tone: "warning",
          title: `Applied ${appliedCount} of ${actions.length} actions`,
          description: `Stopped on error: ${errText}`,
        });
        if (chatGenRef.current === startChatGen) {
          setMessages((prev) => {
            const synced = syncMessagesWithEntryChanges(prev).map((m) =>
              m.id === msgId && m.actionBatch
                ? {
                    ...m,
                    actionBatch: {
                      actions: remainingActions,
                      status: "pending" as const,
                      error: `Applied ${appliedCount} of ${actions.length} actions before an error: ${errText}. Only the remaining ${remainingActions.length} ${remainingActions.length === 1 ? "action is" : "actions are"} queued below.`,
                    },
                  }
                : m,
            );
            return [
              ...synced,
              {
                id: "a-" + Date.now() + "-" + Math.random().toString(36).slice(2, 7),
                role: "assistant",
                content: `Partially applied (${appliedCount}/${actions.length}): ${appliedSummaries.join("; ")}. The remaining ${remainingActions.length} ${remainingActions.length === 1 ? "action" : "actions"} failed with: ${errText}`,
              },
            ];
          });
        }
      } else {
        toast({ tone: "warning", title: "Action failed", description: errText });
        if (chatGenRef.current === startChatGen) {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === msgId && m.actionBatch
                ? { ...m, actionBatch: { ...m.actionBatch, status: "pending", error: errText } }
                : m,
            ),
          );
        }
      }
    } finally {
      applyingBatchesRef.current.delete(msgId);
    }
  }

  function cancelChatActionBatch(msgId: string) {
    setMessages((prev) => [
      ...prev.map((m) =>
        m.id === msgId && m.actionBatch
          ? {
              ...m,
              actionBatch: { ...m.actionBatch, status: "cancelled" as const, error: undefined },
            }
          : m,
      ),
      {
        id: "a-" + Date.now() + "-" + Math.random().toString(36).slice(2, 7),
        role: "assistant",
        content: "Cancelled. No changes were made to your ledger.",
      },
    ]);
    toast({ tone: "info", title: "Action cancelled", description: "No changes were made." });
  }

  async function runQuestion(rawText: string) {
    if (askingRef.current || asking) return;
    setAskError("");
    const text = rawText.trim();
    if (!text) {
      setAskError("Enter a question first.");
      return;
    }
    if (!month) return;

    // Conversational confirmation/rejection is restricted strictly to the immediately preceding message.
    const prevMessage = messages.length > 0 ? messages[messages.length - 1] : null;
    const intent = parseChatConfirmationIntent(text);

    if (intent && prevMessage?.actionBatch?.status === "pending") {
      const userConfirmMsg: ChatMessage = {
        id: "u-" + Date.now() + "-" + Math.random().toString(36).slice(2, 7),
        role: "user",
        content: text,
      };
      setMessages((prev) => [...prev, userConfirmMsg]);
      setQuestion("");

      if (intent === "reject") {
        cancelChatActionBatch(prevMessage.id);
        return;
      }

      const actions = prevMessage.actionBatch.actions;
      const requiresExplicitClick =
        actions.length > 1 ||
        actions.some((action) => DESTRUCTIVE_ACTION_TYPES.has(action.action_type));

      if (requiresExplicitClick) {
        setMessages((prev) => [
          ...prev,
          {
            id: "a-" + Date.now() + "-" + Math.random().toString(36).slice(2, 7),
            role: "assistant",
            content:
              "Destructive or multi-item changes require clicking the confirmation button on the card above.",
          },
        ]);
        return;
      }

      askingRef.current = true;
      setAsking(true);
      try {
        await applyChatActionBatch(prevMessage.id, actions);
      } finally {
        askingRef.current = false;
        setAsking(false);
      }
      return;
    }

    if (intent && prevMessage?.confirmation?.status === "pending") {
      const userConfirmMsg: ChatMessage = {
        id: "u-" + Date.now() + "-" + Math.random().toString(36).slice(2, 7),
        role: "user",
        content: text,
      };
      setMessages((prev) => [
        ...prev,
        userConfirmMsg,
        {
          id: "a-" + Date.now() + "-" + Math.random().toString(36).slice(2, 7),
          role: "assistant",
          content:
            "Please review the extracted fields and click **Confirm & Save** or **Reject** on the document card above.",
        },
      ]);
      setQuestion("");
      return;
    }

    // Expire any older pending actionBatch cards whenever the user moves on to a new prompt.
    const expiredMessages = messages.map((m) =>
      m.actionBatch?.status === "pending"
        ? { ...m, actionBatch: { ...m.actionBatch, status: "cancelled" as const } }
        : m,
    );

    const history: ChatTurn[] = expiredMessages.slice(-10).map((m) => ({
      role: m.role,
      content: m.actionBatch?.actions.length
        ? `${m.content}\n${formatActionBatchForHistory(m.actionBatch)}`
        : m.content,
    }));

    const userMsg: ChatMessage = {
      id: "u-" + Date.now() + "-" + Math.random().toString(36).slice(2, 7),
      role: "user",
      content: text,
    };

    const startSessionGen = sessionGenRef.current;
    const startChatGen = chatGenRef.current;
    const controller = registerImperativeController();
    askingRef.current = true;

    setMessages((prev) => [
      ...prev.map((m) =>
        m.actionBatch?.status === "pending"
          ? { ...m, actionBatch: { ...m.actionBatch, status: "cancelled" as const } }
          : m,
      ),
      userMsg,
    ]);
    setQuestion("");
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

      const data = await api<Answer>("/ask", {
        ...json(payload),
        signal: controller.signal,
      });
      if (
        sessionGenRef.current !== startSessionGen ||
        chatGenRef.current !== startChatGen ||
        controller.signal.aborted
      ) {
        return;
      }
      const proposed = data.proposed_actions ?? [];
      const assistantMsg: ChatMessage = {
        id: "a-" + Date.now() + "-" + Math.random().toString(36).slice(2, 7),
        role: "assistant",
        content: data.answer || "Ledger totals for your question are shown below.",
        data,
        ...(proposed.length > 0
          ? { actionBatch: { actions: proposed, status: "pending" as const } }
          : {}),
      };
      setMessages((prev) => {
        const nextBase =
          proposed.length > 0
            ? prev.map((m) =>
                m.actionBatch?.status === "pending"
                  ? { ...m, actionBatch: { ...m.actionBatch, status: "cancelled" as const } }
                  : m,
              )
            : prev;
        return [...nextBase, assistantMsg];
      });
      setMetaVersion((v) => v + 1);
    } catch (error) {
      if (
        sessionGenRef.current !== startSessionGen ||
        chatGenRef.current !== startChatGen ||
        controller.signal.aborted
      ) {
        return;
      }
      setAskError(errorMessage(error));
    } finally {
      releaseImperativeController(controller);
      if (sessionGenRef.current === startSessionGen) {
        askingRef.current = false;
        setAsking(false);
      }
    }
  }

  async function ask(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    await runQuestion(question);
  }

  function openInspector(documentId: string, opts?: InspectorOpenOptions) {
    const doc = documents?.find((d) => d.id === documentId);
    setInspectorTarget({
      documentId,
      filename: doc?.filename ?? opts?.fallbackName ?? "Source document",
      entry: opts?.entry ?? null,
      excerpt: opts?.excerpt ?? doc?.draft?.evidence ?? null,
      sourceText: doc?.source?.text ?? null,
      subtitle: doc?.source?.label ?? null,
      initialTab: opts?.tab ?? "document",
    });
  }

  function handleExportCsv() {
    exportEntriesCsv(filteredEntries, activePeriodLabel || "ledger");
    toast({
      tone: "success",
      title: "CSV exported",
      description: `Downloaded ${filteredEntries.length} ${filteredEntries.length === 1 ? "entry" : "entries"} for ${activePeriodLabel || "ledger"}.`,
    });
  }

  function handleNewChat() {
    chatGenRef.current += 1;
    abortImperativeRequests();
    askingRef.current = false;
    chatUploadingRef.current = false;
    setAsking(false);
    setChatUploadProgress(null);
    setMessages([]);
    setAskError("");
    toast({
      tone: "info",
      title: "Started new chat",
      description: "Cleared the previous Copilot thread.",
    });
  }

  const activeSubscriptionsCount = subscriptionsData?.summary.active_count ?? 0;
  const showRightDock = activeView !== "copilot";
  const rightDockClosed = !showRightDock || copilotMinimized;

  const sharedCopilotProps: Omit<CopilotPanelProps, "variant" | "minimized"> = {
    month,
    monthValid,
    activePeriodLabel,
    rangeLabel: bounds?.isRange ? bounds.label : null,
    activeCurrency,
    fxRates,
    taxonomy,
    currentOverview,
    unpaidFormatted: unpaid ? unpaid.formatted : null,
    indexedDocsCount: meta?.total_documents ?? documents?.length ?? 0,
    messages,
    latestAssistantId,
    question,
    asking,
    askError,
    chatUploadProgress,
    pendingConfirmCount: pendingChatConfirmCount,
    confirmingAll: confirmingAllChat,
    chatFeedRef,
    onQuestionChange: setQuestion,
    onAskSubmit: ask,
    onRunPrompt: (prompt) => void runQuestion(prompt),
    onChatUploadFiles: (files) => void handleChatUploadFiles(files),
    onConfirmChatDoc: (msgId, docId, draft) => confirmChatDoc(msgId, docId, draft),
    onRejectChatDoc: (msgId, docId) => rejectChatDoc(msgId, docId),
    onEditChatDraft: handleEditChatDraft,
    onConfirmAllChatDocs: () => confirmAllChatDocs(),
    onApplyChatAction: (msgId, actions, paidDateOverride) =>
      applyChatActionBatch(msgId, actions, paidDateOverride),
    onCancelChatAction: (msgId) => cancelChatActionBatch(msgId),
    onJumpToMonth: (targetMonth) => {
      if (targetMonth && monthPattern.test(targetMonth)) {
        selectMonth(targetMonth);
      }
      navigateTo("transactions");
    },
    onOpenSubscriptions: () => navigateTo("subscriptions"),
    onOpenSettings: openSettingsView,
    onNewChat: handleNewChat,
    onMinimize: () => setCopilotMinimized(true),
    onOpenFullView: () => {
      setCopilotMinimized(false);
      setActiveView("copilot");
    },
    onExitFullView: () => setActiveView("overview"),
    onPreviewCitation: (docId, fname, excerpt) =>
      openInspector(docId, { fallbackName: fname, excerpt, tab: "document" }),
  };

  return {
    authUser,
    onOpenAuth,
    period,
    month,
    monthInput,
    monthValid,
    bounds,
    jumpMonth,
    setJumpMonth,
    activeView,
    setActiveView,
    sidebarCollapsed,
    setSidebarCollapsed,
    copilotMinimized,
    setCopilotMinimized,
    analyticsCollapsed,
    setAnalyticsCollapsed,
    uploadCollapsed,
    setUploadCollapsed,
    meta,
    fxRates,
    fxPopoverOpen,
    setFxPopoverOpen,
    fxPopoverAlign,
    fxPopoverPresence,
    fxPopoverRef,
    fxTriggerBtnRef,
    mobileAccountOpen,
    setMobileAccountOpen,
    mobileAccountPresence,
    mobileAccountRef,
    isCompactViewport,
    authBusy,
    budgets,
    subscriptionsData,
    subscriptionsLoading,
    subscriptionsError,
    activeSubscriptionsCount,
    taxonomy,
    taxonomyIsCustom,
    currentOverview,
    overviewError,
    overviewErrorStatus,
    retryOverview: () => setOverviewVersion((v) => v + 1),
    documents,
    documentsError,
    documentsErrorStatus,
    retryDocuments: () => setDocumentsVersion((v) => v + 1),
    docStatusFilter,
    setDocStatusFilter,
    docsVisibleCount,
    setDocsVisibleCount,
    queuedFiles,
    dragging,
    setDragging,
    uploading,
    uploadBatchProgress,
    uploadElapsed,
    uploadError,
    uploadMessage,
    setUploadMessage,
    approvingAllPending,
    reviewId,
    setReviewId,
    reviewing,
    reviewError,
    setReviewError,
    entryFilter,
    setEntryFilter,
    entrySort,
    setEntrySort,
    categoryFilter,
    setCategoryFilter,
    searchQuery,
    setSearchQuery,
    entriesVisibleCount,
    setEntriesVisibleCount,
    markingPaidId,
    entryActionError,
    inspectorTarget,
    setInspectorTarget,
    manualDrawerOpen,
    setManualDrawerOpen,
    fileInputRef,
    uploadCardRef,
    activeCurrency,
    activeEndDate,
    activeStartDate,
    activePeriodLabel,
    pendingDocs,
    readyPendingDocs,
    activeReviewDoc,
    filteredDocuments,
    visibleDocuments,
    recordedMonths,
    availableCategories,
    filteredEntries,
    visibleEntries,
    filteredTxStats,
    docVaultStats,
    recentEntries,
    kpiStats,
    net,
    unpaid,
    showRightDock,
    rightDockClosed,
    sharedCopilotProps,
    refreshAll,
    saveCategoryTaxonomy,
    resetCategoryTaxonomy,
    openSettingsView,
    handleLogout,
    handleSwitchToDemo,
    selectMonth,
    changePeriod,
    navigateTo,
    triggerQuickUpload,
    queueInputFiles,
    removeQueuedFile,
    handleDrop,
    upload,
    review,
    approveAllReadyPending,
    saveBudgets,
    handleQuickMarkPaid,
    openInspector,
    handleExportCsv,
  };
}

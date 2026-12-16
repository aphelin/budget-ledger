"use client";

import { BudgetPanel } from "../budget-panel";
import { SettingsPanel } from "../settings-panel";
import { SubscriptionsPanel } from "../subscriptions-panel";
import { CopilotPanel } from "./copilot-panel";
import { DocumentsView } from "./documents-view";
import { PAGE_SIZE, monthPattern } from "./helpers";
import { OverviewView } from "./overview-view";
import { SkeletonBudgets } from "./primitives";
import { useAccount } from "./state/account";
import { useBudgets } from "./state/budgets";
import { useCopilot } from "./state/copilot";
import { useDocuments } from "./state/documents";
import { useEntries } from "./state/entries";
import { useOverview } from "./state/overview";
import { usePanels } from "./state/panels";
import { useWorkspaceRoute } from "./state/route";
import { useWorkspaceSync } from "./state/sync";
import { useSubscriptions } from "./state/subscriptions";
import { useTaxonomy } from "./state/taxonomy";
import { useUpload } from "./state/upload";
import { TransactionsView } from "./transactions-view";
import type { CopilotPanelProps } from "./types";
import type { UploadCardProps } from "./upload-card";

function LoadError({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div className="msg-error" role="alert">
      <span>{message} </span>
      <button className="text-link-btn" type="button" onClick={onRetry}>
        Retry
      </button>
    </div>
  );
}

function useUploadCardProps(): Omit<UploadCardProps, "collapsible"> {
  const upload = useUpload();
  const documents = useDocuments();
  const { jumpMonth, selectMonth } = useOverview();
  const { uploadCollapsed, setUploadCollapsed } = usePanels();
  return {
    uploadCollapsed,
    onToggleCollapse: () => setUploadCollapsed((prev) => !prev),
    uploadCardRef: upload.uploadCardRef,
    fileInputRef: upload.fileInputRef,
    pendingDocs: documents.pendingDocs,
    readyPendingDocs: documents.readyPendingDocs,
    activeReviewDoc: documents.activeReviewDoc,
    queuedFiles: upload.queuedFiles,
    dragging: upload.dragging,
    uploading: upload.uploading,
    reviewing: upload.reviewing,
    approvingAllPending: upload.approvingAllPending,
    uploadBatchProgress: upload.uploadBatchProgress,
    uploadElapsed: upload.uploadElapsed,
    uploadError: upload.uploadError,
    uploadMessage: upload.uploadMessage,
    jumpMonth,
    onSetDragging: upload.setDragging,
    onDrop: upload.drop,
    onQueueFiles: upload.queueFiles,
    onRemoveQueuedFile: upload.removeQueuedFile,
    onUploadSubmit: upload.upload,
    onOpenReview: upload.openReview,
    onApproveAllReadyPending: upload.approveAllReadyPending,
    onSelectMonth: selectMonth,
  };
}

export function useCopilotPanelProps(): Omit<CopilotPanelProps, "variant" | "minimized"> {
  const chat = useCopilot();
  const { navigate } = useWorkspaceRoute();
  const overview = useOverview();
  const { taxonomy } = useTaxonomy();
  const { budgets } = useBudgets();
  const { documents } = useDocuments();
  const { setCopilotMinimized, openSettings, openInspector } = usePanels();
  const { bounds } = overview;
  return {
    month: overview.month,
    monthValid: overview.monthValid,
    activePeriodLabel: overview.activePeriodLabel,
    rangeLabel: bounds?.isRange ? bounds.label : null,
    activeCurrency: overview.activeCurrency,
    fxRates: overview.fxRates,
    taxonomy,
    currentOverview: overview.currentOverview,
    unpaidFormatted: overview.unpaid ? overview.unpaid.formatted : null,
    indexedDocsCount: overview.meta?.total_documents ?? documents?.length ?? 0,
    messages: chat.messages,
    latestAssistantId: chat.latestAssistantId,
    initialQuestion: chat.draftRef.current,
    asking: chat.asking,
    askError: chat.askError,
    chatUploadProgress: chat.chatUploadProgress,
    pendingConfirmCount: chat.pendingConfirmCount,
    confirmingAll: chat.confirmingAll,
    budgetsLoaded: budgets !== null,
    chatFeedRef: chat.chatFeedRef,
    onQuestionDraft: (text) => {
      chat.draftRef.current = text;
    },
    onAsk: chat.submit,
    onChatUploadFiles: chat.uploadFiles,
    onConfirmChatDoc: chat.confirmDoc,
    onRejectChatDoc: chat.rejectDoc,
    onEditChatDraft: chat.editDraft,
    onConfirmAllChatDocs: chat.confirmAllDocs,
    onApplyChatAction: chat.applyActions,
    onCancelChatAction: chat.cancelActions,
    onJumpToMonth: (targetMonth) => {
      if (targetMonth && monthPattern.test(targetMonth)) overview.selectMonth(targetMonth);
      navigate("transactions");
    },
    onOpenSubscriptions: () => navigate("subscriptions"),
    onOpenSettings: openSettings,
    onNewChat: chat.newChat,
    onMinimize: () => setCopilotMinimized(true),
    onOpenFullView: () => {
      setCopilotMinimized(false);
      navigate("copilot");
    },
    onExitFullView: () => navigate("overview"),
    onPreviewCitation: (docId, fname, excerpt) =>
      openInspector(docId, { fallbackName: fname, excerpt, tab: "document" }),
  };
}

export function OverviewScreen() {
  const { navigate } = useWorkspaceRoute();
  const overview = useOverview();
  const { authUser } = useAccount();
  const { taxonomy } = useTaxonomy();
  const entries = useEntries();
  const { triggerQuickUpload } = useUpload();
  const panels = usePanels();
  const uploadCardProps = useUploadCardProps();
  return (
    <OverviewView
      authUser={authUser}
      meta={overview.meta}
      currentOverview={overview.currentOverview}
      overviewError={overview.overviewError}
      net={overview.net}
      unpaid={overview.unpaid}
      kpiStats={overview.kpiStats}
      activeCurrency={overview.activeCurrency}
      fxRates={overview.fxRates}
      activeStartDate={overview.activeStartDate}
      activeEndDate={overview.activeEndDate}
      activePeriodLabel={overview.activePeriodLabel}
      month={overview.month}
      taxonomy={taxonomy}
      categoryFilter={entries.categoryFilter}
      onSelectCategory={entries.setCategoryFilter}
      analyticsCollapsed={panels.analyticsCollapsed}
      onToggleAnalyticsCollapse={() => panels.setAnalyticsCollapsed((prev) => !prev)}
      recentEntries={entries.recentEntries}
      entryActionError={entries.entryActionError}
      markingPaidId={entries.markingPaidId}
      onQuickMarkPaid={entries.quickMarkPaid}
      onOpenInspector={panels.openInspector}
      onNavigate={navigate}
      onFilterTransactions={(filter) =>
        navigate("transactions", { category: null, entryFilter: filter })
      }
      onTriggerQuickUpload={triggerQuickUpload}
      onOpenManualDrawer={() => panels.setManualDrawerOpen(true)}
      uploadCardProps={uploadCardProps}
    />
  );
}

export function BudgetsScreen() {
  const { navigate } = useWorkspaceRoute();
  const { currentOverview, overviewError } = useOverview();
  const budgets = useBudgets();
  const { taxonomy } = useTaxonomy();
  const { categoryFilter, setCategoryFilter } = useEntries();
  const { openSettings } = usePanels();
  return (
    <div id="budgets" className="budgets-view-stage">
      {budgets.error && <LoadError message={budgets.error} onRetry={budgets.retry} />}
      {currentOverview ? (
        <BudgetPanel
          overview={currentOverview}
          budgets={budgets.budgets}
          selectedCategory={categoryFilter}
          taxonomy={taxonomy}
          onSelectCategory={(next) => {
            if (next) navigate("transactions", { category: next });
            else setCategoryFilter(null);
          }}
          onSaveBudgets={budgets.save}
          onOpenSettings={openSettings}
        />
      ) : (
        !overviewError && <SkeletonBudgets />
      )}
    </div>
  );
}

export function SubscriptionsScreen() {
  const { refreshAll } = useWorkspaceSync();
  const subscriptions = useSubscriptions();
  const { activeCurrency, fxRates } = useOverview();
  const { taxonomy } = useTaxonomy();
  const { openSettings } = usePanels();
  return (
    <SubscriptionsPanel
      data={subscriptions.data}
      loading={subscriptions.loading}
      error={subscriptions.error}
      currency={activeCurrency}
      fxRates={fxRates}
      taxonomy={taxonomy}
      onRefresh={refreshAll}
      onOpenSettings={openSettings}
    />
  );
}

export function TransactionsScreen() {
  const { navigate } = useWorkspaceRoute();
  const overview = useOverview();
  const { taxonomy } = useTaxonomy();
  const entries = useEntries();
  const { activeCount } = useSubscriptions();
  const panels = usePanels();
  return (
    <TransactionsView
      currentOverview={overview.currentOverview}
      overviewError={overview.overviewError}
      filteredEntries={entries.filteredEntries}
      visibleEntries={entries.visibleEntries}
      filteredTxStats={entries.filteredTxStats}
      activeCurrency={overview.activeCurrency}
      fxRates={overview.fxRates}
      activePeriodLabel={overview.activePeriodLabel}
      activeEndDate={overview.activeEndDate}
      month={overview.month}
      taxonomy={taxonomy}
      entryFilter={entries.entryFilter}
      onSetEntryFilter={entries.setEntryFilter}
      onToggleEntryFilter={(target) =>
        entries.setEntryFilter(entries.entryFilter === target ? "all" : target)
      }
      entrySort={panels.entrySort}
      onSetEntrySort={panels.setEntrySort}
      categoryFilter={entries.categoryFilter}
      onSetCategoryFilter={entries.setCategoryFilter}
      availableCategories={entries.availableCategories}
      searchQuery={entries.searchQuery}
      onSetSearchQuery={entries.setSearchQuery}
      activeSubscriptionsCount={activeCount}
      entryActionError={entries.entryActionError}
      markingPaidId={entries.markingPaidId}
      onQuickMarkPaid={entries.quickMarkPaid}
      onOpenInspector={panels.openInspector}
      onNavigate={navigate}
      onOpenManualDrawer={() => panels.setManualDrawerOpen(true)}
      onExportCsv={entries.exportCsv}
      onResetFilters={() => {
        entries.setEntryFilter("all");
        entries.setCategoryFilter(null);
        entries.setSearchQuery("");
      }}
      onLoadMoreEntries={() => entries.setVisibleCount((count) => count + PAGE_SIZE)}
      onShowAllEntries={() => entries.setVisibleCount(entries.filteredEntries.length)}
      onShowLessEntries={() => entries.setVisibleCount(PAGE_SIZE)}
    />
  );
}

export function DocumentsScreen() {
  const { navigate } = useWorkspaceRoute();
  const { month, selectMonth } = useOverview();
  const documents = useDocuments();
  const upload = useUpload();
  const { onOpenAuth } = useAccount();
  const { openInspector } = usePanels();
  const uploadCardProps = useUploadCardProps();
  return (
    <DocumentsView
      documents={documents.documents}
      filteredDocuments={documents.filteredDocuments}
      visibleDocuments={documents.visibleDocuments}
      docVaultStats={documents.vaultStats}
      docStatusFilter={documents.statusFilter}
      onSetDocStatusFilter={documents.setStatusFilter}
      documentsError={documents.error}
      documentsErrorStatus={documents.errorStatus}
      onOpenAuth={onOpenAuth}
      onRetryDocuments={documents.retry}
      month={month}
      reviewing={upload.reviewing}
      uploading={upload.uploading}
      onSelectMonth={selectMonth}
      onNavigate={navigate}
      onOpenInspector={openInspector}
      onOpenReview={upload.openReview}
      onLoadMoreDocuments={() => documents.setVisibleCount((count) => count + PAGE_SIZE)}
      onShowAllDocuments={() => documents.setVisibleCount(documents.filteredDocuments.length)}
      onShowLessDocuments={() => documents.setVisibleCount(PAGE_SIZE)}
      uploadCardProps={uploadCardProps}
    />
  );
}

export function CopilotScreen() {
  return <CopilotPanel variant="full" minimized={false} {...useCopilotPanelProps()} />;
}

export function SettingsScreen() {
  const taxonomy = useTaxonomy();
  const { activeCurrency } = useOverview();
  const { authUser } = useAccount();
  return (
    <>
      {taxonomy.error && <LoadError message={taxonomy.error} onRetry={taxonomy.retry} />}
      <SettingsPanel
        taxonomy={taxonomy.taxonomy}
        isCustom={taxonomy.isCustom}
        taxonomyLoaded={taxonomy.loaded}
        currency={activeCurrency}
        authUser={authUser}
        onSaveTaxonomy={taxonomy.save}
        onResetTaxonomy={taxonomy.reset}
      />
    </>
  );
}

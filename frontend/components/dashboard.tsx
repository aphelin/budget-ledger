"use client";

import { useState } from "react";

import { BudgetPanel } from "./budget-panel";
import { CommandBar } from "./dashboard/command-bar";
import { CopilotPanel } from "./dashboard/copilot-panel";
import { DocumentsView } from "./dashboard/documents-view";
import { PAGE_SIZE, monthPattern } from "./dashboard/helpers";
import { MobileDock, MobilePeriodStrip } from "./dashboard/mobile-dock";
import { OverviewView } from "./dashboard/overview-view";
import { SkeletonBudgets } from "./dashboard/primitives";
import { AppSidebar } from "./dashboard/sidebar";
import { TransactionsView } from "./dashboard/transactions-view";
import type {
  DashboardProps,
  DashboardWorkspaceProps,
  WorkspaceLayout,
} from "./dashboard/types";
import type { UploadCardProps } from "./dashboard/upload-card";
import { useDashboardState } from "./dashboard/use-dashboard-state";
import { EntryInspectorDrawer, ManualEntryDrawer } from "./entry-drawer";
import { localMonth, monthLabel } from "@/lib/ledger";
import { ReviewForm } from "./review-form";
import { SettingsPanel } from "./settings-panel";
import { SubscriptionsPanel } from "./subscriptions-panel";

export type { DashboardProps };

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

const INITIAL_LAYOUT: WorkspaceLayout = {
  view: "overview",
  period: null,
  userChangedMonth: false,
  sidebarCollapsed: false,
  copilotMinimized: false,
  analyticsCollapsed: false,
  uploadCollapsed: false,
  entrySort: "newest",
};

export function Dashboard(props: DashboardProps = {}) {
  const [layout, setLayout] = useState(INITIAL_LAYOUT);
  // A fresh workspace per account leaves nothing from the previous one behind, while the
  // layout kept out here means switching account keeps the view, period and panels.
  return (
    <DashboardWorkspace
      key={props.authUser?.id ?? "anonymous"}
      {...props}
      layout={layout}
      onLayoutChange={setLayout}
    />
  );
}

function DashboardWorkspace(props: DashboardWorkspaceProps) {
  const state = useDashboardState(props);

  const sharedUploadCardProps: Omit<UploadCardProps, "collapsible"> = {
    uploadCollapsed: state.uploadCollapsed,
    onToggleCollapse: () => state.setUploadCollapsed((prev) => !prev),
    uploadCardRef: state.uploadCardRef,
    fileInputRef: state.fileInputRef,
    pendingDocs: state.pendingDocs,
    readyPendingDocs: state.readyPendingDocs,
    activeReviewDoc: state.activeReviewDoc,
    queuedFiles: state.queuedFiles,
    dragging: state.dragging,
    uploading: state.uploading,
    reviewing: state.reviewing,
    approvingAllPending: state.approvingAllPending,
    uploadBatchProgress: state.uploadBatchProgress,
    uploadElapsed: state.uploadElapsed,
    uploadError: state.uploadError,
    uploadMessage: state.uploadMessage,
    jumpMonth: state.jumpMonth,
    onSetDragging: state.setDragging,
    onDrop: state.handleDrop,
    onQueueFiles: state.queueInputFiles,
    onRemoveQueuedFile: state.removeQueuedFile,
    onUploadSubmit: state.upload,
    onOpenReview: (docId) => {
      state.setReviewError("");
      state.setReviewId(docId);
    },
    onApproveAllReadyPending: () => void state.approveAllReadyPending(),
    onSelectMonth: state.selectMonth,
  };

  return (
    <div
      className={
        "app-frame" +
        (state.sidebarCollapsed ? " is-sidebar-collapsed" : "") +
        (state.rightDockClosed ? " is-copilot-closed" : "") +
        (state.activeView === "copilot" ? " is-copilot-full" : "")
      }
    >
      {/* ── Collapsible Left Frosted-Glass Sidebar (244px ↔ 72px) ── */}
      <AppSidebar
        sidebarCollapsed={state.sidebarCollapsed}
        onToggleCollapse={() => state.setSidebarCollapsed((prev) => !prev)}
        activeView={state.activeView}
        onNavigate={state.navigateTo}
        onOpenManualDrawer={() => state.setManualDrawerOpen(true)}
        budgetsCount={state.budgets?.length ?? 0}
        activeSubscriptionsCount={state.activeSubscriptionsCount}
        entriesCount={state.currentOverview?.entries.length ?? 0}
        pendingDocsCount={state.pendingDocs.length}
        totalDocsCount={state.documents?.length ?? 0}
        taxonomyIsCustom={state.taxonomyIsCustom}
        recordedMonths={state.recordedMonths}
        period={state.period}
        onSelectMonth={state.selectMonth}
        authUser={state.authUser}
        authBusy={state.authBusy}
        onOpenAuth={state.onOpenAuth}
        onSwitchToDemo={() => void state.handleSwitchToDemo()}
        onLogout={() => void state.handleLogout()}
        meta={state.meta}
      />

      {/* ── Center Workspace Column ── */}
      <div className="app-main-col">
        <CommandBar
          activeView={state.activeView}
          taxonomyCount={state.taxonomy.length}
          taxonomyIsCustom={state.taxonomyIsCustom}
          activeSubscriptionsCount={state.activeSubscriptionsCount}
          subscriptionsData={state.subscriptionsData}
          activePeriodLabel={state.activePeriodLabel}
          currentOverview={state.currentOverview}
          isRange={Boolean(state.bounds?.isRange)}
          month={state.month}
          activeCurrency={state.activeCurrency}
          fxRates={state.fxRates}
          fxPopoverOpen={state.fxPopoverOpen}
          fxPopoverAlign={state.fxPopoverAlign}
          fxPopoverPresence={state.fxPopoverPresence}
          fxPopoverRef={state.fxPopoverRef}
          fxTriggerBtnRef={state.fxTriggerBtnRef}
          onToggleFxPopover={() => {
            state.setMobileAccountOpen(false);
            state.setFxPopoverOpen((prev) => !prev);
          }}
          onCloseFxPopover={() => state.setFxPopoverOpen(false)}
          isCompactViewport={state.isCompactViewport}
          period={state.period}
          monthValid={state.monthValid}
          recordedMonths={state.recordedMonths}
          onSelectMonth={state.selectMonth}
          onChangePeriod={state.changePeriod}
          onTriggerQuickUpload={state.triggerQuickUpload}
          showRightDock={state.showRightDock}
          copilotMinimized={state.copilotMinimized}
          onExpandCopilot={() => state.setCopilotMinimized(false)}
          mobileAccountOpen={state.mobileAccountOpen}
          mobileAccountPresence={state.mobileAccountPresence}
          mobileAccountRef={state.mobileAccountRef}
          onToggleMobileAccount={() => {
            state.setFxPopoverOpen(false);
            state.setMobileAccountOpen((prev) => !prev);
          }}
          onCloseMobileAccount={() => state.setMobileAccountOpen(false)}
          authUser={state.authUser}
          authBusy={state.authBusy}
          onOpenAuth={state.onOpenAuth}
          onSwitchToDemo={() => void state.handleSwitchToDemo()}
          onLogout={() => void state.handleLogout()}
          onOpenManualDrawer={() => state.setManualDrawerOpen(true)}
          onNavigate={state.navigateTo}
        />

        <main className="workspace" id="main" tabIndex={-1}>
          {state.isCompactViewport &&
            state.activeView !== "settings" &&
            state.activeView !== "subscriptions" && (
              <MobilePeriodStrip
                period={state.period}
                monthValid={state.monthValid}
                recordedMonths={state.recordedMonths}
                month={state.month}
                isRange={Boolean(state.bounds?.isRange)}
                onSelectMonth={state.selectMonth}
                onChangePeriod={state.changePeriod}
                onTriggerQuickUpload={state.triggerQuickUpload}
              />
            )}

          {state.overviewError && (
            <div className="msg-error" role="alert">
              <span>{state.overviewError} </span>
              {state.overviewErrorStatus === 401 && state.onOpenAuth ? (
                <button
                  className="text-link-btn"
                  type="button"
                  onClick={() => state.onOpenAuth?.("login")}
                >
                  Sign in
                </button>
              ) : (
                <button className="text-link-btn" type="button" onClick={state.retryOverview}>
                  Retry
                </button>
              )}
            </div>
          )}

          {/* ── Conditional Full-Width Draft Review Panel (Available across views) ── */}
          {state.activeReviewDoc && (
            <section className="card review-card" aria-label="Review extracted draft">
              <div className="card-head">
                <div className="card-title-group">
                  <h2>Review draft · {state.activeReviewDoc.filename}</h2>
                </div>
                <button
                  className="btn btn-ghost"
                  type="button"
                  disabled={state.reviewing}
                  onClick={() => state.setReviewId(null)}
                >
                  Close review
                </button>
              </div>
              {state.reviewError && (
                <p className="msg-error" role="alert">
                  {state.reviewError}
                </p>
              )}
              <ReviewForm
                key={state.activeReviewDoc.id}
                document={state.activeReviewDoc}
                currency={state.activeCurrency}
                fxRates={state.fxRates}
                taxonomy={state.taxonomy}
                busy={state.reviewing || state.uploading}
                onOpenSettings={state.openSettingsView}
                onReview={(decision, draft) =>
                  void state.review(state.activeReviewDoc!.id, decision, draft)
                }
              />
            </section>
          )}

          {/* ── View Stage: Dedicated Views with viewEnter Transition ── */}
          <div key={state.activeView} className="view-stage">
            {state.activeView === "overview" && (
              <OverviewView
                authUser={state.authUser}
                meta={state.meta}
                currentOverview={state.currentOverview}
                overviewError={state.overviewError}
                net={state.net}
                unpaid={state.unpaid}
                kpiStats={state.kpiStats}
                activeCurrency={state.activeCurrency}
                fxRates={state.fxRates}
                activeStartDate={state.activeStartDate}
                activeEndDate={state.activeEndDate}
                activePeriodLabel={state.activePeriodLabel}
                month={state.month}
                taxonomy={state.taxonomy}
                categoryFilter={state.categoryFilter}
                onSelectCategory={state.setCategoryFilter}
                analyticsCollapsed={state.analyticsCollapsed}
                onToggleAnalyticsCollapse={() => state.setAnalyticsCollapsed((prev) => !prev)}
                recentEntries={state.recentEntries}
                entryActionError={state.entryActionError}
                markingPaidId={state.markingPaidId}
                onQuickMarkPaid={(entry) => void state.handleQuickMarkPaid(entry)}
                onOpenInspector={state.openInspector}
                onNavigate={state.navigateTo}
                onFilterTransactions={(filter) => {
                  state.setCategoryFilter(null);
                  state.setEntryFilter(filter);
                  state.navigateTo("transactions");
                }}
                onTriggerQuickUpload={state.triggerQuickUpload}
                onOpenManualDrawer={() => state.setManualDrawerOpen(true)}
                uploadCardProps={sharedUploadCardProps}
              />
            )}

            {state.activeView === "budgets" && (
              <div id="budgets" className="budgets-view-stage">
                {state.budgetsError && (
                  <LoadError message={state.budgetsError} onRetry={state.retryBudgets} />
                )}
                {state.currentOverview ? (
                  <BudgetPanel
                    overview={state.currentOverview}
                    budgets={state.budgets}
                    selectedCategory={state.categoryFilter}
                    taxonomy={state.taxonomy}
                    onSelectCategory={(next) => {
                      state.setCategoryFilter(next);
                      if (next) {
                        state.setActiveView("transactions");
                      }
                    }}
                    onSaveBudgets={state.saveBudgets}
                    onOpenSettings={state.openSettingsView}
                  />
                ) : (
                  !state.overviewError && <SkeletonBudgets />
                )}
              </div>
            )}

            {state.activeView === "subscriptions" && (
              <SubscriptionsPanel
                data={state.subscriptionsData}
                loading={state.subscriptionsLoading}
                error={state.subscriptionsError}
                currency={state.activeCurrency}
                fxRates={state.fxRates}
                taxonomy={state.taxonomy}
                onRefresh={state.refreshAll}
                onOpenSettings={state.openSettingsView}
              />
            )}

            {state.activeView === "transactions" && (
              <TransactionsView
                currentOverview={state.currentOverview}
                overviewError={state.overviewError}
                filteredEntries={state.filteredEntries}
                visibleEntries={state.visibleEntries}
                filteredTxStats={state.filteredTxStats}
                activeCurrency={state.activeCurrency}
                fxRates={state.fxRates}
                activePeriodLabel={state.activePeriodLabel}
                activeEndDate={state.activeEndDate}
                month={state.month}
                taxonomy={state.taxonomy}
                entryFilter={state.entryFilter}
                onSetEntryFilter={state.setEntryFilter}
                onToggleEntryFilter={(target) =>
                  state.setEntryFilter((prev) => (prev === target ? "all" : target))
                }
                entrySort={state.entrySort}
                onSetEntrySort={state.setEntrySort}
                categoryFilter={state.categoryFilter}
                onSetCategoryFilter={state.setCategoryFilter}
                availableCategories={state.availableCategories}
                searchQuery={state.searchQuery}
                onSetSearchQuery={state.setSearchQuery}
                activeSubscriptionsCount={state.activeSubscriptionsCount}
                entryActionError={state.entryActionError}
                markingPaidId={state.markingPaidId}
                onQuickMarkPaid={(entry) => void state.handleQuickMarkPaid(entry)}
                onOpenInspector={state.openInspector}
                onNavigate={state.navigateTo}
                onOpenManualDrawer={() => state.setManualDrawerOpen(true)}
                onExportCsv={state.handleExportCsv}
                onResetFilters={() => {
                  state.setEntryFilter("all");
                  state.setCategoryFilter(null);
                  state.setSearchQuery("");
                }}
                onLoadMoreEntries={() => state.setEntriesVisibleCount((c) => c + PAGE_SIZE)}
                onShowAllEntries={() => state.setEntriesVisibleCount(state.filteredEntries.length)}
                onShowLessEntries={() => state.setEntriesVisibleCount(PAGE_SIZE)}
              />
            )}

            {state.activeView === "documents" && (
              <DocumentsView
                documents={state.documents}
                filteredDocuments={state.filteredDocuments}
                visibleDocuments={state.visibleDocuments}
                docVaultStats={state.docVaultStats}
                docStatusFilter={state.docStatusFilter}
                onSetDocStatusFilter={state.setDocStatusFilter}
                documentsError={state.documentsError}
                documentsErrorStatus={state.documentsErrorStatus}
                onOpenAuth={state.onOpenAuth}
                onRetryDocuments={state.retryDocuments}
                month={state.month}
                reviewing={state.reviewing}
                uploading={state.uploading}
                onSelectMonth={state.selectMonth}
                onNavigate={state.navigateTo}
                onOpenInspector={state.openInspector}
                onOpenReview={(docId) => {
                  state.setReviewError("");
                  state.setReviewId(docId);
                }}
                onLoadMoreDocuments={() => state.setDocsVisibleCount((c) => c + PAGE_SIZE)}
                onShowAllDocuments={() =>
                  state.setDocsVisibleCount(state.filteredDocuments.length)
                }
                onShowLessDocuments={() => state.setDocsVisibleCount(PAGE_SIZE)}
                uploadCardProps={sharedUploadCardProps}
              />
            )}

            {state.activeView === "copilot" && (
              <CopilotPanel variant="full" minimized={false} {...state.sharedCopilotProps} />
            )}

            {state.activeView === "settings" && (
              <>
                {state.taxonomyError && (
                  <LoadError message={state.taxonomyError} onRetry={state.retryTaxonomy} />
                )}
                <SettingsPanel
                  taxonomy={state.taxonomy}
                  isCustom={state.taxonomyIsCustom}
                  taxonomyLoaded={state.taxonomyLoaded}
                  currency={state.activeCurrency}
                  authUser={state.authUser}
                  onSaveTaxonomy={state.saveCategoryTaxonomy}
                  onResetTaxonomy={state.resetCategoryTaxonomy}
                />
              </>
            )}
          </div>
        </main>

        <footer className="saas-footer">
          <p>Local-first storage. Originals stay in S3 and totals stay in PostgreSQL.</p>
          <p>Local-first ledger · Verified SQL totals</p>
        </footer>
      </div>

      {/* ── Sculpted 5-Icon Floating Bottom Pill Dock (<= 1024px) ── */}
      <MobileDock
        activeView={state.activeView}
        pendingDocsCount={state.pendingDocs.length}
        onNavigate={state.navigateTo}
      />

      {/* ── Docked Right Frosted-Glass AI Copilot Panel (Desktop >= 1180px; stacks cleanly below on < 1180px) ── */}
      {state.showRightDock && (
        <CopilotPanel
          variant="docked"
          minimized={state.copilotMinimized}
          {...state.sharedCopilotProps}
        />
      )}

      <EntryInspectorDrawer
        open={Boolean(state.inspectorTarget)}
        documentId={state.inspectorTarget?.documentId ?? ""}
        filename={state.inspectorTarget?.filename ?? ""}
        entry={state.inspectorTarget?.entry ?? null}
        excerpt={state.inspectorTarget?.excerpt ?? null}
        sourceText={state.inspectorTarget?.sourceText ?? null}
        subtitle={state.inspectorTarget?.subtitle ?? null}
        initialTab={state.inspectorTarget?.initialTab ?? "document"}
        currency={state.activeCurrency}
        fxRates={state.fxRates}
        taxonomy={state.taxonomy}
        onOpenSettings={state.openSettingsView}
        onClose={() => state.setInspectorTarget(null)}
        onUpdated={(updatedEntry) => {
          state.setInspectorTarget((prev) => (prev ? { ...prev, entry: updatedEntry } : null));
          state.refreshAll();
        }}
        onDeleted={() => {
          state.setInspectorTarget(null);
          state.refreshAll();
        }}
      />

      <ManualEntryDrawer
        open={state.manualDrawerOpen}
        currency={state.activeCurrency}
        fxRates={state.fxRates}
        defaultMonth={state.monthValid && state.month ? state.month : localMonth()}
        taxonomy={state.taxonomy}
        onOpenSettings={state.openSettingsView}
        onClose={() => state.setManualDrawerOpen(false)}
        onCreated={(created) => {
          state.setManualDrawerOpen(false);
          state.refreshAll();
          const createdMonth = (created.paid_on ?? created.issued_on)?.slice(0, 7) ?? null;
          if (createdMonth && monthPattern.test(createdMonth) && createdMonth !== state.month) {
            state.setJumpMonth(createdMonth);
            state.setUploadMessage("Manual entry saved to " + monthLabel(createdMonth) + ".");
          } else {
            state.setUploadMessage("Manual entry saved to the ledger.");
          }
        }}
      />
    </div>
  );
}

"use client";

import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type Dispatch,
  type ReactNode,
  type SetStateAction,
} from "react";

import { CommandBar } from "./dashboard/command-bar";
import { CopilotPanel } from "./dashboard/copilot-panel";
import { monthPattern } from "./dashboard/helpers";
import { MobileDock, MobilePeriodStrip } from "./dashboard/mobile-dock";
import { useCopilotPanelProps } from "./dashboard/screens";
import { AppSidebar } from "./dashboard/sidebar";
import { AccountProvider, useAccount, type AccountProviderProps } from "./dashboard/state/account";
import { BudgetsProvider } from "./dashboard/state/budgets";
import { CopilotProvider } from "./dashboard/state/copilot";
import { DocumentsProvider, useDocuments } from "./dashboard/state/documents";
import { EntriesProvider } from "./dashboard/state/entries";
import { OverviewProvider, useOverview } from "./dashboard/state/overview";
import { PanelsProvider, usePanels } from "./dashboard/state/panels";
import { RouteProvider, useWorkspaceRoute } from "./dashboard/state/route";
import { SubscriptionsProvider } from "./dashboard/state/subscriptions";
import { SyncProvider, useWorkspaceSync } from "./dashboard/state/sync";
import { TaxonomyProvider, useTaxonomy } from "./dashboard/state/taxonomy";
import { UploadProvider, useUpload } from "./dashboard/state/upload";
import type { DashboardProps, WorkspaceLayout } from "./dashboard/types";
import { CLEARED_FILTERS } from "./dashboard/workspace-url";
import { EntryInspectorDrawer, ManualEntryDrawer } from "./entry-drawer";
import { localMonth, monthLabel } from "@/lib/ledger";
import { ReviewForm } from "./review-form";

export type { DashboardProps };

const INITIAL_LAYOUT: WorkspaceLayout = {
  userChangedMonth: false,
  sidebarCollapsed: false,
  copilotMinimized: false,
  analyticsCollapsed: false,
  uploadCollapsed: false,
  entrySort: "newest",
};

export function Dashboard(props: DashboardProps) {
  return (
    <RouteProvider>
      <AccountScope {...props} />
    </RouteProvider>
  );
}

function AccountScope({ initialMonth, children, ...account }: DashboardProps) {
  const { replaceQuery } = useWorkspaceRoute();
  const [layout, setLayout] = useState(INITIAL_LAYOUT);
  const accountKey = account.authUser?.id ?? "anonymous";
  const previousAccountRef = useRef(accountKey);

  // Filters belong to the account that set them; the view, period and panels stay.
  useEffect(() => {
    if (previousAccountRef.current === accountKey) return;
    previousAccountRef.current = accountKey;
    replaceQuery(CLEARED_FILTERS);
  }, [accountKey, replaceQuery]);

  const markUserChangedMonth = useCallback(
    () =>
      setLayout((prev) => (prev.userChangedMonth ? prev : { ...prev, userChangedMonth: true })),
    [],
  );

  // A fresh workspace per account leaves nothing from the previous one behind, while the
  // layout kept out here means switching account keeps the view, period and panels.
  return (
    <WorkspaceProviders
      key={accountKey}
      {...account}
      authUser={account.authUser ?? null}
      initialMonth={initialMonth}
      layout={layout}
      onLayoutChange={setLayout}
      onUserChangedMonth={markUserChangedMonth}
    >
      <WorkspaceShell>{children}</WorkspaceShell>
    </WorkspaceProviders>
  );
}

type WorkspaceProvidersProps = Omit<AccountProviderProps, "children"> & {
  initialMonth: string;
  layout: WorkspaceLayout;
  onLayoutChange: Dispatch<SetStateAction<WorkspaceLayout>>;
  onUserChangedMonth: () => void;
  children: ReactNode;
};

// Each provider holds one domain; a change re-renders that provider's consumers, not the tree.
function WorkspaceProviders({
  initialMonth,
  layout,
  onLayoutChange,
  onUserChangedMonth,
  children,
  ...account
}: WorkspaceProvidersProps) {
  return (
    <SyncProvider>
      <AccountProvider {...account}>
        <TaxonomyProvider>
          <BudgetsProvider>
            <SubscriptionsProvider>
              <OverviewProvider
                initialMonth={initialMonth}
                userChangedMonth={layout.userChangedMonth}
                onUserChangedMonth={onUserChangedMonth}
              >
                <DocumentsProvider>
                  <PanelsProvider layout={layout} onLayoutChange={onLayoutChange}>
                    <CopilotProvider>
                      <UploadProvider>
                        <EntriesProvider>{children}</EntriesProvider>
                      </UploadProvider>
                    </CopilotProvider>
                  </PanelsProvider>
                </DocumentsProvider>
              </OverviewProvider>
            </SubscriptionsProvider>
          </BudgetsProvider>
        </TaxonomyProvider>
      </AccountProvider>
    </SyncProvider>
  );
}

function ReviewCard() {
  const { activeReviewDoc, setReviewId } = useDocuments();
  const upload = useUpload();
  const { activeCurrency, fxRates } = useOverview();
  const { taxonomy } = useTaxonomy();
  const { openSettings } = usePanels();
  if (!activeReviewDoc) return null;
  return (
    <section className="card review-card" aria-label="Review extracted draft">
      <div className="card-head">
        <div className="card-title-group">
          <h2>Review draft · {activeReviewDoc.filename}</h2>
        </div>
        <button
          className="btn btn-ghost"
          type="button"
          disabled={upload.reviewing}
          onClick={() => setReviewId(null)}
        >
          Close review
        </button>
      </div>
      {upload.reviewError && (
        <p className="msg-error" role="alert">
          {upload.reviewError}
        </p>
      )}
      <ReviewForm
        key={activeReviewDoc.id}
        document={activeReviewDoc}
        currency={activeCurrency}
        fxRates={fxRates}
        taxonomy={taxonomy}
        busy={upload.reviewing || upload.uploading}
        onOpenSettings={openSettings}
        onReview={(decision, draft) => upload.review(activeReviewDoc.id, decision, draft)}
      />
    </section>
  );
}

function OverviewErrorBanner() {
  const { overviewError, overviewErrorStatus, retryOverview } = useOverview();
  const { onOpenAuth } = useAccount();
  if (!overviewError) return null;
  return (
    <div className="msg-error" role="alert">
      <span>{overviewError} </span>
      {overviewErrorStatus === 401 && onOpenAuth ? (
        <button className="text-link-btn" type="button" onClick={() => onOpenAuth("login")}>
          Sign in
        </button>
      ) : (
        <button className="text-link-btn" type="button" onClick={retryOverview}>
          Retry
        </button>
      )}
    </div>
  );
}

function WorkspaceDrawers() {
  const { refreshAll } = useWorkspaceSync();
  const overview = useOverview();
  const { taxonomy } = useTaxonomy();
  const panels = usePanels();
  const { setUploadMessage } = useUpload();
  const target = panels.inspectorTarget;
  return (
    <>
      <EntryInspectorDrawer
        open={Boolean(target)}
        documentId={target?.documentId ?? ""}
        filename={target?.filename ?? ""}
        entry={target?.entry ?? null}
        excerpt={target?.excerpt ?? null}
        sourceText={target?.sourceText ?? null}
        subtitle={target?.subtitle ?? null}
        initialTab={target?.initialTab ?? "document"}
        currency={overview.activeCurrency}
        fxRates={overview.fxRates}
        taxonomy={taxonomy}
        onOpenSettings={panels.openSettings}
        onClose={() => panels.setInspectorTarget(null)}
        onUpdated={(updatedEntry) => {
          panels.setInspectorTarget((prev) => (prev ? { ...prev, entry: updatedEntry } : null));
          refreshAll();
        }}
        onDeleted={() => {
          panels.setInspectorTarget(null);
          refreshAll();
        }}
      />

      <ManualEntryDrawer
        open={panels.manualDrawerOpen}
        currency={overview.activeCurrency}
        fxRates={overview.fxRates}
        defaultMonth={overview.monthValid && overview.month ? overview.month : localMonth()}
        taxonomy={taxonomy}
        onOpenSettings={panels.openSettings}
        onClose={() => panels.setManualDrawerOpen(false)}
        onCreated={(created) => {
          panels.setManualDrawerOpen(false);
          refreshAll();
          const createdMonth = (created.paid_on ?? created.issued_on)?.slice(0, 7) ?? null;
          if (createdMonth && monthPattern.test(createdMonth) && createdMonth !== overview.month) {
            overview.setJumpMonth(createdMonth);
            setUploadMessage("Manual entry saved to " + monthLabel(createdMonth) + ".");
          } else {
            setUploadMessage("Manual entry saved to the ledger.");
          }
        }}
      />
    </>
  );
}

function DockedCopilot() {
  const { copilotMinimized } = usePanels();
  return <CopilotPanel variant="docked" minimized={copilotMinimized} {...useCopilotPanelProps()} />;
}

function WorkspaceShell({ children }: { children: ReactNode }) {
  const { view } = useWorkspaceRoute();
  const overview = useOverview();
  const { recordedMonths } = useDocuments();
  const { triggerQuickUpload } = useUpload();
  const panels = usePanels();
  const showRightDock = view !== "copilot";
  const rightDockClosed = !showRightDock || panels.copilotMinimized;
  const { setCopilotMinimized } = panels;

  // Every view opens at the top, and opening Copilot also expands its dock for later.
  useEffect(() => {
    window.scrollTo({ top: 0, behavior: "instant" as ScrollBehavior });
    if (view === "copilot") setCopilotMinimized(false);
  }, [view, setCopilotMinimized]);

  return (
    <div
      className={
        "app-frame" +
        (panels.sidebarCollapsed ? " is-sidebar-collapsed" : "") +
        (rightDockClosed ? " is-copilot-closed" : "") +
        (view === "copilot" ? " is-copilot-full" : "")
      }
    >
      <AppSidebar />

      <div className="app-main-col">
        <CommandBar showRightDock={showRightDock} />

        <main className="workspace" id="main" tabIndex={-1}>
          {panels.isCompactViewport && view !== "settings" && view !== "subscriptions" && (
            <MobilePeriodStrip
              period={overview.period}
              monthValid={overview.monthValid}
              recordedMonths={recordedMonths}
              month={overview.month}
              isRange={Boolean(overview.bounds?.isRange)}
              onSelectMonth={overview.selectMonth}
              onChangePeriod={overview.changePeriod}
              onTriggerQuickUpload={triggerQuickUpload}
            />
          )}

          <OverviewErrorBanner />
          <ReviewCard />

          <div key={view} className="view-stage">
            {children}
          </div>
        </main>

        <footer className="saas-footer">
          <p>Local-first storage. Originals stay in S3 and totals stay in PostgreSQL.</p>
          <p>Local-first ledger · Verified SQL totals</p>
        </footer>
      </div>

      <MobileDock />

      {showRightDock && <DockedCopilot />}

      <WorkspaceDrawers />
    </div>
  );
}

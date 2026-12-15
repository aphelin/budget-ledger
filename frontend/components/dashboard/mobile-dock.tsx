"use client";

import { DateRangePicker } from "../date-range-picker";
import type { PeriodSelection } from "@/lib/ledger";
import {
  BudgetsNavIcon,
  CopilotNavIcon,
  DocumentsNavIcon,
  OverviewNavIcon,
  TransactionsNavIcon,
} from "../nav-icons";
import type { WorkspaceView } from "./types";

export type MobilePeriodStripProps = {
  period: PeriodSelection;
  monthInput: string;
  monthValid: boolean;
  recordedMonths: string[];
  month: string;
  isRange: boolean;
  onSelectMonth: (nextMonth: string) => void;
  onChangePeriod: (nextPeriod: PeriodSelection) => void;
  onTriggerQuickUpload: () => void;
};

export function MobilePeriodStrip({
  period,
  monthInput,
  monthValid,
  recordedMonths,
  month,
  isRange,
  onSelectMonth,
  onChangePeriod,
  onTriggerQuickUpload,
}: MobilePeriodStripProps) {
  return (
    <div className="mobile-period-strip" aria-label="Period and quick upload">
      <div className="mobile-period-picker-wrap">
        <DateRangePicker
          period={period}
          monthInput={monthInput}
          monthValid={monthValid}
          recordedMonths={recordedMonths}
          onSelectMonth={onSelectMonth}
          onChangePeriod={onChangePeriod}
        />
      </div>
      <button
        className="btn btn-dark mobile-upload-btn"
        type="button"
        onClick={onTriggerQuickUpload}
      >
        <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
          <path
            d="M8 3.25v9.5M3.25 8h9.5"
            stroke="currentColor"
            strokeWidth="1.85"
            strokeLinecap="round"
          />
        </svg>
        <span className="mobile-upload-full">Upload receipt</span>
        <span className="mobile-upload-short" aria-hidden="true">
          Upload
        </span>
      </button>
      {isRange && (
        <button
          type="button"
          className="mobile-range-reset-pill"
          onClick={() => onSelectMonth(month)}
        >
          Reset range
        </button>
      )}
    </div>
  );
}

export type MobileDockProps = {
  activeView: WorkspaceView;
  pendingDocsCount: number;
  onNavigate: (view: WorkspaceView) => void;
};

const MOBILE_TABS = [
  { id: "overview", shortLabel: "Overview", ariaLabel: "Overview" },
  { id: "budgets", shortLabel: "Budgets", ariaLabel: "Budgets" },
  { id: "transactions", shortLabel: "Ledger", ariaLabel: "Transactions" },
  { id: "documents", shortLabel: "Vault", ariaLabel: "Documents" },
  { id: "copilot", shortLabel: "Copilot", ariaLabel: "AI Copilot" },
] as const;

export function MobileDock({ activeView, pendingDocsCount, onNavigate }: MobileDockProps) {
  return (
    <nav className="mobile-strip" aria-label="Workspace views">
      {MOBILE_TABS.map((item) => {
        const isActive = activeView === item.id;
        return (
          <button
            key={item.id}
            type="button"
            className={"mobile-tab" + (isActive ? " is-active" : "")}
            aria-current={isActive ? "page" : undefined}
            aria-label={item.ariaLabel}
            onClick={() => onNavigate(item.id)}
          >
            <span className="mobile-tab-icon" aria-hidden="true">
              {item.id === "overview" && <OverviewNavIcon size={19} />}
              {item.id === "budgets" && <BudgetsNavIcon size={19} />}
              {item.id === "transactions" && <TransactionsNavIcon size={19} />}
              {item.id === "documents" && <DocumentsNavIcon size={19} />}
              {item.id === "copilot" && <CopilotNavIcon size={19} />}
              {item.id === "documents" && pendingDocsCount > 0 && (
                <span className="mobile-tab-dot" />
              )}
            </span>
            <span
              className="mobile-tab-label"
              aria-hidden={item.shortLabel !== item.ariaLabel ? true : undefined}
            >
              {item.shortLabel}
            </span>
            {item.shortLabel !== item.ariaLabel && (
              <span className="sr-only">{item.ariaLabel}</span>
            )}
          </button>
        );
      })}
    </nav>
  );
}

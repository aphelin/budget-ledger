"use client";

import { useEffect, useMemo, useRef, useState } from "react";

import {
  localMonth,
  monthLabel,
  periodBounds,
  shiftIsoDate,
  shiftMonth,
  shiftPeriod,
  shortDate,
  todayIso,
  type PeriodSelection,
} from "@/lib/ledger";
import { CalendarTriggerIcon } from "./nav-icons";
import { useAnimatedPresence } from "./use-animated-presence";

export type DateRangePickerProps = {
  period: PeriodSelection;
  monthInput: string;
  monthValid: boolean;
  recordedMonths: string[];
  onSelectMonth: (month: string) => void;
  onChangePeriod: (period: PeriodSelection) => void;
};

type PickerTab = "months" | "days";

const MONTH_ABBRS = [
  "Jan",
  "Feb",
  "Mar",
  "Apr",
  "May",
  "Jun",
  "Jul",
  "Aug",
  "Sep",
  "Oct",
  "Nov",
  "Dec",
] as const;

const WEEKDAYS = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"] as const;

type DayCell = {
  iso: string;
  day: number;
  outside: boolean;
};

function formatUtcIso(date: Date): string {
  return (
    date.getUTCFullYear() +
    "-" +
    String(date.getUTCMonth() + 1).padStart(2, "0") +
    "-" +
    String(date.getUTCDate()).padStart(2, "0")
  );
}

function buildCalendarDays(viewMonth: string): DayCell[] {
  const year = Number(viewMonth.slice(0, 4));
  const monthIdx = Number(viewMonth.slice(5, 7)) - 1;
  const firstDay = new Date(Date.UTC(year, monthIdx, 1));
  const leadingOffset = (firstDay.getUTCDay() + 6) % 7;
  const daysInMonth = new Date(Date.UTC(year, monthIdx + 1, 0)).getUTCDate();
  const totalCells = Math.ceil((leadingOffset + daysInMonth) / 7) * 7;

  const cells: DayCell[] = [];
  for (let i = 0; i < totalCells; i += 1) {
    const cellDate = new Date(Date.UTC(year, monthIdx, 1 - leadingOffset + i));
    cells.push({
      iso: formatUtcIso(cellDate),
      day: cellDate.getUTCDate(),
      outside: cellDate.getUTCMonth() !== monthIdx,
    });
  }
  return cells;
}

function formatFullDateLabel(iso: string): string {
  const date = new Date(iso + "T12:00:00Z");
  if (!Number.isFinite(date.getTime())) return iso;
  return new Intl.DateTimeFormat("en-US", {
    month: "long",
    day: "numeric",
    year: "numeric",
    timeZone: "UTC",
  }).format(date);
}

function currentQuarterRange(todayMonth: string): PeriodSelection {
  const year = todayMonth.slice(0, 4);
  const monthNum = Number(todayMonth.slice(5, 7));
  const quarterStart = Math.floor((monthNum - 1) / 3) * 3 + 1;
  const quarterEnd = quarterStart + 2;
  return {
    mode: "months",
    startMonth: `${year}-${String(quarterStart).padStart(2, "0")}`,
    endMonth: `${year}-${String(quarterEnd).padStart(2, "0")}`,
  };
}

function samePeriod(a: PeriodSelection, b: PeriodSelection): boolean {
  if (a.mode !== b.mode) return false;
  if (a.mode === "month" && b.mode === "month") return a.month === b.month;
  if (a.mode === "months" && b.mode === "months") {
    return a.startMonth === b.startMonth && a.endMonth === b.endMonth;
  }
  if (a.mode === "days" && b.mode === "days") {
    return a.startDate === b.startDate && a.endDate === b.endDate;
  }
  return false;
}

export function DateRangePicker({
  period,
  monthInput,
  monthValid,
  recordedMonths,
  onSelectMonth,
  onChangePeriod,
}: DateRangePickerProps) {
  const bounds = useMemo(() => periodBounds(period), [period]);
  const recordedSet = useMemo(() => new Set(recordedMonths), [recordedMonths]);

  const [open, setOpen] = useState(false);
  const [tab, setTab] = useState<PickerTab>("months");
  const [viewYear, setViewYear] = useState<number>(() => Number(bounds.month.slice(0, 4)) || new Date().getFullYear());
  const [viewMonth, setViewMonth] = useState<string>(bounds.month);

  const [draftStartMonth, setDraftStartMonth] = useState<string | null>(null);
  const [draftEndMonth, setDraftEndMonth] = useState<string | null>(null);
  const [hoverMonth, setHoverMonth] = useState<string | null>(null);

  const [draftStartDate, setDraftStartDate] = useState<string | null>(null);
  const [draftEndDate, setDraftEndDate] = useState<string | null>(null);
  const [hoverDate, setHoverDate] = useState<string | null>(null);

  const rootRef = useRef<HTMLDivElement | null>(null);
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const [alignLeft, setAlignLeft] = useState(false);
  const presence = useAnimatedPresence(open, 165);

  useEffect(() => {
    if (!open) return;

    function updateAlignment() {
      const root = rootRef.current;
      if (!root || typeof window === "undefined") return;
      const vw = window.innerWidth;
      if (vw <= 1024) {
        setAlignLeft(false);
        return;
      }
      const rect = root.getBoundingClientRect();
      const popWidth = Math.min(364, vw - 24);
      const sidebar = document.querySelector<HTMLElement>(".app-sidebar");
      const sidebarRect = sidebar ? sidebar.getBoundingClientRect() : null;
      const minLeft =
        sidebarRect && sidebarRect.width > 1 && sidebarRect.right > 0
          ? sidebarRect.right + 12
          : 12;
      setAlignLeft(rect.right - popWidth < minLeft);
    }

    updateAlignment();

    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setOpen(false);
        triggerRef.current?.focus();
      }
    }

    function handlePointerDown(event: MouseEvent) {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    }

    window.addEventListener("keydown", handleKeyDown);
    window.addEventListener("resize", updateAlignment);
    document.addEventListener("mousedown", handlePointerDown);
    return () => {
      window.removeEventListener("keydown", handleKeyDown);
      window.removeEventListener("resize", updateAlignment);
      document.removeEventListener("mousedown", handlePointerDown);
    };
  }, [open]);

  function openPopover() {
    const activeBounds = periodBounds(period);
    setTab(period.mode === "days" ? "days" : "months");
    setViewYear(Number(activeBounds.month.slice(0, 4)) || new Date().getFullYear());
    setViewMonth(activeBounds.month);

    if (period.mode === "month") {
      setDraftStartMonth(period.month);
      setDraftEndMonth(period.month);
    } else if (period.mode === "months") {
      setDraftStartMonth(period.startMonth);
      setDraftEndMonth(period.endMonth);
    } else {
      setDraftStartMonth(activeBounds.startDate.slice(0, 7));
      setDraftEndMonth(activeBounds.endDate.slice(0, 7));
    }

    setDraftStartDate(activeBounds.startDate);
    setDraftEndDate(activeBounds.endDate);
    setHoverMonth(null);
    setHoverDate(null);
    setOpen(true);
  }

  function handleToggle() {
    if (open) {
      setOpen(false);
    } else {
      openPopover();
    }
  }

  function applyPeriod(next: PeriodSelection) {
    onChangePeriod(next);
    setOpen(false);
  }

  function handleStepPeriod(delta: number) {
    const next = shiftPeriod(period, delta);
    setOpen(false);
    setDraftStartMonth(null);
    setDraftEndMonth(null);
    setHoverMonth(null);
    setDraftStartDate(null);
    setDraftEndDate(null);
    setHoverDate(null);
    onChangePeriod(next);
  }

  function handleMonthCellClick(ym: string) {
    if (!draftStartMonth || draftEndMonth !== null) {
      setDraftStartMonth(ym);
      setDraftEndMonth(null);
      setHoverMonth(null);
      return;
    }

    if (ym === draftStartMonth) {
      applyPeriod({ mode: "month", month: ym });
      return;
    }

    const [startMonth, endMonth] = draftStartMonth <= ym ? [draftStartMonth, ym] : [ym, draftStartMonth];
    setDraftStartMonth(startMonth);
    setDraftEndMonth(endMonth);
    applyPeriod({ mode: "months", startMonth, endMonth });
  }

  function handleApplyMonthsDraft() {
    if (!draftStartMonth) return;
    if (!draftEndMonth || draftEndMonth === draftStartMonth) {
      applyPeriod({ mode: "month", month: draftStartMonth });
      return;
    }
    const [startMonth, endMonth] =
      draftStartMonth <= draftEndMonth ? [draftStartMonth, draftEndMonth] : [draftEndMonth, draftStartMonth];
    applyPeriod({ mode: "months", startMonth, endMonth });
  }

  function handleDayCellClick(iso: string) {
    if (!draftStartDate || draftEndDate !== null) {
      setDraftStartDate(iso);
      setDraftEndDate(null);
      setHoverDate(null);
      return;
    }

    const [startDate, endDate] = draftStartDate <= iso ? [draftStartDate, iso] : [iso, draftStartDate];
    setDraftStartDate(startDate);
    setDraftEndDate(endDate);
    setHoverDate(null);
  }

  function handleApplyDaysDraft() {
    if (!draftStartDate) return;
    const end = draftEndDate ?? draftStartDate;
    const [startDate, endDate] = draftStartDate <= end ? [draftStartDate, end] : [end, draftStartDate];
    applyPeriod({ mode: "days", startDate, endDate });
  }

  const isPopoverRendered = presence.mounted;
  const today = isPopoverRendered ? todayIso() : "";
  const thisMonth = isPopoverRendered ? localMonth() : "";

  const presets: { label: string; value: PeriodSelection }[] = isPopoverRendered
    ? [
        { label: "This month", value: { mode: "month", month: thisMonth } },
        {
          label: "Last 30 days",
          value: { mode: "days", startDate: shiftIsoDate(today, -29), endDate: today },
        },
        {
          label: "Last 90 days",
          value: { mode: "days", startDate: shiftIsoDate(today, -89), endDate: today },
        },
        { label: "This quarter", value: currentQuarterRange(thisMonth) },
        {
          label: "Year to date",
          value: { mode: "days", startDate: `${today.slice(0, 4)}-01-01`, endDate: today },
        },
      ]
    : [];

  const [monthHighlightStart, monthHighlightEnd] = useMemo(() => {
    if (!draftStartMonth) return [null, null] as const;
    if (draftEndMonth) {
      return draftStartMonth <= draftEndMonth
        ? ([draftStartMonth, draftEndMonth] as const)
        : ([draftEndMonth, draftStartMonth] as const);
    }
    if (hoverMonth) {
      return draftStartMonth <= hoverMonth
        ? ([draftStartMonth, hoverMonth] as const)
        : ([hoverMonth, draftStartMonth] as const);
    }
    return [draftStartMonth, draftStartMonth] as const;
  }, [draftStartMonth, draftEndMonth, hoverMonth]);

  const [dayHighlightStart, dayHighlightEnd] = useMemo(() => {
    if (!draftStartDate) return [null, null] as const;
    if (draftEndDate) {
      return draftStartDate <= draftEndDate
        ? ([draftStartDate, draftEndDate] as const)
        : ([draftEndDate, draftStartDate] as const);
    }
    if (hoverDate) {
      return draftStartDate <= hoverDate
        ? ([draftStartDate, hoverDate] as const)
        : ([hoverDate, draftStartDate] as const);
    }
    return [draftStartDate, draftStartDate] as const;
  }, [draftStartDate, draftEndDate, hoverDate]);

  const calendarDays = useMemo(
    () => (isPopoverRendered ? buildCalendarDays(viewMonth) : []),
    [isPopoverRendered, viewMonth],
  );

  const monthSummary = useMemo(() => {
    if (!draftStartMonth) return "Pick a start month";
    if (!draftEndMonth) {
      return `${monthLabel(draftStartMonth)}: pick an end month or apply`;
    }
    if (draftStartMonth === draftEndMonth) {
      return monthLabel(draftStartMonth);
    }
    return periodBounds({
      mode: "months",
      startMonth: draftStartMonth,
      endMonth: draftEndMonth,
    }).label;
  }, [draftStartMonth, draftEndMonth]);

  const daySummary = useMemo(() => {
    if (!draftStartDate) return "Pick a start date";
    if (!draftEndDate) {
      return `${shortDate(draftStartDate)}, ${draftStartDate.slice(0, 4)}: pick an end date`;
    }
    return periodBounds({
      mode: "days",
      startDate: draftStartDate,
      endDate: draftEndDate,
    }).label;
  }, [draftStartDate, draftEndDate]);

  const shortMonthDisplay = useMemo(() => {
    if (!monthValid) return "Period";
    if (period.mode === "month") {
      const mIdx = Number(period.month.slice(5, 7)) - 1;
      const abbr = MONTH_ABBRS[mIdx];
      if (abbr) return `${abbr} ${period.month.slice(0, 4)}`;
    }
    return bounds.label;
  }, [monthValid, period, bounds.label]);

  const topRecordedMonths = recordedMonths.slice(0, 4);

  return (
    <div className="date-picker-root" ref={rootRef}>
      <div className={"month-pill" + (open ? " is-open" : "") + (bounds.isRange ? " is-range" : "")}>
        <button
          className="month-step"
          type="button"
          aria-label="Previous period"
          disabled={!monthValid}
          onClick={() => handleStepPeriod(-1)}
        >
          <svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true">
            <path
              d="M9.75 3.5L5.25 8l4.5 4.5"
              stroke="currentColor"
              strokeWidth="1.65"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </svg>
        </button>

        <div className="month-picker-slot">
          <label className="sr-only" htmlFor="month-picker">
            Month
          </label>
          <input
            id="month-picker"
            className="month-sr-input"
            type="month"
            name="month"
            value={monthInput}
            tabIndex={-1}
            aria-invalid={monthInput !== "" && !monthValid}
            onChange={(event) => onSelectMonth(event.target.value)}
          />
          <button
            ref={triggerRef}
            type="button"
            className={"month-trigger-btn" + (open ? " is-open" : "") + (bounds.isRange ? " is-range" : "")}
            aria-expanded={open}
            aria-haspopup="dialog"
            onClick={handleToggle}
          >
            <CalendarTriggerIcon size={15} className="month-trigger-icon" />
            <span className="month-display month-display-full">
              {monthValid ? bounds.label : "Select period"}
            </span>
            <span className="month-display month-display-short" aria-hidden="true">
              {shortMonthDisplay}
            </span>
            <svg
              className="month-trigger-chevron"
              width="14"
              height="14"
              viewBox="0 0 16 16"
              fill="none"
              aria-hidden="true"
            >
              <path
                d="M4.25 6.25L8 10l3.75-3.75"
                stroke="currentColor"
                strokeWidth="1.55"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            </svg>
          </button>
        </div>

        <button
          className="month-step"
          type="button"
          aria-label="Next period"
          disabled={!monthValid}
          onClick={() => handleStepPeriod(1)}
        >
          <svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true">
            <path
              d="M6.25 3.5L10.75 8l-4.5 4.5"
              stroke="currentColor"
              strokeWidth="1.65"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </svg>
        </button>
      </div>

      {presence.mounted && (
        <div
          className={"date-popover" + (alignLeft ? " is-align-left" : "")}
          data-state={presence.state}
          style={presence.state === "closing" ? { pointerEvents: "none" } : undefined}
          role="dialog"
          aria-label="Select date or month range"
        >
          <div className="date-popover-presets" aria-label="Quick presets">
            {presets.map((preset) => {
              const active = samePeriod(period, preset.value);
              return (
                <button
                  key={preset.label}
                  type="button"
                  className={"date-preset-chip" + (active ? " is-active" : "")}
                  aria-pressed={active}
                  onClick={() => applyPeriod(preset.value)}
                >
                  {preset.label}
                </button>
              );
            })}
          </div>

          {topRecordedMonths.length > 0 && (
            <div className="date-popover-recorded" aria-label="Recorded months">
              <span className="date-recorded-label">Recorded</span>
              <div className="date-recorded-list">
                {topRecordedMonths.map((item) => {
                  const active = period.mode === "month" && period.month === item;
                  return (
                    <button
                      key={item}
                      type="button"
                      className={"date-recorded-chip" + (active ? " is-active" : "")}
                      aria-pressed={active}
                      onClick={() => applyPeriod({ mode: "month", month: item })}
                    >
                      {monthLabel(item)}
                    </button>
                  );
                })}
              </div>
            </div>
          )}

          <div className="date-popover-tabs" role="tablist" aria-label="Date range mode">
            <button
              type="button"
              role="tab"
              aria-selected={tab === "months"}
              className={"date-tab" + (tab === "months" ? " is-active" : "")}
              onClick={() => setTab("months")}
            >
              Months
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={tab === "days"}
              className={"date-tab" + (tab === "days" ? " is-active" : "")}
              onClick={() => setTab("days")}
            >
              Days
            </button>
          </div>

          {tab === "months" ? (
            <div className="date-months-panel" role="tabpanel" aria-label="Select month or month range">
              <div className="date-grid-nav">
                <button
                  type="button"
                  className="date-nav-btn"
                  aria-label="Previous year"
                  onClick={() => setViewYear((y) => y - 1)}
                >
                  <svg width="15" height="15" viewBox="0 0 16 16" fill="none" aria-hidden="true">
                    <path
                      d="M9.75 3.5L5.25 8l4.5 4.5"
                      stroke="currentColor"
                      strokeWidth="1.65"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    />
                  </svg>
                </button>
                <span className="date-grid-title">{viewYear}</span>
                <button
                  type="button"
                  className="date-nav-btn"
                  aria-label="Next year"
                  onClick={() => setViewYear((y) => y + 1)}
                >
                  <svg width="15" height="15" viewBox="0 0 16 16" fill="none" aria-hidden="true">
                    <path
                      d="M6.25 3.5L10.75 8l-4.5 4.5"
                      stroke="currentColor"
                      strokeWidth="1.65"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    />
                  </svg>
                </button>
              </div>

              <div
                className="date-months-grid"
                onMouseLeave={() => setHoverMonth(null)}
              >
                {MONTH_ABBRS.map((abbr, index) => {
                  const ym = `${viewYear}-${String(index + 1).padStart(2, "0")}`;
                  const isStart = monthHighlightStart === ym;
                  const isEnd = monthHighlightEnd === ym;
                  const isInRange =
                    monthHighlightStart !== null &&
                    monthHighlightEnd !== null &&
                    ym > monthHighlightStart &&
                    ym < monthHighlightEnd;
                  const hasData = recordedSet.has(ym);
                  const isCurrent = ym === thisMonth;

                  const className = [
                    "date-month-cell",
                    isStart ? "is-range-start" : "",
                    isEnd ? "is-range-end" : "",
                    isInRange ? "is-in-range" : "",
                    hasData ? "has-data" : "",
                    isCurrent ? "is-current" : "",
                  ]
                    .filter(Boolean)
                    .join(" ");

                  return (
                    <button
                      key={ym}
                      type="button"
                      className={className}
                      aria-label={monthLabel(ym) + (hasData ? ", has recorded entries" : "")}
                      aria-pressed={isStart || isEnd || isInRange}
                      onMouseEnter={() => {
                        if (draftStartMonth && draftEndMonth === null) {
                          setHoverMonth(ym);
                        }
                      }}
                      onClick={() => handleMonthCellClick(ym)}
                    >
                      <span>{abbr}</span>
                      {hasData && <span className="date-data-dot" aria-hidden="true" />}
                    </button>
                  );
                })}
              </div>

              <div className="date-popover-foot">
                <span className="date-selection-summary">{monthSummary}</span>
                <div className="date-popover-actions">
                  {draftStartMonth && draftEndMonth === null ? (
                    <button
                      type="button"
                      className="btn btn-brand date-apply-btn"
                      onClick={handleApplyMonthsDraft}
                    >
                      Apply single month
                    </button>
                  ) : (
                    <button
                      type="button"
                      className="btn btn-brand date-apply-btn"
                      disabled={!draftStartMonth}
                      onClick={handleApplyMonthsDraft}
                    >
                      Apply range
                    </button>
                  )}
                </div>
              </div>
            </div>
          ) : (
            <div className="date-days-panel" role="tabpanel" aria-label="Select custom date range">
              <div className="date-grid-nav">
                <button
                  type="button"
                  className="date-nav-btn"
                  aria-label="Previous calendar month"
                  onClick={() => setViewMonth((m) => shiftMonth(m, -1))}
                >
                  <svg width="15" height="15" viewBox="0 0 16 16" fill="none" aria-hidden="true">
                    <path
                      d="M9.75 3.5L5.25 8l4.5 4.5"
                      stroke="currentColor"
                      strokeWidth="1.65"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    />
                  </svg>
                </button>
                <span className="date-grid-title">{monthLabel(viewMonth)}</span>
                <button
                  type="button"
                  className="date-nav-btn"
                  aria-label="Next calendar month"
                  onClick={() => setViewMonth((m) => shiftMonth(m, 1))}
                >
                  <svg width="15" height="15" viewBox="0 0 16 16" fill="none" aria-hidden="true">
                    <path
                      d="M6.25 3.5L10.75 8l-4.5 4.5"
                      stroke="currentColor"
                      strokeWidth="1.65"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    />
                  </svg>
                </button>
              </div>

              <div className="date-weekdays" aria-hidden="true">
                {WEEKDAYS.map((day) => (
                  <span key={day} className="date-weekday">
                    {day}
                  </span>
                ))}
              </div>

              <div
                className="date-days-grid"
                onMouseLeave={() => setHoverDate(null)}
              >
                {calendarDays.map((cell) => {
                  const isStart = dayHighlightStart === cell.iso;
                  const isEnd = dayHighlightEnd === cell.iso;
                  const isInRange =
                    dayHighlightStart !== null &&
                    dayHighlightEnd !== null &&
                    cell.iso > dayHighlightStart &&
                    cell.iso < dayHighlightEnd;
                  const isToday = cell.iso === today;

                  const className = [
                    "date-day-cell",
                    cell.outside ? "is-outside" : "",
                    isToday ? "is-today" : "",
                    isStart ? "is-range-start" : "",
                    isEnd ? "is-range-end" : "",
                    isInRange ? "is-in-range" : "",
                  ]
                    .filter(Boolean)
                    .join(" ");

                  return (
                    <button
                      key={cell.iso}
                      type="button"
                      className={className}
                      aria-label={formatFullDateLabel(cell.iso)}
                      aria-pressed={isStart || isEnd || isInRange}
                      onMouseEnter={() => {
                        if (draftStartDate && draftEndDate === null) {
                          setHoverDate(cell.iso);
                        }
                      }}
                      onClick={() => handleDayCellClick(cell.iso)}
                    >
                      {cell.day}
                    </button>
                  );
                })}
              </div>

              <div className="date-popover-foot">
                <span className="date-selection-summary">{daySummary}</span>
                <div className="date-popover-actions">
                  <button
                    type="button"
                    className="btn btn-ghost date-reset-btn"
                    onClick={() => applyPeriod({ mode: "month", month: viewMonth })}
                  >
                    Reset to month
                  </button>
                  <button
                    type="button"
                    className="btn btn-brand date-apply-btn"
                    disabled={!draftStartDate}
                    onClick={handleApplyDaysDraft}
                  >
                    Apply range
                  </button>
                </div>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

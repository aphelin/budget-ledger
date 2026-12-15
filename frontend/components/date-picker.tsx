"use client";

import {
  useCallback,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
} from "react";
import { createPortal } from "react-dom";

import { localMonth, monthLabel, shiftMonth, todayIso } from "@/lib/ledger";
import { CalendarTriggerIcon } from "./nav-icons";
import { useAnimatedPresence } from "./use-animated-presence";

export type DatePickerProps = {
  id?: string;
  name?: string;
  ariaLabel?: string;
  value: string; // YYYY-MM-DD or ""
  placeholder?: string;
  disabled?: boolean;
  required?: boolean;
  compact?: boolean;
  className?: string;
  quickAction?: { label: string; value: string } | null;
  onChange: (value: string) => void;
};

type PickerView = "days" | "months";

type DayCell = {
  iso: string;
  day: number;
  outside: boolean;
};

const ISO_DATE_RE = /^(\d{4})-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$/;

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
  const year = Number(viewMonth.slice(0, 4)) || new Date().getFullYear();
  const monthIdx = (Number(viewMonth.slice(5, 7)) || 1) - 1;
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

function formatDisplayDate(iso: string): string {
  if (!ISO_DATE_RE.test(iso)) return iso;
  const date = new Date(iso + "T12:00:00Z");
  return new Intl.DateTimeFormat("en-US", {
    month: "short",
    day: "2-digit",
    year: "numeric",
    timeZone: "UTC",
  }).format(date);
}

function initialViewMonth(value: string): string {
  if (ISO_DATE_RE.test(value)) {
    return value.slice(0, 7);
  }
  return localMonth();
}

export function DatePicker({
  id,
  name,
  ariaLabel,
  value,
  placeholder = "Select date",
  disabled = false,
  required = false,
  compact = false,
  className,
  quickAction = null,
  onChange,
}: DatePickerProps) {
  const generatedId = useId();
  const triggerId = id ?? `dp-${generatedId}`;

  const rootRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const popoverRef = useRef<HTMLDivElement>(null);

  const [open, setOpen] = useState(false);
  const [view, setView] = useState<PickerView>("days");
  const [viewMonth, setViewMonth] = useState<string>(() => initialViewMonth(value));
  const [viewYear, setViewYear] = useState<number>(
    () => Number(initialViewMonth(value).slice(0, 4)) || new Date().getFullYear(),
  );
  const [dropUp, setDropUp] = useState(false);
  const [alignRight, setAlignRight] = useState(false);
  const [portalStyle, setPortalStyle] = useState<CSSProperties | null>(null);

  const presence = useAnimatedPresence(open, 165);

  const updatePlacement = useCallback(() => {
    const trigger = triggerRef.current;
    if (!trigger || typeof window === "undefined") return;

    const rect = trigger.getBoundingClientRect();
    const viewportW = window.innerWidth;
    const viewportH = window.innerHeight;
    const gap = 6;
    const pad = 8;

    const width = Math.min(296, Math.max(240, viewportW - pad * 2));
    const estimatedHeight = popoverRef.current?.offsetHeight || 336;
    const spaceBelow = viewportH - rect.bottom - pad;
    const spaceAbove = rect.top - pad;
    const shouldDropUp = spaceBelow < estimatedHeight + gap && spaceAbove > spaceBelow;
    setDropUp(shouldDropUp);

    const overflowsRight = rect.left + width > viewportW - pad;
    const fitsLeft = rect.right >= width + pad;
    const shouldAlignRight = overflowsRight && fitsLeft;
    setAlignRight(shouldAlignRight);

    const rawLeft = shouldAlignRight ? rect.right - width : rect.left;
    const clampedLeft = Math.max(pad, Math.min(rawLeft, viewportW - width - pad));

    if (shouldDropUp) {
      setPortalStyle({
        position: "fixed",
        top: "auto",
        bottom: `${Math.max(pad, Math.round(viewportH - rect.top + gap))}px`,
        left: `${Math.round(clampedLeft)}px`,
        right: "auto",
        width: `${Math.round(width)}px`,
        maxHeight: `${Math.max(220, viewportH - pad * 2)}px`,
        overflowY: "auto",
        zIndex: 1200,
      });
    } else {
      setPortalStyle({
        position: "fixed",
        top: `${Math.max(pad, Math.min(Math.round(rect.bottom + gap), viewportH - pad - 120))}px`,
        bottom: "auto",
        left: `${Math.round(clampedLeft)}px`,
        right: "auto",
        width: `${Math.round(width)}px`,
        maxHeight: `${Math.max(220, viewportH - pad * 2)}px`,
        overflowY: "auto",
        zIndex: 1200,
      });
    }
  }, []);

  const closePopover = useCallback((restoreFocus = false) => {
    setOpen(false);
    if (restoreFocus) {
      triggerRef.current?.focus();
    }
  }, []);

  const openPopover = useCallback(() => {
    if (disabled) return;
    const targetMonth = initialViewMonth(value);
    setView("days");
    setViewMonth(targetMonth);
    setViewYear(Number(targetMonth.slice(0, 4)) || new Date().getFullYear());
    updatePlacement();
    setOpen(true);
  }, [disabled, updatePlacement, value]);

  const commitDate = useCallback(
    (iso: string) => {
      onChange(iso);
      closePopover(true);
    },
    [closePopover, onChange],
  );

  useEffect(() => {
    if (disabled && open) {
      setOpen(false);
    }
  }, [disabled, open]);

  useEffect(() => {
    if (!open) return;

    const raf = window.requestAnimationFrame(() => {
      updatePlacement();
    });

    function handlePointerDown(event: PointerEvent) {
      const target = event.target as Node | null;
      if (!target) return;
      const insideRoot = Boolean(rootRef.current?.contains(target));
      const insideTrigger = Boolean(triggerRef.current?.contains(target));
      const insidePopover = Boolean(popoverRef.current?.contains(target));
      if (!insideRoot && !insideTrigger && !insidePopover) {
        setOpen(false);
      }
    }

    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        closePopover(true);
      }
    }

    function handleViewportChange() {
      updatePlacement();
    }

    document.addEventListener("pointerdown", handlePointerDown);
    window.addEventListener("keydown", handleKeyDown, true);
    window.addEventListener("resize", handleViewportChange);
    window.addEventListener("scroll", handleViewportChange, true);

    return () => {
      window.cancelAnimationFrame(raf);
      document.removeEventListener("pointerdown", handlePointerDown);
      window.removeEventListener("keydown", handleKeyDown, true);
      window.removeEventListener("resize", handleViewportChange);
      window.removeEventListener("scroll", handleViewportChange, true);
    };
  }, [closePopover, open, updatePlacement]);

  const today = presence.mounted ? todayIso() : "";
  const currentMonth = presence.mounted ? localMonth() : "";
  const calendarDays = useMemo(
    () => (presence.mounted ? buildCalendarDays(viewMonth) : []),
    [presence.mounted, viewMonth],
  );

  const selectedMonth = ISO_DATE_RE.test(value) ? value.slice(0, 7) : "";
  const displayLabel = value ? formatDisplayDate(value) : placeholder;
  const hasQuickAction = Boolean(quickAction && ISO_DATE_RE.test(quickAction.value));

  return (
    <div
      ref={rootRef}
      className={
        "dp-root" +
        (compact ? " is-compact" : "") +
        (open ? " is-open" : "") +
        (disabled ? " is-disabled" : "") +
        (className ? " " + className : "")
      }
    >
      {name && <input type="hidden" name={name} value={value} />}

      <button
        ref={triggerRef}
        id={triggerId}
        type="button"
        className={
          "dp-trigger" +
          (compact ? " is-compact" : "") +
          (open ? " is-open" : "") +
          (!value ? " is-placeholder" : "")
        }
        aria-label={ariaLabel}
        aria-expanded={open}
        aria-haspopup="dialog"
        aria-required={required || undefined}
        disabled={disabled}
        onClick={() => {
          if (open) {
            closePopover(false);
          } else {
            openPopover();
          }
        }}
      >
        <span className="dp-trigger-main">
          <CalendarTriggerIcon size={15} className="dp-trigger-icon" />
          <span className="dp-trigger-label">{displayLabel}</span>
        </span>
        <svg
          className="dp-trigger-chevron"
          width="15"
          height="15"
          viewBox="0 0 16 16"
          fill="none"
          aria-hidden="true"
        >
          <path
            d="M4.25 6.25L8 10L11.75 6.25"
            stroke="currentColor"
            strokeWidth="1.6"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </svg>
      </button>

      {presence.mounted &&
        typeof document !== "undefined" &&
        createPortal(
          <div
            ref={popoverRef}
            className={
              "dp-popover" +
              (dropUp ? " is-drop-up" : "") +
              (alignRight ? " is-align-right" : "")
            }
            data-state={presence.state}
            style={{
              ...portalStyle,
              ...(presence.state === "closing" ? { pointerEvents: "none" } : undefined),
            }}
            role="dialog"
            aria-label={ariaLabel ? `Choose ${ariaLabel.toLowerCase()}` : "Choose date"}
          >
          {view === "days" ? (
            <div className="dp-days-view">
              <div className="dp-nav">
                <button
                  type="button"
                  className="dp-nav-btn date-nav-btn"
                  aria-label="Previous month"
                  onClick={() => setViewMonth((prev) => shiftMonth(prev, -1))}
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

                <button
                  type="button"
                  className="dp-title-btn"
                  aria-label={`Choose month or year, currently ${monthLabel(viewMonth)}`}
                  onClick={() => {
                    setViewYear(Number(viewMonth.slice(0, 4)) || new Date().getFullYear());
                    setView("months");
                  }}
                >
                  <span>{monthLabel(viewMonth)}</span>
                  <svg width="13" height="13" viewBox="0 0 16 16" fill="none" aria-hidden="true">
                    <path
                      d="M4.5 6.25L8 9.75L11.5 6.25"
                      stroke="currentColor"
                      strokeWidth="1.6"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    />
                  </svg>
                </button>

                <button
                  type="button"
                  className="dp-nav-btn date-nav-btn"
                  aria-label="Next month"
                  onClick={() => setViewMonth((prev) => shiftMonth(prev, 1))}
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

              <div className="dp-weekdays date-weekdays" aria-hidden="true">
                {WEEKDAYS.map((weekday) => (
                  <span key={weekday} className="dp-weekday date-weekday">
                    {weekday}
                  </span>
                ))}
              </div>

              <div className="dp-days-grid date-days-grid">
                {calendarDays.map((cell) => {
                  const isSelected = value === cell.iso;
                  const isToday = cell.iso === today;
                  const cellClass = [
                    "dp-day-cell",
                    cell.outside ? "is-outside" : "",
                    isToday ? "is-today" : "",
                    isSelected ? "is-selected" : "",
                  ]
                    .filter(Boolean)
                    .join(" ");

                  return (
                    <button
                      key={cell.iso}
                      type="button"
                      className={cellClass}
                      aria-label={formatDisplayDate(cell.iso)}
                      aria-pressed={isSelected}
                      aria-current={isToday ? "date" : undefined}
                      onClick={() => commitDate(cell.iso)}
                    >
                      {cell.day}
                    </button>
                  );
                })}
              </div>
            </div>
          ) : (
            <div className="dp-months-view">
              <div className="dp-nav">
                <button
                  type="button"
                  className="dp-nav-btn date-nav-btn"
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

                <button
                  type="button"
                  className="dp-title-btn"
                  aria-label={`Return to days view for ${viewYear}`}
                  onClick={() => setView("days")}
                >
                  <span>{viewYear}</span>
                  <svg width="13" height="13" viewBox="0 0 16 16" fill="none" aria-hidden="true">
                    <path
                      d="M4.5 9.75L8 6.25L11.5 9.75"
                      stroke="currentColor"
                      strokeWidth="1.6"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    />
                  </svg>
                </button>

                <button
                  type="button"
                  className="dp-nav-btn date-nav-btn"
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

              <div className="dp-months-grid date-months-grid">
                {MONTH_ABBRS.map((abbr, index) => {
                  const ym = `${viewYear}-${String(index + 1).padStart(2, "0")}`;
                  const isSelected = selectedMonth === ym;
                  const isCurrent = currentMonth === ym;
                  const monthClass = [
                    "dp-month-cell",
                    isSelected ? "is-selected" : "",
                    isCurrent ? "is-current" : "",
                  ]
                    .filter(Boolean)
                    .join(" ");

                  return (
                    <button
                      key={ym}
                      type="button"
                      className={monthClass}
                      aria-label={monthLabel(ym)}
                      aria-pressed={isSelected}
                      onClick={() => {
                        setViewMonth(ym);
                        setView("days");
                      }}
                    >
                      {abbr}
                    </button>
                  );
                })}
              </div>
            </div>
          )}

          <div className="dp-footer">
            <div className="dp-footer-quick">
              <button
                type="button"
                className={"dp-footer-btn" + (value === today ? " is-active" : "")}
                onClick={() => commitDate(today || todayIso())}
              >
                Today
              </button>

              {hasQuickAction && quickAction && (
                <button
                  type="button"
                  className={
                    "dp-footer-btn" + (value === quickAction.value ? " is-active" : "")
                  }
                  onClick={() => commitDate(quickAction.value)}
                >
                  {quickAction.label}
                </button>
              )}
            </div>

            {!required && value && (
              <button
                type="button"
                className="dp-footer-btn dp-clear-btn"
                onClick={() => commitDate("")}
              >
                Clear
              </button>
            )}
          </div>
          </div>,
          document.body,
        )}
    </div>
  );
}

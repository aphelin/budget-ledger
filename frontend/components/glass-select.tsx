"use client";

import {
  useCallback,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type KeyboardEvent as ReactKeyboardEvent,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";

import { useAnimatedPresence } from "./use-animated-presence";

export type GlassSelectOption = {
  value: string;
  label: string;
  dotColor?: string;
  icon?: ReactNode;
  hint?: string;
};

export type GlassSelectProps = {
  id?: string;
  name?: string;
  ariaLabel?: string;
  value: string;
  options: GlassSelectOption[];
  placeholder?: string;
  disabled?: boolean;
  required?: boolean;
  compact?: boolean;
  className?: string;
  onChange: (value: string) => void;
};

export function GlassSelect({
  id,
  name,
  ariaLabel,
  value,
  options,
  placeholder = "Select an option…",
  disabled = false,
  required = false,
  compact = false,
  className,
  onChange,
}: GlassSelectProps) {
  const generatedId = useId();
  const triggerId = id ?? `glass-select-${generatedId}`;
  const listboxId = `${triggerId}-listbox`;

  const rootRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);

  const [open, setOpen] = useState(false);
  const [dropUp, setDropUp] = useState(false);
  const [alignRight, setAlignRight] = useState(false);
  const [activeIndex, setActiveIndex] = useState(-1);
  const [portalStyle, setPortalStyle] = useState<CSSProperties | null>(null);
  const presence = useAnimatedPresence(open, 165);

  const selectedIndex = useMemo(
    () => options.findIndex((opt) => opt.value === value),
    [options, value],
  );
  const selectedOption = selectedIndex >= 0 ? options[selectedIndex] : null;

  const updatePlacement = useCallback(() => {
    const trigger = triggerRef.current;
    if (!trigger || typeof window === "undefined") return;

    const rect = trigger.getBoundingClientRect();
    const viewportW = window.innerWidth;
    const viewportH = window.innerHeight;
    const gap = 6;
    const pad = 8;

    const estimatedMenuHeight = Math.min(296, Math.max(108, options.length * 46 + 16));
    const spaceBelow = viewportH - rect.bottom - pad;
    const spaceAbove = rect.top - pad;
    const shouldDropUp = spaceBelow < estimatedMenuHeight + gap && spaceAbove > spaceBelow;
    setDropUp(shouldDropUp);

    const maxAllowedWidth = Math.min(308, Math.max(160, viewportW - pad * 2));
    const minW = Math.min(rect.width, maxAllowedWidth);
    const measuredWidth = menuRef.current?.offsetWidth ?? 0;
    const targetWidth = Math.min(
      maxAllowedWidth,
      Math.max(minW, measuredWidth || Math.min(220, maxAllowedWidth)),
    );

    const overflowsRight = rect.left + targetWidth > viewportW - pad;
    const fitsLeft = rect.right >= targetWidth + pad;
    const shouldAlignRight = overflowsRight && fitsLeft;
    setAlignRight(shouldAlignRight);

    const rawLeft = shouldAlignRight ? rect.right - targetWidth : rect.left;
    const clampedLeft = Math.max(pad, Math.min(rawLeft, viewportW - targetWidth - pad));
    const maxHeight = Math.max(
      120,
      Math.min(296, Math.floor((shouldDropUp ? spaceAbove : spaceBelow) - gap)),
    );

    if (shouldDropUp) {
      setPortalStyle({
        position: "fixed",
        top: "auto",
        bottom: `${Math.max(pad, Math.round(viewportH - rect.top + gap))}px`,
        left: `${Math.round(clampedLeft)}px`,
        right: "auto",
        minWidth: `${Math.round(minW)}px`,
        maxHeight: `${maxHeight}px`,
        zIndex: 1200,
      });
    } else {
      setPortalStyle({
        position: "fixed",
        top: `${Math.max(pad, Math.min(Math.round(rect.bottom + gap), viewportH - pad - 80))}px`,
        bottom: "auto",
        left: `${Math.round(clampedLeft)}px`,
        right: "auto",
        minWidth: `${Math.round(minW)}px`,
        maxHeight: `${maxHeight}px`,
        zIndex: 1200,
      });
    }
  }, [options.length]);

  const openMenu = useCallback(
    (initialIdx?: number) => {
      if (disabled || options.length === 0) return;
      updatePlacement();
      const targetIdx =
        typeof initialIdx === "number"
          ? Math.max(0, Math.min(options.length - 1, initialIdx))
          : selectedIndex >= 0
            ? selectedIndex
            : 0;
      setActiveIndex(targetIdx);
      setOpen(true);
    },
    [disabled, options.length, selectedIndex, updatePlacement],
  );

  const closeMenu = useCallback((restoreFocus = false) => {
    setOpen(false);
    setActiveIndex(-1);
    if (restoreFocus) {
      triggerRef.current?.focus();
    }
  }, []);

  const commitValue = useCallback(
    (nextValue: string) => {
      onChange(nextValue);
      closeMenu(true);
    },
    [closeMenu, onChange],
  );

  useEffect(() => {
    if (disabled && open) {
      setOpen(false);
      setActiveIndex(-1);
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
      const insideMenu = Boolean(menuRef.current?.contains(target));
      if (!insideRoot && !insideTrigger && !insideMenu) {
        setOpen(false);
        setActiveIndex(-1);
      }
    }

    function handleViewportChange() {
      updatePlacement();
    }

    document.addEventListener("pointerdown", handlePointerDown);
    window.addEventListener("resize", handleViewportChange);
    window.addEventListener("scroll", handleViewportChange, true);

    return () => {
      window.cancelAnimationFrame(raf);
      document.removeEventListener("pointerdown", handlePointerDown);
      window.removeEventListener("resize", handleViewportChange);
      window.removeEventListener("scroll", handleViewportChange, true);
    };
  }, [open, updatePlacement]);

  useEffect(() => {
    if (!open || activeIndex < 0) return;
    const optionEl = menuRef.current?.querySelector<HTMLElement>(
      `[data-option-index="${activeIndex}"]`,
    );
    optionEl?.scrollIntoView({ block: "nearest" });
  }, [open, activeIndex]);

  function handleKeyDown(event: ReactKeyboardEvent<HTMLElement>) {
    if (disabled) return;

    if (!open) {
      if (event.key === "ArrowDown") {
        event.preventDefault();
        openMenu(selectedIndex >= 0 ? selectedIndex : 0);
      } else if (event.key === "ArrowUp") {
        event.preventDefault();
        openMenu(selectedIndex >= 0 ? selectedIndex : options.length - 1);
      } else if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        openMenu();
      }
      return;
    }

    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      closeMenu(true);
      return;
    }

    if (event.key === "Tab") {
      setOpen(false);
      setActiveIndex(-1);
      return;
    }

    if (event.key === "ArrowDown") {
      event.preventDefault();
      if (options.length === 0) return;
      setActiveIndex((prev) => (prev + 1 + options.length) % options.length);
      return;
    }

    if (event.key === "ArrowUp") {
      event.preventDefault();
      if (options.length === 0) return;
      setActiveIndex((prev) => (prev <= 0 ? options.length - 1 : prev - 1));
      return;
    }

    if (event.key === "Home") {
      event.preventDefault();
      if (options.length > 0) setActiveIndex(0);
      return;
    }

    if (event.key === "End") {
      event.preventDefault();
      if (options.length > 0) setActiveIndex(options.length - 1);
      return;
    }

    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      if (activeIndex >= 0 && activeIndex < options.length) {
        commitValue(options[activeIndex].value);
      } else {
        closeMenu(true);
      }
      return;
    }

    if (event.key.length === 1 && !event.ctrlKey && !event.metaKey && !event.altKey) {
      const needle = event.key.toLowerCase();
      const start = activeIndex >= 0 ? activeIndex + 1 : 0;
      for (let offset = 0; offset < options.length; offset += 1) {
        const idx = (start + offset) % options.length;
        if (options[idx].label.toLowerCase().startsWith(needle)) {
          setActiveIndex(idx);
          break;
        }
      }
    }
  }

  const activeDescendantId =
    open && activeIndex >= 0 ? `${listboxId}-opt-${activeIndex}` : undefined;

  return (
    <div
      ref={rootRef}
      className={
        "glass-select" +
        (compact ? " is-compact" : "") +
        (open ? " is-open" : "") +
        (dropUp ? " is-drop-up" : "") +
        (alignRight ? " is-align-right" : "") +
        (disabled ? " is-disabled" : "") +
        (className ? " " + className : "")
      }
      onKeyDown={handleKeyDown}
    >
      {name && <input type="hidden" name={name} value={value} />}

      <button
        ref={triggerRef}
        id={triggerId}
        type="button"
        className={"glass-select-trigger" + (!selectedOption ? " is-placeholder" : "")}
        role="combobox"
        aria-label={ariaLabel}
        aria-expanded={open}
        aria-haspopup="listbox"
        aria-controls={listboxId}
        aria-activedescendant={activeDescendantId}
        aria-required={required || undefined}
        disabled={disabled}
        onClick={() => {
          if (open) {
            closeMenu(false);
          } else {
            openMenu();
          }
        }}
      >
        <span className="glass-select-value">
          {selectedOption?.icon ? (
            <span
              className="glass-select-icon"
              style={selectedOption.dotColor ? { color: selectedOption.dotColor } : undefined}
              aria-hidden="true"
            >
              {selectedOption.icon}
            </span>
          ) : selectedOption?.dotColor ? (
            <span
              className="glass-select-dot"
              style={{ backgroundColor: selectedOption.dotColor }}
              aria-hidden="true"
            />
          ) : null}
          <span className="glass-select-label">
            {selectedOption ? selectedOption.label : placeholder}
          </span>
        </span>

        <svg
          className="glass-select-chevron"
          width="16"
          height="16"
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
            ref={menuRef}
            id={listboxId}
            className={
              "glass-select-menu" +
              (dropUp ? " is-drop-up" : "") +
              (alignRight ? " is-align-right" : "")
            }
            data-state={presence.state}
            style={{
              ...portalStyle,
              ...(presence.state === "closing" ? { pointerEvents: "none" } : undefined),
            }}
            role="listbox"
            aria-label={ariaLabel ?? placeholder}
            onKeyDown={handleKeyDown}
          >
            {options.map((option, idx) => {
              const isSelected = option.value === value;
              const isActive = idx === activeIndex;
              return (
                <button
                  key={option.value || `empty-${idx}`}
                  id={`${listboxId}-opt-${idx}`}
                  data-option-index={idx}
                  type="button"
                  role="option"
                  aria-selected={isSelected}
                  tabIndex={-1}
                  className={
                    "glass-select-option" +
                    (isSelected ? " is-selected" : "") +
                    (isActive ? " is-active" : "")
                  }
                  onMouseEnter={() => setActiveIndex(idx)}
                  onMouseDown={(event) => {
                    event.preventDefault();
                  }}
                  onClick={() => commitValue(option.value)}
                >
                  <span className="glass-select-option-main">
                    {option.icon ? (
                      <span
                        className="glass-select-icon"
                        style={option.dotColor ? { color: option.dotColor } : undefined}
                        aria-hidden="true"
                      >
                        {option.icon}
                      </span>
                    ) : option.dotColor ? (
                      <span
                        className="glass-select-dot"
                        style={{ backgroundColor: option.dotColor }}
                        aria-hidden="true"
                      />
                    ) : null}

                    <span className="glass-select-option-text">
                      <span className="glass-select-option-label">{option.label}</span>
                      {option.hint && (
                        <span className="glass-select-option-hint">{option.hint}</span>
                      )}
                    </span>
                  </span>

                  {isSelected && (
                    <svg
                      className="glass-select-check"
                      width="15"
                      height="15"
                      viewBox="0 0 16 16"
                      fill="none"
                      aria-hidden="true"
                    >
                      <path
                        d="M3.5 8.2L6.6 11.3L12.6 4.8"
                        stroke="currentColor"
                        strokeWidth="1.8"
                        strokeLinecap="round"
                        strokeLinejoin="round"
                      />
                    </svg>
                  )}
                </button>
              );
            })}
          </div>,
          document.body,
        )}
    </div>
  );
}

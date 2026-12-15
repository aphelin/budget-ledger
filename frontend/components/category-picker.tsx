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

import {
  CategoryIcon,
  TONE_DOT_COLOR,
  getCategoryMeta,
  getMainCategoryFor,
  resolveTaxonomy,
  type CategoryMainItem,
} from "@/lib/categories";
import { CheckCircleIcon, SettingsNavIcon } from "./nav-icons";
import { useAnimatedPresence } from "./use-animated-presence";

export type CategoryPickerProps = {
  id?: string;
  name?: string;
  ariaLabel?: string;
  value: string;
  direction?: "" | "expense" | "income";
  taxonomy?: readonly CategoryMainItem[];
  disabled?: boolean;
  required?: boolean;
  compact?: boolean;
  autoCategorized?: boolean;
  placeholder?: string;
  onOpenSettings?: () => void;
  onChange: (value: string, meta?: { userPicked: boolean }) => void;
};

type CategorySearchHit = {
  id: string;
  label: string;
  mainId: string;
  mainLabel: string;
  isSubcategory: boolean;
  tone: CategoryMainItem["tone"];
  dotColor: string;
  icon: CategoryMainItem["icon"];
};

function buildSearchHits(
  taxonomy: readonly CategoryMainItem[],
  rawQuery: string,
): CategorySearchHit[] {
  const needle = rawQuery.trim().toLowerCase();
  if (!needle) return [];

  const parentHits: CategorySearchHit[] = [];
  const directSubHits: CategorySearchHit[] = [];
  const inheritedSubHits: CategorySearchHit[] = [];
  const seen = new Set<string>();

  for (const main of taxonomy) {
    const mainMatches =
      main.id.toLowerCase().includes(needle) || main.label.toLowerCase().includes(needle);
    const dotColor = TONE_DOT_COLOR[main.tone];

    if (mainMatches && !seen.has(main.id)) {
      seen.add(main.id);
      parentHits.push({
        id: main.id,
        label: main.label,
        mainId: main.id,
        mainLabel: main.label,
        isSubcategory: false,
        tone: main.tone,
        dotColor,
        icon: main.icon,
      });
    }

    for (const sub of main.subcategories) {
      const subMatches =
        sub.id.toLowerCase().includes(needle) || sub.label.toLowerCase().includes(needle);
      if ((subMatches || mainMatches) && !seen.has(sub.id)) {
        seen.add(sub.id);
        const meta = getCategoryMeta(sub.id, main.group, taxonomy);
        const hit: CategorySearchHit = {
          id: sub.id,
          label: sub.label,
          mainId: main.id,
          mainLabel: main.label,
          isSubcategory: true,
          tone: main.tone,
          dotColor,
          icon: meta.icon,
        };
        if (subMatches) {
          directSubHits.push(hit);
        } else {
          inheritedSubHits.push(hit);
        }
      }
    }
  }

  return [...parentHits, ...directSubHits, ...inheritedSubHits].slice(0, 12);
}

export function CategoryPicker({
  id,
  name,
  ariaLabel,
  value,
  direction = "",
  taxonomy,
  disabled = false,
  required = false,
  compact = false,
  autoCategorized = false,
  placeholder = "Type or choose a category…",
  onOpenSettings,
  onChange,
}: CategoryPickerProps) {
  const generatedId = useId();
  const inputId = id ?? `cat-picker-${generatedId}`;

  const resolvedTaxonomy = useMemo(() => resolveTaxonomy(taxonomy), [taxonomy]);

  const trimmedValue = value.trim();
  const normalizedValue = trimmedValue.toLowerCase();

  const activeMeta = useMemo(
    () => (trimmedValue ? getCategoryMeta(trimmedValue, direction || null, resolvedTaxonomy) : null),
    [trimmedValue, direction, resolvedTaxonomy],
  );

  const matchedMain = useMemo(
    () => getMainCategoryFor(trimmedValue, direction || null, resolvedTaxonomy),
    [trimmedValue, direction, resolvedTaxonomy],
  );

  const [showAllGroups, setShowAllGroups] = useState(false);

  const hasOtherGroups = useMemo(() => {
    if (direction !== "expense" && direction !== "income") return false;
    return resolvedTaxonomy.some((item) => item.group !== direction);
  }, [direction, resolvedTaxonomy]);

  const visibleMains = useMemo(() => {
    if (showAllGroups || (direction !== "expense" && direction !== "income")) {
      return resolvedTaxonomy;
    }
    const filtered = resolvedTaxonomy.filter((item) => item.group === direction);
    return filtered.length > 0 ? filtered : resolvedTaxonomy;
  }, [direction, resolvedTaxonomy, showAllGroups]);

  const [activeMainId, setActiveMainId] = useState<string>(
    () => matchedMain?.id ?? visibleMains[0]?.id ?? resolvedTaxonomy[0]?.id ?? "",
  );
  const prevMatchedMainIdRef = useRef<string | null>(matchedMain?.id ?? null);
  const [typingFilter, setTypingFilter] = useState(false);

  // Compact popover state
  const rootRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const popoverRef = useRef<HTMLDivElement>(null);
  const searchInputRef = useRef<HTMLInputElement>(null);
  const [open, setOpen] = useState(false);
  const [dropUp, setDropUp] = useState(false);
  const [alignRight, setAlignRight] = useState(false);
  const [portalStyle, setPortalStyle] = useState<CSSProperties | null>(null);
  const [popoverQuery, setPopoverQuery] = useState("");
  const presence = useAnimatedPresence(open, 165);

  // Sync active main category only when the selected value's matched main actually changes
  useEffect(() => {
    const nextMatchedId = matchedMain?.id ?? null;
    if (nextMatchedId !== prevMatchedMainIdRef.current) {
      prevMatchedMainIdRef.current = nextMatchedId;
      if (nextMatchedId) {
        setActiveMainId(nextMatchedId);
      }
    }
  }, [matchedMain]);

  // Fall back to the first visible main category if the active one is filtered out
  useEffect(() => {
    if (!visibleMains.some((item) => item.id === activeMainId)) {
      setActiveMainId(
        matchedMain?.id ?? visibleMains[0]?.id ?? resolvedTaxonomy[0]?.id ?? "",
      );
    }
  }, [visibleMains, activeMainId, matchedMain, resolvedTaxonomy]);

  const activeMain = useMemo(
    () =>
      resolvedTaxonomy.find((item) => item.id === activeMainId) ??
      visibleMains[0] ??
      resolvedTaxonomy[0] ??
      null,
    [activeMainId, resolvedTaxonomy, visibleMains],
  );

  const exactMatchInTaxonomy = useMemo(() => {
    if (!normalizedValue) return false;
    return resolvedTaxonomy.some(
      (main) =>
        main.id.toLowerCase() === normalizedValue ||
        main.subcategories.some((sub) => sub.id.toLowerCase() === normalizedValue),
    );
  }, [normalizedValue, resolvedTaxonomy]);

  const inlineSearchHits = useMemo(() => {
    if (compact || !trimmedValue || exactMatchInTaxonomy || !typingFilter) return [];
    return buildSearchHits(visibleMains, trimmedValue);
  }, [compact, exactMatchInTaxonomy, visibleMains, trimmedValue, typingFilter]);

  const popoverSearchHits = useMemo(() => {
    if (!compact || !popoverQuery.trim()) return [];
    return buildSearchHits(visibleMains, popoverQuery);
  }, [compact, popoverQuery, visibleMains]);

  const updatePlacement = useCallback(() => {
    const trigger = triggerRef.current;
    if (!trigger || typeof window === "undefined") return;

    const rect = trigger.getBoundingClientRect();
    const viewportW = window.innerWidth;
    const viewportH = window.innerHeight;
    const gap = 6;
    const pad = 8;

    const width = Math.min(312, Math.max(240, viewportW - pad * 2));
    const estimatedHeight = popoverRef.current?.offsetHeight || 360;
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
    const maxHeight = Math.max(
      180,
      Math.min(360, Math.floor((shouldDropUp ? spaceAbove : spaceBelow) - gap)),
    );

    if (shouldDropUp) {
      setPortalStyle({
        position: "fixed",
        top: "auto",
        bottom: `${Math.max(pad, Math.round(viewportH - rect.top + gap))}px`,
        left: `${Math.round(clampedLeft)}px`,
        right: "auto",
        width: `${Math.round(width)}px`,
        maxHeight: `${maxHeight}px`,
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
        maxHeight: `${maxHeight}px`,
        zIndex: 1200,
      });
    }
  }, []);

  const closePopover = useCallback((restoreFocus = false) => {
    setOpen(false);
    setPopoverQuery("");
    if (restoreFocus) {
      triggerRef.current?.focus();
    }
  }, []);

  const openPopover = useCallback(() => {
    if (disabled) return;
    updatePlacement();
    setPopoverQuery("");
    setOpen(true);
  }, [disabled, updatePlacement]);

  useEffect(() => {
    if (disabled && open) {
      setOpen(false);
    }
  }, [disabled, open]);

  useEffect(() => {
    if (!compact || !open) return;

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
        closePopover(false);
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
  }, [closePopover, compact, open, updatePlacement]);

  useEffect(() => {
    if (compact && open && presence.state === "open") {
      searchInputRef.current?.focus();
    }
  }, [compact, open, presence.state]);

  function handleSelectCategory(nextId: string, mainId?: string) {
    if (mainId) setActiveMainId(mainId);
    setTypingFilter(false);
    onChange(nextId, { userPicked: true });
    if (compact) {
      closePopover(true);
    }
  }

  function handleMainPillClick(main: CategoryMainItem) {
    setActiveMainId(main.id);
    if (main.subcategories.length === 0) {
      handleSelectCategory(main.id, main.id);
    }
  }

  if (compact) {
    const compactLabel = activeMeta
      ? activeMeta.isSubcategory
        ? `${activeMeta.mainLabel} › ${activeMeta.label}`
        : activeMeta.label
      : placeholder;

    return (
      <div
        ref={rootRef}
        className={
          "cat-picker-compact" +
          (open ? " is-open" : "") +
          (disabled ? " is-disabled" : "")
        }
      >
        {name && <input type="hidden" name={name} value={value} />}

        <button
          ref={triggerRef}
          id={inputId}
          type="button"
          className={
            "cat-compact-trigger glass-select-trigger" +
            (!trimmedValue ? " is-placeholder" : "")
          }
          style={{ minWidth: 0, width: "100%" }}
          aria-label={ariaLabel ?? "Category"}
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
          <span className="glass-select-value">
            {activeMeta ? (
              <span
                className="glass-select-icon"
                style={{ color: activeMeta.dotColor }}
                aria-hidden="true"
              >
                <CategoryIcon icon={activeMeta.icon} size={14} />
              </span>
            ) : null}
            <span className="glass-select-label">{compactLabel}</span>
          </span>

          <svg
            className="glass-select-chevron"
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
                "cat-compact-popover" +
                (dropUp ? " is-drop-up" : "") +
                (alignRight ? " is-align-right" : "")
              }
              data-state={presence.state}
              style={{
                ...portalStyle,
                ...(presence.state === "closing" ? { pointerEvents: "none" } : undefined),
              }}
              role="dialog"
              aria-label="Choose category"
            >
            <div className="cat-compact-search-wrap">
              <svg
                className="cat-compact-search-icon"
                width="14"
                height="14"
                viewBox="0 0 20 20"
                fill="none"
                aria-hidden="true"
              >
                <circle cx="9.25" cy="9.25" r="5.75" stroke="currentColor" strokeWidth="1.6" />
                <path
                  d="M13.6 13.6L17 17"
                  stroke="currentColor"
                  strokeWidth="1.6"
                  strokeLinecap="round"
                />
              </svg>
              <input
                ref={searchInputRef}
                id={`${inputId}-search`}
                name="category-search"
                type="search"
                className="cat-compact-search"
                placeholder="Search categories…"
                aria-label="Search categories"
                value={popoverQuery}
                onChange={(event) => setPopoverQuery(event.target.value)}
              />
            </div>

            <div className="cat-compact-body">
              {popoverQuery.trim() ? (
                <div className="cat-compact-hits" role="listbox" aria-label="Matching categories">
                  {popoverSearchHits.map((hit) => {
                    const isSelected = normalizedValue === hit.id.toLowerCase();
                    return (
                      <button
                        key={hit.id}
                        type="button"
                        role="option"
                        aria-selected={isSelected}
                        className={
                          "cat-compact-hit" +
                          (isSelected ? " is-selected " + hit.tone : "")
                        }
                        onClick={() => handleSelectCategory(hit.id, hit.mainId)}
                      >
                        <span
                          className="cat-picker-icon-badge"
                          style={{ color: hit.dotColor }}
                          aria-hidden="true"
                        >
                          <CategoryIcon icon={hit.icon} size={14} />
                        </span>
                        <span className="cat-compact-hit-text">
                          {hit.isSubcategory ? (
                            <>
                              <span className="cat-compact-hit-parent">{hit.mainLabel}</span>
                              <span className="cat-compact-hit-sep" aria-hidden="true">
                                ›
                              </span>
                              <span className="cat-compact-hit-label">{hit.label}</span>
                            </>
                          ) : (
                            <span className="cat-compact-hit-label">{hit.label}</span>
                          )}
                        </span>
                        {isSelected && <CheckCircleIcon size={14} className="cat-picker-check" />}
                      </button>
                    );
                  })}

                  {popoverSearchHits.length === 0 && (
                    <button
                      type="button"
                      className="cat-compact-custom-btn"
                      onClick={() => handleSelectCategory(popoverQuery.trim())}
                    >
                      Use custom category “{popoverQuery.trim()}”
                    </button>
                  )}
                </div>
              ) : (
                <div className="cat-compact-accordion">
                  {visibleMains.map((main) => {
                    const isExpanded = activeMain?.id === main.id;
                    const mainIsSelected = normalizedValue === main.id.toLowerCase();
                    const childSelected = main.subcategories.some(
                      (sub) => sub.id.toLowerCase() === normalizedValue,
                    );

                    return (
                      <div
                        key={main.id}
                        className={
                          "cat-compact-group" +
                          (isExpanded ? " is-expanded" : "") +
                          (mainIsSelected || childSelected ? " has-selection" : "")
                        }
                      >
                        <button
                          type="button"
                          className="cat-compact-group-head"
                          aria-expanded={isExpanded}
                          onClick={() => handleMainPillClick(main)}
                        >
                          <span className="cat-compact-group-ident">
                            <span
                              className="cat-picker-icon-badge"
                              style={{ color: TONE_DOT_COLOR[main.tone] }}
                              aria-hidden="true"
                            >
                              <CategoryIcon icon={main.icon} size={14} />
                            </span>
                            <span className="cat-compact-group-label">{main.label}</span>
                          </span>
                          <span className="cat-compact-group-meta">
                            <span className="cat-main-count">{main.subcategories.length}</span>
                            <svg
                              className="cat-compact-group-chevron"
                              width="13"
                              height="13"
                              viewBox="0 0 16 16"
                              fill="none"
                              aria-hidden="true"
                            >
                              <path
                                d="M4.5 6.25L8 9.75L11.5 6.25"
                                stroke="currentColor"
                                strokeWidth="1.6"
                                strokeLinecap="round"
                                strokeLinejoin="round"
                              />
                            </svg>
                          </span>
                        </button>

                        {isExpanded && (
                          <div className="cat-compact-sub-list">
                            {main.subcategories.map((sub) => {
                              const isSelected = normalizedValue === sub.id.toLowerCase();
                              return (
                                <button
                                  key={sub.id}
                                  type="button"
                                  className={
                                    "cat-sub-chip" +
                                    (isSelected ? " is-selected " + main.tone : "")
                                  }
                                  aria-pressed={isSelected}
                                  onClick={() => handleSelectCategory(sub.id, main.id)}
                                >
                                  {isSelected && <CheckCircleIcon size={12} />}
                                  <span>{sub.label}</span>
                                </button>
                              );
                            })}
                            <button
                              type="button"
                              className={
                                "cat-sub-chip cat-general-chip" +
                                (mainIsSelected ? " is-selected " + main.tone : "")
                              }
                              aria-pressed={mainIsSelected}
                              onClick={() => handleSelectCategory(main.id, main.id)}
                            >
                              {mainIsSelected && <CheckCircleIcon size={12} />}
                              <span>General {main.label}</span>
                            </button>
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>

            {(hasOtherGroups || onOpenSettings) && (
              <div className="cat-compact-foot">
                {hasOtherGroups ? (
                  <button
                    type="button"
                    className="cat-picker-toggle-btn"
                    onClick={() => setShowAllGroups((prev) => !prev)}
                  >
                    {showAllGroups
                      ? `Only ${direction === "income" ? "income" : "expense"}`
                      : "Show all"}
                  </button>
                ) : (
                  <span />
                )}

                {onOpenSettings && (
                  <button
                    type="button"
                    className="cat-picker-settings-btn"
                    onClick={() => {
                      closePopover(false);
                      onOpenSettings();
                    }}
                  >
                    <SettingsNavIcon size={13} />
                    <span>Manage in Settings</span>
                  </button>
                )}
              </div>
            )}
            </div>,
            document.body,
          )}
      </div>
    );
  }

  return (
    <div className={"cat-picker" + (disabled ? " is-disabled" : "")}>
      <div className="cat-picker-input-wrap">
        <input
          id={inputId}
          name={name ?? "category"}
          type="text"
          className="cat-picker-input"
          value={value}
          placeholder={placeholder}
          required={required}
          disabled={disabled}
          maxLength={160}
          autoComplete="off"
          aria-label={ariaLabel}
          onChange={(event) => {
            setTypingFilter(true);
            onChange(event.target.value, { userPicked: true });
          }}
        />
        {trimmedValue && !disabled && (
          <button
            type="button"
            className="cat-picker-clear-btn"
            aria-label="Clear category"
            onClick={() => {
              setTypingFilter(false);
              onChange("", { userPicked: true });
            }}
          >
            <svg width="13" height="13" viewBox="0 0 16 16" fill="none" aria-hidden="true">
              <path
                d="M4.5 4.5L11.5 11.5M11.5 4.5L4.5 11.5"
                stroke="currentColor"
                strokeWidth="1.7"
                strokeLinecap="round"
              />
            </svg>
          </button>
        )}
      </div>

      <div className="cat-picker-meta-row">
        <div className="cat-picker-meta-left">
          {activeMeta && (
            <span className={"cat-picker-breadcrumb " + activeMeta.tone}>
              <span
                className="cat-picker-icon-badge"
                style={{ color: activeMeta.dotColor }}
                aria-hidden="true"
              >
                <CategoryIcon icon={activeMeta.icon} size={13} />
              </span>
              {activeMeta.isSubcategory ? (
                <>
                  <span>{activeMeta.mainLabel}</span>
                  <span className="cat-picker-crumb-sep" aria-hidden="true">
                    ›
                  </span>
                  <strong>{activeMeta.label}</strong>
                </>
              ) : (
                <strong>{activeMeta.label}</strong>
              )}
            </span>
          )}
          {autoCategorized && (
            <span className="cat-picker-auto-badge">Auto-suggested</span>
          )}
        </div>

        <div className="cat-picker-meta-right">
          {hasOtherGroups && (
            <button
              type="button"
              className="cat-picker-toggle-btn"
              disabled={disabled}
              onClick={() => setShowAllGroups((prev) => !prev)}
            >
              {showAllGroups
                ? `Only ${direction === "income" ? "income" : "expense"}`
                : "Show all"}
            </button>
          )}
          {onOpenSettings && (
            <button
              type="button"
              className="cat-picker-settings-btn"
              disabled={disabled}
              onClick={onOpenSettings}
            >
              <SettingsNavIcon size={13} />
              <span>Manage in Settings</span>
            </button>
          )}
        </div>
      </div>

      {inlineSearchHits.length > 0 && (
        <div className="cat-search-results" role="group" aria-label="Matching categories">
          <span className="cat-search-heading">Matches</span>
          <div className="cat-search-list">
            {inlineSearchHits.map((hit) => (
              <button
                key={hit.id}
                type="button"
                className={"cat-search-chip " + hit.tone}
                disabled={disabled}
                onClick={() => handleSelectCategory(hit.id, hit.mainId)}
              >
                <span
                  className="cat-picker-icon-badge"
                  style={{ color: hit.dotColor }}
                  aria-hidden="true"
                >
                  <CategoryIcon icon={hit.icon} size={13} />
                </span>
                {hit.isSubcategory ? (
                  <span>
                    {hit.mainLabel} › <strong>{hit.label}</strong>
                  </span>
                ) : (
                  <strong>{hit.label}</strong>
                )}
              </button>
            ))}
          </div>
        </div>
      )}

      <div className="cat-two-tier">
        <div className="cat-main-row" role="group" aria-label="Main categories">
          {visibleMains.map((main) => {
            const isFocusedMain = activeMain?.id === main.id;
            const hasSelection =
              normalizedValue === main.id.toLowerCase() ||
              main.subcategories.some((sub) => sub.id.toLowerCase() === normalizedValue);

            return (
              <button
                key={main.id}
                type="button"
                className={
                  "cat-main-pill" +
                  (isFocusedMain ? " is-active " + main.tone : "") +
                  (hasSelection ? " has-selection" : "")
                }
                aria-pressed={isFocusedMain}
                disabled={disabled}
                onClick={() => handleMainPillClick(main)}
              >
                <span
                  className="cat-picker-icon-badge"
                  style={{ color: TONE_DOT_COLOR[main.tone] }}
                  aria-hidden="true"
                >
                  <CategoryIcon icon={main.icon} size={14} />
                </span>
                <span className="cat-main-label">{main.label}</span>
                <span className="cat-main-count">{main.subcategories.length}</span>
              </button>
            );
          })}
        </div>

        {activeMain && (
          <div className={"cat-sub-panel " + activeMain.tone}>
            <div className="cat-sub-panel-head">
              <span className="cat-sub-head-title">
                <CategoryIcon icon={activeMain.icon} size={14} />
                <span>{activeMain.label}</span>
              </span>
              <button
                type="button"
                className={
                  "cat-general-btn" +
                  (normalizedValue === activeMain.id.toLowerCase() ? " is-selected" : "")
                }
                aria-pressed={normalizedValue === activeMain.id.toLowerCase()}
                disabled={disabled}
                onClick={() => handleSelectCategory(activeMain.id, activeMain.id)}
              >
                {normalizedValue === activeMain.id.toLowerCase() && (
                  <CheckCircleIcon size={12} />
                )}
                <span>Select general {activeMain.label}</span>
              </button>
            </div>

            {activeMain.subcategories.length > 0 ? (
              <div
                className="cat-sub-grid"
                role="group"
                aria-label={`${activeMain.label} sub-categories`}
              >
                {activeMain.subcategories.map((sub) => {
                  const isSelected = normalizedValue === sub.id.toLowerCase();
                  return (
                    <button
                      key={sub.id}
                      type="button"
                      className={"cat-sub-chip" + (isSelected ? " is-selected" : "")}
                      aria-pressed={isSelected}
                      disabled={disabled}
                      onClick={() => handleSelectCategory(sub.id, activeMain.id)}
                    >
                      {isSelected ? (
                        <CheckCircleIcon size={13} className="cat-picker-check" />
                      ) : (
                        <span
                          className="cat-picker-dot"
                          style={{ backgroundColor: TONE_DOT_COLOR[activeMain.tone] }}
                          aria-hidden="true"
                        />
                      )}
                      <span>{sub.label}</span>
                    </button>
                  );
                })}
              </div>
            ) : (
              <p className="cat-sub-empty">
                No sub-categories yet — select general {activeMain.label} or add sub-categories in
                Settings.
              </p>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

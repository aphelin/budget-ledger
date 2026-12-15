"use client";

import { useMemo, useState, type CSSProperties } from "react";

import { CategoryIcon, type CategoryMainItem } from "@/lib/categories";
import { formatCents, type Overview } from "@/lib/ledger";
import {
  DEFAULT_VISIBLE_CATS,
  DONUT_CENTER,
  DONUT_RADIUS,
  DONUT_STROKE_ACTIVE,
  DONUT_STROKE_BASE,
  OTHER_SLICE_KEY,
  buildCategorySlices,
  buildDonutArcs,
  buildRingSlices,
  countEntryDirections,
} from "./data";
import type {
  CategoryDirectionFilter,
  CategoryGroupBy,
  CategorySlice,
} from "./types";

export type CategoriesViewProps = {
  entries: Overview["entries"];
  periodLabel: string;
  currency: string;
  resolvedEnd: string;
  activeTaxonomy: readonly CategoryMainItem[];
  selectedCategory: string | null;
  onSelectCategory: (key: string | null) => void;
};

export function CategoriesView({
  entries,
  periodLabel,
  currency,
  resolvedEnd,
  activeTaxonomy,
  selectedCategory,
  onSelectCategory,
}: CategoriesViewProps) {
  const [hoveredCatKey, setHoveredCatKey] = useState<string | null>(null);
  const [catDirectionChoice, setCatDirectionChoice] =
    useState<CategoryDirectionFilter | null>(null);
  const [catGroupBy, setCatGroupBy] = useState<CategoryGroupBy>("sub");
  const [showAllCats, setShowAllCats] = useState(false);

  const directionCounts = useMemo(() => countEntryDirections(entries), [entries]);

  const catDirectionFilter: CategoryDirectionFilter =
    catDirectionChoice ?? (directionCounts.expense > 0 ? "expense" : "all");

  const { activeSlices, filteredTotalCents } = useMemo(
    () =>
      buildCategorySlices({
        entries,
        catDirectionFilter,
        catGroupBy,
        activeTaxonomy,
        resolvedEnd,
      }),
    [entries, catDirectionFilter, catGroupBy, activeTaxonomy, resolvedEnd],
  );

  const ringSlices = useMemo(
    () => buildRingSlices(activeSlices, filteredTotalCents),
    [activeSlices, filteredTotalCents],
  );

  const donutArcs = useMemo(() => buildDonutArcs(ringSlices), [ringSlices]);

  const normalizedSelected = selectedCategory?.trim().toLowerCase() ?? null;

  const isSliceSelected = (slice: CategorySlice): boolean => {
    if (!normalizedSelected) return false;
    if (slice.isOtherAggregate) {
      return slice.memberKeys.includes(normalizedSelected);
    }
    if (slice.key === normalizedSelected) return true;
    if (catGroupBy === "main" && slice.memberKeys.includes(normalizedSelected)) {
      return true;
    }
    return false;
  };

  const isSliceHovered = (slice: CategorySlice): boolean => {
    if (!hoveredCatKey) return false;
    if (slice.key === hoveredCatKey) return true;
    if (slice.isOtherAggregate && slice.memberKeys.includes(hoveredCatKey)) {
      return true;
    }
    if (hoveredCatKey === OTHER_SLICE_KEY) {
      const otherArc = ringSlices.find((item) => item.isOtherAggregate);
      return Boolean(otherArc && otherArc.memberKeys.includes(slice.key));
    }
    return false;
  };

  const handleSliceActivate = (slice: CategorySlice) => {
    if (slice.isOtherAggregate) {
      setShowAllCats(true);
      return;
    }
    const exactMatch = normalizedSelected === slice.key;
    const groupMatch = catGroupBy === "main" && isSliceSelected(slice);
    if (exactMatch || groupMatch) {
      onSelectCategory(null);
    } else {
      onSelectCategory(slice.key);
    }
  };

  const activeDonutSlice = useMemo(() => {
    if (hoveredCatKey) {
      if (hoveredCatKey === OTHER_SLICE_KEY) {
        return ringSlices.find((item) => item.isOtherAggregate) ?? null;
      }
      return activeSlices.find((item) => item.key === hoveredCatKey) ?? null;
    }
    if (normalizedSelected) {
      return (
        activeSlices.find(
          (item) =>
            item.key === normalizedSelected ||
            (catGroupBy === "main" && item.memberKeys.includes(normalizedSelected)),
        ) ?? null
      );
    }
    return null;
  }, [activeSlices, ringSlices, hoveredCatKey, normalizedSelected, catGroupBy]);

  const visibleCats = showAllCats
    ? activeSlices
    : activeSlices.slice(0, DEFAULT_VISIBLE_CATS);
  const topThreeSlices = activeSlices.slice(0, 3);
  const hasMoreCats = activeSlices.length > DEFAULT_VISIBLE_CATS;
  const hasSelectedInActiveView =
    normalizedSelected !== null && activeSlices.some((slice) => isSliceSelected(slice));

  const bentoHeading =
    catDirectionFilter === "expense"
      ? "Top spending categories"
      : catDirectionFilter === "income"
        ? "Income sources"
        : "All categories";

  const donutTotalLabel =
    catDirectionFilter === "expense"
      ? "Total expenses"
      : catDirectionFilter === "income"
        ? "Total income"
        : "Total volume";

  return (
    <div
      className="analytics-categories-panel is-reworked"
      role="tabpanel"
      aria-label="Categories breakdown"
    >
      <div className="analytics-cat-toolbar">
        <div className="analytics-cat-toolbar-left">
          <div
            className="analytics-cat-seg"
            role="group"
            aria-label="Filter categories by direction"
          >
            <button
              type="button"
              aria-pressed={catDirectionFilter === "expense"}
              className={
                "analytics-cat-seg-btn" +
                (catDirectionFilter === "expense" ? " is-active" : "")
              }
              onClick={() => {
                setCatDirectionChoice("expense");
                setHoveredCatKey(null);
                setShowAllCats(false);
              }}
            >
              <span>Expenses</span>
              <span className="analytics-cat-pill-count">
                {directionCounts.expense}
              </span>
            </button>
            <button
              type="button"
              aria-pressed={catDirectionFilter === "income"}
              className={
                "analytics-cat-seg-btn" +
                (catDirectionFilter === "income" ? " is-active" : "")
              }
              onClick={() => {
                setCatDirectionChoice("income");
                setHoveredCatKey(null);
                setShowAllCats(false);
              }}
            >
              <span>Income</span>
              <span className="analytics-cat-pill-count">
                {directionCounts.income}
              </span>
            </button>
            <button
              type="button"
              aria-pressed={catDirectionFilter === "all"}
              className={
                "analytics-cat-seg-btn" +
                (catDirectionFilter === "all" ? " is-active" : "")
              }
              onClick={() => {
                setCatDirectionChoice("all");
                setHoveredCatKey(null);
                setShowAllCats(false);
              }}
            >
              <span>All</span>
              <span className="analytics-cat-pill-count">
                {directionCounts.all}
              </span>
            </button>
          </div>
        </div>

        <div className="analytics-cat-toolbar-right">
          <div
            className="analytics-cat-seg is-group-toggle"
            role="group"
            aria-label="Category grouping"
          >
            <button
              type="button"
              aria-pressed={catGroupBy === "sub"}
              className={
                "analytics-cat-seg-btn" + (catGroupBy === "sub" ? " is-active" : "")
              }
              onClick={() => {
                setCatGroupBy("sub");
                setHoveredCatKey(null);
                setShowAllCats(false);
              }}
            >
              Sub-categories
            </button>
            <button
              type="button"
              aria-pressed={catGroupBy === "main"}
              className={
                "analytics-cat-seg-btn" + (catGroupBy === "main" ? " is-active" : "")
              }
              onClick={() => {
                setCatGroupBy("main");
                setHoveredCatKey(null);
                setShowAllCats(false);
              }}
            >
              Main groups
            </button>
          </div>

          {selectedCategory && (
            <button
              type="button"
              className="analytics-cat-clear-pill"
              onClick={() => onSelectCategory(null)}
            >
              Clear filter ×
            </button>
          )}
        </div>
      </div>

      {activeSlices.length === 0 ? (
        <div className="analytics-cat-empty" role="status">
          <p className="analytics-cat-empty-text">
            No {catDirectionFilter === "income" ? "income" : "expense"} entries in{" "}
            {periodLabel}.
          </p>
          <button
            type="button"
            className="analytics-cat-empty-btn"
            onClick={() => {
              setCatDirectionChoice("all");
              setHoveredCatKey(null);
              setShowAllCats(false);
            }}
          >
            View all entries
          </button>
        </div>
      ) : (
        <>
          <div className="analytics-cat-stage">
            <div
              className="analytics-donut-wrap"
              onMouseLeave={() => setHoveredCatKey(null)}
            >
              <svg
                className="analytics-donut-svg"
                viewBox="0 0 220 220"
                role="img"
                aria-label={`${bentoHeading} distribution for ${periodLabel}`}
              >
                <circle
                  cx={DONUT_CENTER}
                  cy={DONUT_CENTER}
                  r={DONUT_RADIUS}
                  fill="none"
                  className="analytics-donut-track"
                  strokeWidth={DONUT_STROKE_BASE}
                />
                {donutArcs.map(({ slice, dashArray, dashOffset, isFullCircle }) => {
                  const isHovered = isSliceHovered(slice);
                  const isSelected = isSliceSelected(slice);
                  const isHighlighted = isHovered || (!hoveredCatKey && isSelected);
                  const isDimmed =
                    (hoveredCatKey !== null && !isHovered) ||
                    (hoveredCatKey === null &&
                      hasSelectedInActiveView &&
                      !isSelected);

                  return (
                    <circle
                      key={slice.key}
                      cx={DONUT_CENTER}
                      cy={DONUT_CENTER}
                      r={DONUT_RADIUS}
                      fill="none"
                      stroke={slice.dotColor}
                      strokeWidth={
                        isHighlighted ? DONUT_STROKE_ACTIVE : DONUT_STROKE_BASE
                      }
                      strokeLinecap={isFullCircle ? "butt" : "round"}
                      strokeDasharray={dashArray}
                      strokeDashoffset={dashOffset}
                      transform={`rotate(-90 ${DONUT_CENTER} ${DONUT_CENTER})`}
                      opacity={isDimmed ? 0.3 : 1}
                      style={{ "--arc-color": slice.dotColor } as CSSProperties}
                      className={
                        "analytics-donut-arc" +
                        (isHighlighted ? " is-active" : "") +
                        (isSelected ? " is-selected" : "")
                      }
                      tabIndex={0}
                      role="button"
                      aria-pressed={slice.isOtherAggregate ? showAllCats : isSelected}
                      aria-label={
                        slice.isOtherAggregate
                          ? `Other (${slice.otherCategoryCount} categories): ${formatCents(slice.totalCents, currency)} (${slice.sharePct}%, ${slice.count === 1 ? "1 item" : `${slice.count} items`})`
                          : `${slice.label}: ${formatCents(slice.totalCents, currency)} (${slice.sharePct}%, ${slice.count === 1 ? "1 item" : `${slice.count} items`})`
                      }
                      onMouseEnter={() => setHoveredCatKey(slice.key)}
                      onFocus={() => setHoveredCatKey(slice.key)}
                      onBlur={() => setHoveredCatKey(null)}
                      onClick={() => handleSliceActivate(slice)}
                      onKeyDown={(event) => {
                        if (event.key === "Enter" || event.key === " ") {
                          event.preventDefault();
                          handleSliceActivate(slice);
                        }
                      }}
                    />
                  );
                })}
              </svg>

              <div className="analytics-donut-center" aria-live="polite">
                {activeDonutSlice ? (
                  <>
                    <span className="analytics-donut-eyebrow">
                      <span
                        className="analytics-donut-icon"
                        style={{ color: activeDonutSlice.dotColor }}
                        aria-hidden="true"
                      >
                        <CategoryIcon icon={activeDonutSlice.icon} size={14} />
                      </span>
                      <span className="analytics-donut-cat-title">
                        {activeDonutSlice.label}
                      </span>
                    </span>
                    <span className="analytics-donut-amount">
                      {formatCents(activeDonutSlice.totalCents, currency)}
                    </span>
                    <span className="analytics-donut-sub">
                      {activeDonutSlice.sharePct}% ·{" "}
                      {activeDonutSlice.count === 1
                        ? "1 item"
                        : `${activeDonutSlice.count} items`}
                    </span>
                  </>
                ) : (
                  <>
                    <span className="analytics-donut-eyebrow">{donutTotalLabel}</span>
                    <span className="analytics-donut-amount">
                      {formatCents(filteredTotalCents, currency)}
                    </span>
                    <span className="analytics-donut-sub">
                      {activeSlices.length}{" "}
                      {catGroupBy === "main"
                        ? activeSlices.length === 1
                          ? "group"
                          : "groups"
                        : activeSlices.length === 1
                          ? "category"
                          : "categories"}
                    </span>
                  </>
                )}
              </div>
            </div>

            {topThreeSlices.length > 0 && (
              <div
                className="analytics-cat-top3"
                role="list"
                aria-label="Top categories breakdown"
                onMouseLeave={() => setHoveredCatKey(null)}
              >
                {topThreeSlices.map((slice) => {
                  const isHovered = isSliceHovered(slice);
                  const isSelected = isSliceSelected(slice);
                  const isDimmed = hoveredCatKey !== null && !isHovered;

                  return (
                    <button
                      key={`top3-${slice.key}`}
                      type="button"
                      role="listitem"
                      aria-pressed={isSelected}
                      className={
                        "analytics-cat-top3-row" +
                        (isHovered ? " is-active" : "") +
                        (isSelected ? " is-selected" : "") +
                        (isDimmed ? " is-dimmed" : "")
                      }
                      onMouseEnter={() => setHoveredCatKey(slice.key)}
                      onFocus={() => setHoveredCatKey(slice.key)}
                      onBlur={() => setHoveredCatKey(null)}
                      onClick={() => handleSliceActivate(slice)}
                    >
                      <span className="analytics-cat-top3-ident">
                        <span
                          className="analytics-cat-top3-dot"
                          style={{ backgroundColor: slice.dotColor }}
                          aria-hidden="true"
                        />
                        <span className="analytics-cat-top3-label">
                          {slice.label}
                        </span>
                      </span>
                      <span className="analytics-cat-top3-meta">
                        <span className="analytics-cat-top3-pct">
                          {slice.sharePct}%
                        </span>
                        <span className="analytics-cat-top3-amount">
                          {formatCents(slice.totalCents, currency)}
                        </span>
                      </span>
                    </button>
                  );
                })}
              </div>
            )}
          </div>

          <div className="analytics-cat-bento-col">
            <div className="analytics-cat-bento-head">
              <span className="analytics-cat-bento-title">{bentoHeading}</span>
              <span className="analytics-cat-bento-count">
                {activeSlices.length}
              </span>
            </div>

            <div
              className="analytics-cat-bento"
              role="list"
              aria-label={bentoHeading}
              onMouseLeave={() => setHoveredCatKey(null)}
            >
              {visibleCats.map((slice) => {
                const isHovered = isSliceHovered(slice);
                const isSelected = isSliceSelected(slice);
                const isDimmed = hoveredCatKey !== null && !isHovered;
                const showSubtitle =
                  catGroupBy === "sub"
                    ? slice.parentLabel
                    : slice.subCount > 1
                      ? `${slice.subCount} sub-categories`
                      : null;

                return (
                  <button
                    key={slice.key}
                    type="button"
                    role="listitem"
                    aria-pressed={isSelected}
                    className={
                      "analytics-cat-tile" +
                      (isHovered ? " is-active" : "") +
                      (isSelected ? " is-selected" : "") +
                      (isDimmed ? " is-dimmed" : "")
                    }
                    onMouseEnter={() => setHoveredCatKey(slice.key)}
                    onFocus={() => setHoveredCatKey(slice.key)}
                    onBlur={() => setHoveredCatKey(null)}
                    onClick={() => handleSliceActivate(slice)}
                  >
                    <span className="analytics-cat-tile-top">
                      <span className="analytics-cat-tile-ident">
                        <span
                          className={`cat-avatar is-mini ${slice.tone}`}
                          aria-hidden="true"
                        >
                          <CategoryIcon icon={slice.icon} size={15} />
                        </span>
                        <span className="analytics-cat-tile-titles">
                          <span className="analytics-cat-tile-name" title={slice.label}>
                            {slice.label}
                          </span>
                          {showSubtitle && (
                            <span className="analytics-cat-tile-parent">
                              {showSubtitle}
                            </span>
                          )}
                        </span>
                      </span>
                    </span>

                    <span className="analytics-cat-tile-mid">
                      <span className="analytics-cat-tile-amount">
                        {formatCents(slice.totalCents, currency)}
                      </span>
                      <span className="analytics-cat-tile-meta">
                        <span className="analytics-cat-tile-count">
                          {slice.count === 1 ? "1 item" : `${slice.count} items`}
                        </span>
                        <span className="analytics-cat-pct-pill">
                          {slice.sharePct}%
                        </span>
                      </span>
                    </span>

                    <span className="analytics-cat-bar-track" aria-hidden="true">
                      <span
                        className="analytics-cat-bar-fill"
                        style={{
                          width: `${Math.max(5, Math.min(100, slice.sharePct))}%`,
                          backgroundColor: slice.dotColor,
                        }}
                      />
                    </span>
                  </button>
                );
              })}
            </div>

            {hasMoreCats && (
              <button
                type="button"
                className="analytics-cat-more-btn"
                aria-expanded={showAllCats}
                onClick={() => setShowAllCats((prev) => !prev)}
              >
                <span>
                  {showAllCats
                    ? "Show top 6"
                    : `Show all ${activeSlices.length} ${catGroupBy === "main" ? "groups" : "categories"}`}
                </span>
                <svg
                  className={
                    "analytics-cat-more-chevron" +
                    (showAllCats ? " is-expanded" : "")
                  }
                  width="14"
                  height="14"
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
            )}
          </div>
        </>
      )}
    </div>
  );
}

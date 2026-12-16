import type { ReactElement } from "react";

import {
  CATEGORY_ICON_OPTIONS,
  renderCategoryIconSvg,
  type CategoryIconKey,
} from "./category-icons";
import { currencyMinorUnits } from "./money";
import {
  ALL_CATEGORIES,
  CATEGORY_IDS,
  CATEGORY_TONE_OPTIONS,
  DEFAULT_CATEGORY_TAXONOMY,
  EXPENSE_CATEGORIES,
  INCOME_CATEGORIES,
  POPULAR_BUDGET_CATEGORIES,
  QUICK_EXPENSE_CATEGORY_IDS,
  QUICK_INCOME_CATEGORY_IDS,
  TONE_DOT_COLOR,
  getCategoryMeta,
  getMainCategoryFor,
  inferClientCategory,
  resolveTaxonomy,
  slugifyCategoryId,
  type CategoryGroup,
  type CategoryMainItem,
  type CategoryMeta,
  type CategorySubItem,
  type CategoryTaxonomyResponse,
  type CategoryTone,
  type ResolvedCategoryMeta,
} from "./category-taxonomy";

export {
  ALL_CATEGORIES,
  CATEGORY_ICON_OPTIONS,
  CATEGORY_IDS,
  CATEGORY_TONE_OPTIONS,
  DEFAULT_CATEGORY_TAXONOMY,
  EXPENSE_CATEGORIES,
  INCOME_CATEGORIES,
  POPULAR_BUDGET_CATEGORIES,
  QUICK_EXPENSE_CATEGORY_IDS,
  QUICK_INCOME_CATEGORY_IDS,
  TONE_DOT_COLOR,
  getCategoryMeta,
  getMainCategoryFor,
  inferClientCategory,
  renderCategoryIconSvg,
  resolveTaxonomy,
  slugifyCategoryId,
  type CategoryGroup,
  type CategoryIconKey,
  type CategoryMainItem,
  type CategoryMeta,
  type CategorySubItem,
  type CategoryTaxonomyResponse,
  type CategoryTone,
  type ResolvedCategoryMeta,
};

/**
 * Formats an FX amount with currency symbol + ISO code without duplicating the ISO code
 * (e.g. "€100.00 EUR", "$74.00 USD", "GEL 200.00").
 */
export function formatFxAmount(amount: number, currency: string): string {
  const safeAmount = Number.isFinite(amount) ? amount : 0;
  const code = (currency || "USD").trim().toUpperCase();

  if (!/^[A-Z]{3}$/.test(code)) {
    const plain = new Intl.NumberFormat("en-US", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    }).format(safeAmount);
    return code ? `${plain} ${code}` : plain;
  }

  const digits = currencyMinorUnits(code);
  let formatted: string;
  try {
    formatted = new Intl.NumberFormat("en-US", {
      style: "currency",
      currency: code,
      minimumFractionDigits: digits,
      maximumFractionDigits: digits,
    })
      .format(safeAmount)
      .replace(/\u00a0/g, " ");
  } catch {
    const plain = new Intl.NumberFormat("en-US", {
      minimumFractionDigits: digits,
      maximumFractionDigits: digits,
    }).format(safeAmount);
    return `${code} ${plain}`;
  }

  if (formatted.toUpperCase().includes(code)) {
    return formatted;
  }
  return `${formatted} ${code}`;
}

export type CategoryIconProps = {
  icon?: CategoryIconKey;
  category?: string | null;
  direction?: "income" | "expense" | null;
  taxonomy?: readonly CategoryMainItem[] | null;
  size?: number;
  className?: string;
};

export function CategoryIcon({
  icon,
  category,
  direction,
  taxonomy,
  size = 18,
  className,
}: CategoryIconProps): ReactElement {
  const resolvedIcon = icon ?? getCategoryMeta(category ?? null, direction, taxonomy).icon;
  return renderCategoryIconSvg(resolvedIcon, size, className);
}

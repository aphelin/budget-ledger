import { CATEGORY_IDS } from "./category-taxonomy";

export const LEDGER_CATEGORIES = CATEGORY_IDS;

export type {
  Answer,
  AuthStatus,
  AuthUser,
  BudgetList,
  CadenceUnit,
  CategoryBudget,
  ChatTurn,
  Draft,
  FxRatesResponse,
  LedgerDocument,
  LedgerEntry,
  MonthlyBreakdownItem,
  Overview,
  PeriodSelection,
  ProposedAction,
  ProposedActionType,
  Subscription,
  SubscriptionCreatePayload,
  SubscriptionListResponse,
  SubscriptionStatus,
  SubscriptionSummary,
  SubscriptionUpdatePayload,
  WorkspaceMeta,
} from "./types";

export {
  CALENDAR_MONTH_NAMES,
  CALENDAR_MONTH_SHORT,
  computeAnnualEquivalentNumber,
  computeFirstOccurrenceClient,
  computeMonthlyEquivalentNumber,
  entryBaseCents,
  exportEntriesCsv,
  fileKindBadge,
  formatBytes,
  formatCadenceLabelClient,
  formatCents,
  formatCompactTokens,
  formatLongIsoDate,
  formatRateSuffix,
  formatRenewalCountdown,
  formatScheduleSummaryClient,
  isSubscriptionActionType,
  localMonth,
  money,
  monthBounds,
  monthLabel,
  netCash,
  normalizeAmountInput,
  ordinalDay,
  parseChatConfirmationIntent,
  parseFxRates,
  periodBounds,
  shiftIsoDate,
  shiftMonth,
  shiftPeriod,
  shortDate,
  splitCurrencyOptical,
  syncLedgerClock,
  titleCase,
  toCents,
  todayIso,
  totalUnpaid,
} from "./formatters";

export { buildApprovableDraft } from "./draft-form";

export type { DocumentFileInfo } from "./api-client";

export {
  ApiError,
  LOGGED_OUT,
  UNAUTHORIZED_EVENT,
  api,
  apiDelete,
  apiPatch,
  apiPut,
  authApi,
  documentFileInfo,
  errorMessage,
  fetchJson,
  filenameFromDisposition,
  getErrorStatus,
  isApiError,
  json,
  materializeDueSubscriptions,
  originalUrl,
  overviewQuery,
  parseRetryAfterSeconds,
  subscribeUnauthorized,
} from "./api-client";

const FOCUSABLE_SELECTOR =
  'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

export function trapDialogFocusKeyDown(
  event: KeyboardEvent,
  container: HTMLElement | null,
): void {
  if (event.key !== "Tab" || !container) return;
  const focusable = Array.from(
    container.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR),
  ).filter((el) => {
    if (el.offsetParent === null && getComputedStyle(el).position !== "fixed") return false;
    return !el.hasAttribute("aria-hidden");
  });
  if (focusable.length === 0) {
    event.preventDefault();
    container.focus();
    return;
  }
  const first = focusable[0];
  const last = focusable[focusable.length - 1];
  const active = document.activeElement as HTMLElement | null;
  if (event.shiftKey) {
    if (!active || active === first || !container.contains(active)) {
      event.preventDefault();
      last.focus();
    }
  } else if (!active || active === last || !container.contains(active)) {
    event.preventDefault();
    first.focus();
  }
}

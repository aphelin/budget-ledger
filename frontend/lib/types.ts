export type CadenceUnit = "day" | "week" | "month" | "year";
export type SubscriptionStatus = "active" | "paused" | "cancelled";

export type Draft = {
  direction: "income" | "expense" | null;
  status: "paid" | "open" | null;
  counterparty: string | null;
  reference: string | null;
  description: string | null;
  category: string | null;
  amount: string | null;
  currency: string | null;
  issued_on: string | null;
  paid_on: string | null;
  evidence: string | null;
  is_recurring?: boolean;
  cadence_unit?: CadenceUnit | null;
  cadence_interval?: number | null;
  billing_day?: number | null;
  billing_month?: number | null;
};

export type LedgerDocument = {
  id: string;
  filename: string;
  status: "pending" | "approved" | "rejected";
  created_at: string;
  draft: Draft | null;
  source: { label: string; text: string } | null;
};

export type LedgerEntry = Draft & {
  id: string;
  document_id: string;
  base_amount?: string | null;
  base_currency?: string | null;
  fx_rate?: string | null;
  subscription_id?: string | null;
  billing_period_date?: string | null;
  cadence_label?: string | null;
};

export type Subscription = {
  id: string;
  source_document_id: string | null;
  direction: "income" | "expense";
  status: SubscriptionStatus;
  counterparty: string;
  description: string;
  category: string;
  amount: string;
  currency: string;
  base_amount: string;
  base_currency: string;
  fx_rate: string;
  monthly_equivalent: string;
  cadence_unit: CadenceUnit;
  cadence_interval: number;
  cadence_label: string;
  schedule_summary: string;
  billing_day: number | null;
  billing_month: number | null;
  start_on: string;
  next_charge_on: string;
  last_charged_on: string | null;
  end_on: string | null;
  paused_at: string | null;
  cancelled_at: string | null;
  notes: string | null;
  charge_count: number;
  created_at: string;
  updated_at: string;
};

export type SubscriptionSummary = {
  currency: string;
  active_count: number;
  paused_count: number;
  cancelled_count: number;
  monthly_recurring_expenses: string;
  monthly_recurring_income: string;
  annual_recurring_expenses: string;
  upcoming_30d_total: string;
  upcoming_count: number;
};

export type SubscriptionListResponse = {
  summary: SubscriptionSummary;
  subscriptions: Subscription[];
};

export type SubscriptionCreatePayload = {
  counterparty: string;
  description?: string | null;
  category?: string | null;
  direction?: "income" | "expense";
  amount: string;
  currency?: string | null;
  cadence_unit?: CadenceUnit;
  cadence_interval?: number;
  billing_day?: number | null;
  billing_month?: number | null;
  start_on?: string | null;
  next_charge_on?: string | null;
  end_on?: string | null;
  source_document_id?: string | null;
  notes?: string | null;
};

export type SubscriptionUpdatePayload = {
  counterparty?: string | null;
  description?: string | null;
  category?: string | null;
  direction?: "income" | "expense" | null;
  status?: SubscriptionStatus | null;
  amount?: string | null;
  currency?: string | null;
  cadence_unit?: CadenceUnit | null;
  cadence_interval?: number | null;
  billing_day?: number | null;
  billing_month?: number | null;
  next_charge_on?: string | null;
  end_on?: string | null;
  clear_end_on?: boolean;
  notes?: string | null;
};

export type AuthUser = {
  id: string;
  email: string;
  name: string;
  is_guest: boolean;
};

export type AuthStatus = {
  authenticated: boolean;
  auto_demo?: boolean;
  user: AuthUser | null;
  demo_documents?: number;
  base_currency?: string;
};

export type FxRatesResponse = {
  base_currency: string;
  rates_to_usd: Record<string, string>;
  supported_currencies: string[];
};

export type MonthlyBreakdownItem = {
  month: string;
  label: string;
  income: string;
  expenses: string;
  open_income: string;
  open_expenses: string;
  count: number;
};

export type Overview = {
  month: string;
  start_date?: string | null;
  end_date?: string | null;
  range_label?: string | null;
  all_time?: boolean;
  monthly_breakdown?: MonthlyBreakdownItem[];
  currency: string;
  income: string;
  expenses: string;
  open_income: string;
  open_expenses: string;
  entries: LedgerEntry[];
};

export type ProposedActionType =
  | "mark_paid"
  | "mark_open"
  | "update_entry"
  | "delete_entry"
  | "create_entry"
  | "set_budget"
  | "create_subscription"
  | "update_subscription"
  | "cancel_subscription"
  | "pause_subscription"
  | "resume_subscription"
  | "delete_subscription";

export type ProposedAction = {
  action_type: ProposedActionType;
  label: string;
  change_summary?: string;
  entry_id?: string | null;
  document_id?: string | null;
  counterparty?: string | null;
  reference?: string | null;
  amount?: string | null;
  currency?: string | null;
  base_amount?: string | null;
  base_currency?: string | null;
  category?: string | null;
  direction?: "income" | "expense" | null;
  status?: "paid" | "open" | null;
  issued_on?: string | null;
  paid_on?: string | null;
  description?: string | null;
  evidence?: string | null;
  monthly_limit?: string | null;
  subscription_id?: string | null;
  subscription_status?: SubscriptionStatus | null;
  cadence_unit?: CadenceUnit | null;
  cadence_interval?: number | null;
  cadence_label?: string | null;
  schedule_summary?: string | null;
  billing_day?: number | null;
  billing_month?: number | null;
  start_on?: string | null;
  next_charge_on?: string | null;
  previous_cadence_label?: string | null;
  previous_amount?: string | null;
  monthly_equivalent?: string | null;
};

export type Answer = {
  answer: string;
  citations: { document_id: string; filename: string; label: string; excerpt: string }[];
  summary: Overview | null;
  proposed_actions?: ProposedAction[];
  subscriptions_overview?: SubscriptionListResponse | null;
};

export type ChatTurn = {
  role: "user" | "assistant";
  content: string;
};

export type WorkspaceMeta = {
  currency: string;
  provider: string;
  model: string;
  recorded_months: string[];
  total_entries: number;
  total_documents: number;
  cerebras_tokens_used?: number | null;
  cerebras_token_limit?: number | null;
  /** The ledger's date (YYYY-MM-DD) in `timezone`; billing and default periods follow it. */
  today: string;
  /** IANA timezone of the ledger's calendar. */
  timezone: string;
};

export type CategoryBudget = {
  category: string;
  monthly_limit: string;
};

export type BudgetList = {
  currency: string;
  budgets: CategoryBudget[];
};

export type PeriodSelection =
  | { mode: "month"; month: string }
  | { mode: "months"; startMonth: string; endMonth: string }
  | { mode: "days"; startDate: string; endDate: string };

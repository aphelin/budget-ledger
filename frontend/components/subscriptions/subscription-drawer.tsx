"use client";

import { useEffect, useId, useMemo, useRef, useState, type FormEvent } from "react";
import { createPortal } from "react-dom";

import {
  formatFxAmount,
  inferClientCategory,
  type CategoryMainItem,
} from "@/lib/categories";
import { CategoryPicker } from "../category-picker";
import { DatePicker } from "../date-picker";
import {
  CURRENCY_SELECT_OPTIONS,
  SUPPORTED_CURRENCY_COUNT,
  convertAmountClientStrict,
  isSupportedCurrency,
} from "../fx-converter";
import { GlassSelect, type GlassSelectOption } from "../glass-select";
import {
  CALENDAR_MONTH_NAMES,
  api,
  apiDelete,
  apiPatch,
  computeAnnualEquivalentNumber,
  computeFirstOccurrenceClient,
  computeMonthlyEquivalentNumber,
  errorMessage,
  formatCadenceLabelClient,
  formatLongIsoDate,
  formatRateSuffix,
  formatScheduleSummaryClient,
  json,
  money,
  normalizeAmountInput,
  todayIso,
  trapDialogFocusKeyDown,
  type CadenceUnit,
  type Subscription,
  type SubscriptionCreatePayload,
  type SubscriptionUpdatePayload,
} from "@/lib/ledger";
import { SubscriptionNavIcon } from "../nav-icons";
import { useToast } from "../toast";
import { useAnimatedPresence } from "../use-animated-presence";

type CadencePreset = "monthly" | "quarterly" | "yearly" | "weekly" | "daily" | "custom";

const DIRECTION_OPTIONS: GlassSelectOption[] = [
  { value: "expense", label: "Expense", dotColor: "var(--dot-rose, #be123c)", hint: "Recurring bill or tool" },
  { value: "income", label: "Income", dotColor: "var(--dot-moss, #4d7c0f)", hint: "Recurring retainer or salary" },
];

const CADENCE_PRESET_OPTIONS: GlassSelectOption[] = [
  { value: "monthly", label: "Monthly", hint: "Billed every month" },
  { value: "quarterly", label: "Every 3 months", hint: "Quarterly billing cycle" },
  { value: "yearly", label: "Yearly", hint: "Annual renewal date" },
  { value: "weekly", label: "Weekly", hint: "Billed every 7 days" },
  { value: "daily", label: "Daily", hint: "Billed every day" },
  { value: "custom", label: "Custom interval", hint: "Every N days, weeks, months, or years" },
];

const CADENCE_UNIT_OPTIONS: GlassSelectOption[] = [
  { value: "month", label: "Months" },
  { value: "year", label: "Years" },
  { value: "week", label: "Weeks" },
  { value: "day", label: "Days" },
];

const BILLING_MONTH_OPTIONS: GlassSelectOption[] = CALENDAR_MONTH_NAMES.map((name, idx) => ({
  value: String(idx + 1),
  label: name,
}));

function presetForCadence(unit: CadenceUnit, interval: number): CadencePreset {
  if (unit === "month" && interval === 1) return "monthly";
  if (unit === "month" && interval === 3) return "quarterly";
  if (unit === "year" && interval === 1) return "yearly";
  if (unit === "week" && interval === 1) return "weekly";
  if (unit === "day" && interval === 1) return "daily";
  return "custom";
}

function clampInt(raw: string, min: number, max: number): number | null {
  const trimmed = raw.trim();
  if (!trimmed) return null;
  const num = Number(trimmed);
  if (!Number.isFinite(num)) return null;
  return Math.max(min, Math.min(max, Math.round(num)));
}

export type SubscriptionDrawerProps = {
  open: boolean;
  subscription: Subscription | null;
  currency: string;
  fxRates?: Record<string, number>;
  taxonomy?: readonly CategoryMainItem[];
  onOpenSettings?: () => void;
  onClose: () => void;
  onSaved: (saved: Subscription, isEdit: boolean) => void;
  onDeleted?: (id: string) => void;
};

export function SubscriptionDrawer({
  open,
  subscription,
  currency,
  fxRates,
  taxonomy,
  onOpenSettings,
  onClose,
  onSaved,
  onDeleted,
}: SubscriptionDrawerProps) {
  const directionId = useId();
  const currencyId = useId();
  const categoryInputId = useId();
  const presetId = useId();
  const unitId = useId();
  const billingMonthId = useId();
  const startDateId = useId();
  const nextChargeId = useId();
  const endDateId = useId();

  const { toast } = useToast();
  const presence = useAnimatedPresence(open, 190);
  const sheetRef = useRef<HTMLDivElement>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);
  const focusOpenRef = useRef(false);

  const lastSubRef = useRef<Subscription | null>(subscription);
  if (open) {
    lastSubRef.current = subscription;
  }
  const activeSub = open ? subscription : lastSubRef.current;
  const isEdit = Boolean(activeSub);

  const todayStr = todayIso();
  const todayDay = Number(todayStr.slice(8, 10)) || 1;
  const todayMonth = Number(todayStr.slice(5, 7)) || 1;

  const [direction, setDirection] = useState<"expense" | "income">("expense");
  const [counterparty, setCounterparty] = useState("");
  const [description, setDescription] = useState("");
  const [category, setCategory] = useState("software");
  const [categoryTouched, setCategoryTouched] = useState(false);
  const [autoCategorized, setAutoCategorized] = useState(false);
  const [amount, setAmount] = useState("");
  const [curr, setCurr] = useState(currency);
  const [preset, setPreset] = useState<CadencePreset>("monthly");
  const [cadenceUnit, setCadenceUnit] = useState<CadenceUnit>("month");
  const [cadenceInterval, setCadenceInterval] = useState("1");
  const [billingDay, setBillingDay] = useState(String(todayDay));
  const [billingMonth, setBillingMonth] = useState(String(todayMonth));
  const [startOn, setStartOn] = useState(todayStr);
  const [nextChargeOn, setNextChargeOn] = useState("");
  const [endOn, setEndOn] = useState("");
  const [notes, setNotes] = useState("");

  const [saving, setSaving] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const [deleteEntries, setDeleteEntries] = useState(false);
  const [formError, setFormError] = useState("");

  const busy = saving || deleting;
  const drawerBusyRef = useRef(false);
  const wasOpenRef = useRef(false);
  const prevSubIdRef = useRef<string | null>(subscription?.id ?? null);

  useEffect(() => {
    const wasOpen = wasOpenRef.current;
    wasOpenRef.current = open;
    if (!open) return;

    const nextSubId = subscription?.id ?? null;
    if (wasOpen && prevSubIdRef.current === nextSubId) return;
    prevSubIdRef.current = nextSubId;
    drawerBusyRef.current = false;
    setSaving(false);
    setDeleting(false);

    const nowIso = todayIso();
    const nowDay = Number(nowIso.slice(8, 10)) || 1;
    const nowMonth = Number(nowIso.slice(5, 7)) || 1;

    if (subscription) {
      setDirection(subscription.direction);
      setCounterparty(subscription.counterparty);
      setDescription(subscription.description);
      setCategory(subscription.category);
      setCategoryTouched(true);
      setAutoCategorized(false);
      setAmount(subscription.amount);
      setCurr((subscription.currency?.trim() || currency || "USD").toUpperCase());
      setCadenceUnit(subscription.cadence_unit);
      setCadenceInterval(String(subscription.cadence_interval));
      setPreset(presetForCadence(subscription.cadence_unit, subscription.cadence_interval));
      setBillingDay(
        subscription.billing_day !== null
          ? String(subscription.billing_day)
          : String(Number(subscription.start_on.slice(8, 10)) || nowDay),
      );
      setBillingMonth(
        subscription.billing_month !== null
          ? String(subscription.billing_month)
          : String(Number(subscription.start_on.slice(5, 7)) || nowMonth),
      );
      setStartOn(subscription.start_on);
      setNextChargeOn(subscription.next_charge_on);
      setEndOn(subscription.end_on ?? "");
      setNotes(subscription.notes ?? "");
    } else {
      setDirection("expense");
      setCounterparty("");
      setDescription("");
      setCategory("software");
      setCategoryTouched(false);
      setAutoCategorized(false);
      setAmount("");
      setCurr((currency || "USD").toUpperCase());
      setPreset("monthly");
      setCadenceUnit("month");
      setCadenceInterval("1");
      setBillingDay(String(nowDay));
      setBillingMonth(String(nowMonth));
      setStartOn(nowIso);
      setNextChargeOn("");
      setEndOn("");
      setNotes("");
    }
    setConfirmingDelete(false);
    setDeleteEntries(false);
    setFormError("");
    // Intentionally omit `currency` / `todayDay` / `todayMonth` so unsaved edits are preserved while open
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, subscription]);

  useEffect(() => {
    if (open && !focusOpenRef.current) {
      focusOpenRef.current = true;
      previousFocusRef.current =
        typeof document !== "undefined" && document.activeElement instanceof HTMLElement
          ? document.activeElement
          : null;
      const timer = window.setTimeout(() => {
        const sheet = sheetRef.current;
        if (!sheet) return;
        const firstFocusable = sheet.querySelector<HTMLElement>(
          'input:not([disabled]), button:not([disabled]), [tabindex]:not([tabindex="-1"])',
        );
        (firstFocusable ?? sheet).focus();
      }, 30);
      return () => window.clearTimeout(timer);
    }
    if (!open && focusOpenRef.current) {
      focusOpenRef.current = false;
      const prev = previousFocusRef.current;
      previousFocusRef.current = null;
      if (prev && prev.isConnected) prev.focus();
    }
  }, [open]);

  useEffect(() => {
    return () => {
      if (focusOpenRef.current) {
        focusOpenRef.current = false;
        const prev = previousFocusRef.current;
        previousFocusRef.current = null;
        if (prev && prev.isConnected) prev.focus();
      }
    };
  }, []);

  useEffect(() => {
    if (!open) return;
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Tab") {
        trapDialogFocusKeyDown(event, sheetRef.current);
        return;
      }
      if (event.defaultPrevented) return;
      if (event.key === "Escape" && !busy) {
        onClose();
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [open, busy, onClose]);

  function handlePresetChange(next: string) {
    const typed = next as CadencePreset;
    setPreset(typed);
    if (typed === "monthly") {
      setCadenceUnit("month");
      setCadenceInterval("1");
    } else if (typed === "quarterly") {
      setCadenceUnit("month");
      setCadenceInterval("3");
    } else if (typed === "yearly") {
      setCadenceUnit("year");
      setCadenceInterval("1");
    } else if (typed === "weekly") {
      setCadenceUnit("week");
      setCadenceInterval("1");
    } else if (typed === "daily") {
      setCadenceUnit("day");
      setCadenceInterval("1");
    }
  }

  function syncAutoCategory(nextCounterparty: string, nextDescription: string, nextDir: "expense" | "income") {
    if (categoryTouched) return;
    const inferred = inferClientCategory(nextCounterparty, nextDescription, nextDir);
    if (inferred) {
      setCategory(inferred);
      setAutoCategorized(true);
    }
  }

  const normalizedCurr = (curr.trim() || currency || "USD").toUpperCase();
  const currencySupported = isSupportedCurrency(normalizedCurr, fxRates);

  const currencyOptions = useMemo<GlassSelectOption[]>(() => {
    const code = normalizedCurr;
    if (!code || CURRENCY_SELECT_OPTIONS.some((opt) => opt.value === code)) {
      return CURRENCY_SELECT_OPTIONS;
    }
    return [{ value: code, label: `${code} (unsupported)` }, ...CURRENCY_SELECT_OPTIONS];
  }, [normalizedCurr]);

  const parsedInterval = clampInt(cadenceInterval, 1, 366) ?? 1;
  const parsedBillingDay =
    cadenceUnit === "month" || cadenceUnit === "year" ? clampInt(billingDay, 1, 31) : null;
  const parsedBillingMonth = cadenceUnit === "year" ? clampInt(billingMonth, 1, 12) : null;

  const fxPreview = useMemo(() => {
    const from = normalizedCurr;
    const base = currency.trim().toUpperCase();
    if (!from || !base || from === base || !currencySupported) return null;
    const normalized = normalizeAmountInput(amount);
    const numeric = normalized ? Number(normalized) : Number.NaN;
    if (!Number.isFinite(numeric) || numeric <= 0) return null;
    const converted = convertAmountClientStrict(numeric, from, base, fxRates);
    if (converted === null) return null;
    return `${formatFxAmount(numeric, from)} → ${formatFxAmount(converted, base)}`;
  }, [amount, normalizedCurr, currency, currencySupported, fxRates]);

  const schedulePreview = useMemo(() => {
    const summaryText = formatScheduleSummaryClient(
      cadenceUnit,
      parsedInterval,
      parsedBillingDay,
      parsedBillingMonth,
    );
    const computedNext =
      isEdit && nextChargeOn.trim()
        ? nextChargeOn.trim()
        : computeFirstOccurrenceClient(
            startOn || todayIso(),
            cadenceUnit,
            parsedInterval,
            parsedBillingDay,
            parsedBillingMonth,
          );
    const normalized = normalizeAmountInput(amount);
    const numeric = normalized ? Number(normalized) : Number.NaN;
    const from = normalizedCurr;
    const base = currency.trim().toUpperCase();
    let monthlyBase: number | null = null;
    let annualBase: number | null = null;
    if (Number.isFinite(numeric) && numeric > 0 && currencySupported) {
      const inBase =
        from && base && from !== base
          ? convertAmountClientStrict(numeric, from, base, fxRates)
          : numeric;
      if (inBase !== null) {
        monthlyBase = computeMonthlyEquivalentNumber(inBase, cadenceUnit, parsedInterval);
        annualBase = computeAnnualEquivalentNumber(inBase, cadenceUnit, parsedInterval);
      }
    }
    return {
      summaryText,
      nextLabel: formatLongIsoDate(computedNext),
      monthlyBase,
      annualBase,
    };
  }, [
    cadenceUnit,
    parsedInterval,
    parsedBillingDay,
    parsedBillingMonth,
    isEdit,
    nextChargeOn,
    startOn,
    amount,
    normalizedCurr,
    currency,
    currencySupported,
    fxRates,
  ]);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || drawerBusyRef.current) return;
    setFormError("");

    const cleanCp = counterparty.trim();
    if (!cleanCp) {
      setFormError("Enter a vendor or counterparty name.");
      return;
    }
    const normalizedAmt = normalizeAmountInput(amount);
    const numAmt = normalizedAmt ? Number(normalizedAmt) : Number.NaN;
    if (!normalizedAmt || !Number.isFinite(numAmt) || numAmt <= 0) {
      setFormError("Enter an amount greater than zero.");
      return;
    }
    const cleanCurr = normalizedCurr;
    if (!isSupportedCurrency(cleanCurr, fxRates)) {
      setFormError(
        `${cleanCurr} is not in the ${SUPPORTED_CURRENCY_COUNT} supported FX currencies. Choose a supported currency before saving.`,
      );
      return;
    }
    const cleanCat = category.trim() || (direction === "income" ? "revenue" : "software");
    const cleanDesc =
      description.trim() ||
      `${cleanCp} (${formatCadenceLabelClient(cadenceUnit, parsedInterval, parsedBillingDay, parsedBillingMonth)})`;

    drawerBusyRef.current = true;
    setSaving(true);
    try {
      if (isEdit && activeSub) {
        const payload: SubscriptionUpdatePayload = {
          counterparty: cleanCp,
          description: cleanDesc,
          category: cleanCat,
          direction,
          amount: numAmt.toFixed(2),
          currency: cleanCurr,
          cadence_unit: cadenceUnit,
          cadence_interval: parsedInterval,
          billing_day: parsedBillingDay,
          billing_month: parsedBillingMonth,
          next_charge_on: nextChargeOn.trim() || undefined,
          end_on: endOn.trim() || null,
          clear_end_on: !endOn.trim() && Boolean(activeSub.end_on),
          notes: notes.trim() || null,
        };
        const updated = await apiPatch<Subscription>(
          "/subscriptions/" + encodeURIComponent(activeSub.id),
          payload,
        );
        toast({
          tone: "success",
          title: "Subscription updated",
          description: `${updated.counterparty} · ${updated.cadence_label}`,
        });
        onSaved(updated, true);
      } else {
        const payload: SubscriptionCreatePayload = {
          counterparty: cleanCp,
          description: cleanDesc,
          category: cleanCat,
          direction,
          amount: numAmt.toFixed(2),
          currency: cleanCurr,
          cadence_unit: cadenceUnit,
          cadence_interval: parsedInterval,
          billing_day: parsedBillingDay,
          billing_month: parsedBillingMonth,
          start_on: startOn.trim() || todayIso(),
          end_on: endOn.trim() || null,
          notes: notes.trim() || null,
        };
        const created = await api<Subscription>("/subscriptions", json(payload));
        toast({
          tone: "success",
          title: "Subscription added",
          description: `${created.counterparty} · ${money(created.amount, created.currency)}${formatRateSuffix(created.cadence_unit, created.cadence_interval)}`,
        });
        onSaved(created, false);
      }
    } catch (error) {
      const msg = errorMessage(error);
      setFormError(msg);
      toast({ tone: "warning", title: "Could not save subscription", description: msg });
      drawerBusyRef.current = false;
      setSaving(false);
    }
  }

  async function handleDelete() {
    if (!activeSub || busy || drawerBusyRef.current) return;
    drawerBusyRef.current = true;
    setFormError("");
    setDeleting(true);
    try {
      const qs = deleteEntries ? "?delete_entries=true" : "";
      await apiDelete<{ deleted: boolean; subscription_id: string; deleted_entries: number }>(
        "/subscriptions/" + encodeURIComponent(activeSub.id) + qs,
      );
      toast({
        tone: "danger",
        title: "Subscription deleted",
        description: deleteEntries
          ? `Removed ${activeSub.counterparty} and its billed ledger entries.`
          : `Removed ${activeSub.counterparty}. Past ledger entries were kept.`,
      });
      onDeleted?.(activeSub.id);
    } catch (error) {
      const msg = errorMessage(error);
      setFormError(msg);
      toast({ tone: "warning", title: "Could not delete subscription", description: msg });
      drawerBusyRef.current = false;
      setDeleting(false);
    }
  }

  if (!presence.mounted || typeof document === "undefined") return null;

  return createPortal(
    <div
      className="drawer-backdrop"
      data-state={presence.state}
      style={presence.state === "closing" ? { pointerEvents: "none" } : undefined}
      role="dialog"
      aria-modal="true"
      aria-label={isEdit ? `Edit ${activeSub?.counterparty ?? "subscription"}` : "Add recurring subscription"}
      onClick={(event) => {
        if (event.target === event.currentTarget && !busy && open) onClose();
      }}
    >
      <div ref={sheetRef} tabIndex={-1} className="drawer-sheet" data-state={presence.state}>
        <div className="drawer-grab-handle" aria-hidden="true" />
        <div className="drawer-head">
          <div className="drawer-title-wrap">
            <span className="sub-orbit-badge is-tone-create" aria-hidden="true">
              <SubscriptionNavIcon size={15} />
            </span>
            <h2>{isEdit ? "Edit subscription" : "Add subscription"}</h2>
          </div>
          <button className="btn btn-ghost" type="button" disabled={busy} onClick={onClose}>
            Close
          </button>
        </div>

        <div className="drawer-body">
          <form className="drawer-form" onSubmit={handleSubmit} aria-label="Subscription form">
            {formError && (
              <p className="msg-error" role="alert">
                {formError}
              </p>
            )}

            {/* Live Schedule Preview Banner */}
            <div className="sub-drawer-preview" role="status" aria-live="polite">
              <div className="sub-drawer-preview-main">
                <span className="sub-drawer-preview-next">
                  Next charge: <strong>{schedulePreview.nextLabel}</strong>
                </span>
                <span className="sub-drawer-preview-rule">{schedulePreview.summaryText}</span>
              </div>
              {schedulePreview.monthlyBase !== null && schedulePreview.annualBase !== null && (
                <div className="sub-drawer-preview-rates">
                  <span>{money(schedulePreview.monthlyBase.toFixed(2), currency)}/mo</span>
                  <span aria-hidden="true">·</span>
                  <span>{money(schedulePreview.annualBase.toFixed(2), currency)}/yr</span>
                </div>
              )}
            </div>

            <fieldset className="review-fields" disabled={busy}>
              <label className="full-field">
                Counterparty / Service
                <input
                  name="counterparty"
                  placeholder="e.g. Netflix, Cloudflare, Adobe Creative Cloud"
                  value={counterparty}
                  onChange={(event) => {
                    const next = event.target.value;
                    setCounterparty(next);
                    syncAutoCategory(next, description, direction);
                  }}
                  maxLength={160}
                  required
                />
              </label>

              <label>
                Amount
                <input
                  name="amount"
                  inputMode="decimal"
                  placeholder="17.99"
                  value={amount}
                  onChange={(event) => setAmount(event.target.value)}
                  required
                />
              </label>

              <div className="glass-field">
                <label htmlFor={currencyId}>Currency</label>
                <GlassSelect
                  id={currencyId}
                  name="currency"
                  ariaLabel="Currency"
                  value={normalizedCurr}
                  options={currencyOptions}
                  disabled={busy}
                  required
                  onChange={(next) => {
                    setCurr(next.toUpperCase());
                    setFormError("");
                  }}
                />
              </div>

              {!currencySupported && (
                <p className="msg-error full-field" role="alert">
                  {normalizedCurr} is not in the {SUPPORTED_CURRENCY_COUNT} supported FX currencies. Choose a supported currency before saving.
                </p>
              )}

              {fxPreview && (
                <div className="fx-preview-pill full-field" role="status" aria-live="polite">
                  <span className="fx-preview-dot" aria-hidden="true" />
                  <span className="fx-preview-label">Base conversion</span>
                  <span className="fx-preview-value">{fxPreview}</span>
                </div>
              )}

              <div className="glass-field">
                <label htmlFor={directionId}>Direction</label>
                <GlassSelect
                  id={directionId}
                  name="direction"
                  ariaLabel="Direction"
                  value={direction}
                  options={DIRECTION_OPTIONS}
                  disabled={busy}
                  required
                  onChange={(next) => {
                    const nextDir = next as "expense" | "income";
                    setDirection(nextDir);
                    syncAutoCategory(counterparty, description, nextDir);
                  }}
                />
              </div>

              <div className="glass-field">
                <label htmlFor={presetId}>Billing cadence</label>
                <GlassSelect
                  id={presetId}
                  name="cadence_preset"
                  ariaLabel="Billing cadence"
                  value={preset}
                  options={CADENCE_PRESET_OPTIONS}
                  disabled={busy}
                  required
                  onChange={handlePresetChange}
                />
              </div>

              {preset === "custom" && (
                <>
                  <label>
                    Every (interval)
                    <input
                      name="cadence_interval"
                      type="number"
                      min={1}
                      max={366}
                      inputMode="numeric"
                      value={cadenceInterval}
                      onChange={(event) => setCadenceInterval(event.target.value)}
                      required
                    />
                  </label>
                  <div className="glass-field">
                    <label htmlFor={unitId}>Unit</label>
                    <GlassSelect
                      id={unitId}
                      name="cadence_unit"
                      ariaLabel="Cadence unit"
                      value={cadenceUnit}
                      options={CADENCE_UNIT_OPTIONS}
                      disabled={busy}
                      required
                      onChange={(next) => setCadenceUnit(next as CadenceUnit)}
                    />
                  </div>
                </>
              )}

              {cadenceUnit === "year" && (
                <div className="glass-field">
                  <label htmlFor={billingMonthId}>Billing month</label>
                  <GlassSelect
                    id={billingMonthId}
                    name="billing_month"
                    ariaLabel="Billing month"
                    value={billingMonth}
                    options={BILLING_MONTH_OPTIONS}
                    disabled={busy}
                    onChange={setBillingMonth}
                  />
                </div>
              )}

              {(cadenceUnit === "month" || cadenceUnit === "year") && (
                <label className={cadenceUnit === "month" ? "full-field" : undefined}>
                  Billing day of month (1–31)
                  <input
                    name="billing_day"
                    type="number"
                    min={1}
                    max={31}
                    inputMode="numeric"
                    value={billingDay}
                    onChange={(event) => setBillingDay(event.target.value)}
                  />
                </label>
              )}

              {!isEdit ? (
                <div className="glass-field">
                  <label htmlFor={startDateId}>Start date</label>
                  <DatePicker
                    id={startDateId}
                    name="start_on"
                    ariaLabel="Start date"
                    value={startOn}
                    disabled={busy}
                    required
                    onChange={(next) => {
                      setStartOn(next);
                      if (/^\d{4}-\d{2}-\d{2}$/.test(next)) {
                        setBillingDay(String(Number(next.slice(8, 10))));
                        setBillingMonth(String(Number(next.slice(5, 7))));
                      }
                    }}
                  />
                </div>
              ) : (
                <div className="glass-field">
                  <label htmlFor={nextChargeId}>Next charge date</label>
                  <DatePicker
                    id={nextChargeId}
                    name="next_charge_on"
                    ariaLabel="Next charge date"
                    value={nextChargeOn}
                    disabled={busy}
                    required
                    onChange={setNextChargeOn}
                  />
                </div>
              )}

              <div className="glass-field">
                <label htmlFor={endDateId}>End date (optional)</label>
                <DatePicker
                  id={endDateId}
                  name="end_on"
                  ariaLabel="Optional end date"
                  value={endOn}
                  disabled={busy}
                  onChange={setEndOn}
                />
              </div>

              <div className="category-field-block full-field">
                <div className="field-label-row">
                  <label htmlFor={categoryInputId}>Category</label>
                </div>
                <CategoryPicker
                  id={categoryInputId}
                  name="category"
                  ariaLabel="Category"
                  value={category}
                  direction={direction}
                  taxonomy={taxonomy}
                  disabled={busy}
                  required
                  autoCategorized={Boolean(autoCategorized && category)}
                  onOpenSettings={onOpenSettings}
                  onChange={(next, meta) => {
                    setCategory(next);
                    if (next.trim() === "") {
                      setCategoryTouched(false);
                      setAutoCategorized(false);
                    } else if (meta?.userPicked !== false) {
                      setCategoryTouched(true);
                      setAutoCategorized(false);
                    }
                  }}
                />
              </div>

              <label className="full-field">
                Description
                <input
                  name="description"
                  placeholder="Optional plan tier or invoice note"
                  value={description}
                  onChange={(event) => {
                    const next = event.target.value;
                    setDescription(next);
                    syncAutoCategory(counterparty, next, direction);
                  }}
                  maxLength={400}
                />
              </label>

              <label className="full-field">
                Notes (optional)
                <input
                  name="notes"
                  placeholder="Account email, seat count, or cancellation policy"
                  value={notes}
                  onChange={(event) => setNotes(event.target.value)}
                  maxLength={500}
                />
              </label>

              <div className="full-field drawer-form-actions">
                <button className="btn btn-dark" type="submit" disabled={busy}>
                  {saving ? "Saving…" : isEdit ? "Save changes" : "Add subscription"}
                </button>
                <button className="btn btn-secondary" type="button" disabled={busy} onClick={onClose}>
                  Cancel
                </button>
              </div>
            </fieldset>
          </form>

          {isEdit && activeSub && (
            <div className="drawer-danger-zone">
              {!confirmingDelete ? (
                <button
                  type="button"
                  className="btn btn-danger-ghost"
                  disabled={busy}
                  onClick={() => setConfirmingDelete(true)}
                >
                  Delete subscription
                </button>
              ) : (
                <div className="drawer-delete-confirm" role="alert">
                  <p className="drawer-delete-copy">
                    Delete <strong>{activeSub.counterparty}</strong>? By default, historical ledger
                    entries remain intact.
                  </p>
                  <label className="sub-delete-check">
                    <input
                      type="checkbox"
                      checked={deleteEntries}
                      disabled={busy}
                      onChange={(e) => setDeleteEntries(e.target.checked)}
                    />
                    <span>Also delete billed ledger entries linked to this subscription</span>
                  </label>
                  <div className="drawer-delete-actions">
                    <button
                      type="button"
                      className="btn btn-danger"
                      disabled={busy}
                      onClick={() => void handleDelete()}
                    >
                      {deleting ? "Deleting…" : "Confirm delete"}
                    </button>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      disabled={busy}
                      onClick={() => setConfirmingDelete(false)}
                    >
                      Keep plan
                    </button>
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>,
    document.body,
  );
}

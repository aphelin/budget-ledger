"use client";

import { useCallback, useMemo, useState, type ReactNode } from "react";

import { getCategoryMeta } from "@/lib/categories";
import {
  apiPatch,
  entryBaseCents,
  errorMessage,
  exportEntriesCsv,
  money,
  todayIso,
  type LedgerEntry,
} from "@/lib/ledger";
import { useToast } from "../../toast";
import { PAGE_SIZE, isPaidInPeriod, matchesCategoryFilter } from "../helpers";
import type { EntryFilter, FilteredTxStats } from "../types";
import { createWorkspaceContext } from "./context";
import { useCopilot } from "./copilot";
import { useOverview } from "./overview";
import { usePanels } from "./panels";
import { useWorkspaceRoute } from "./route";
import { useWorkspaceSync } from "./sync";
import { useTaxonomy } from "./taxonomy";
import { useLatestCallback } from "./use-latest-callback";

export type EntriesState = {
  categoryFilter: string | null;
  setCategoryFilter: (next: string | null) => void;
  entryFilter: EntryFilter;
  setEntryFilter: (next: EntryFilter) => void;
  searchQuery: string;
  setSearchQuery: (next: string) => void;
  availableCategories: string[];
  filteredEntries: LedgerEntry[];
  visibleEntries: LedgerEntry[];
  setVisibleCount: (next: number | ((count: number) => number)) => void;
  filteredTxStats: FilteredTxStats;
  /** The five latest entries of the period, for the overview. */
  recentEntries: LedgerEntry[];
  markingPaidId: string | null;
  entryActionError: string;
  quickMarkPaid: (entry: LedgerEntry) => void;
  exportCsv: () => void;
};

const [EntriesContext, useEntries] = createWorkspaceContext<EntriesState>("Entries");
export { useEntries };

function entryDate(entry: LedgerEntry, endDate: string, month: string): string {
  return (isPaidInPeriod(entry, endDate, month) ? entry.paid_on : entry.issued_on) ?? "";
}

function txStats(entries: LedgerEntry[], endDate: string, month: string): FilteredTxStats {
  let inflowCents = 0;
  let outflowCents = 0;
  let openCents = 0;
  let inflowCount = 0;
  let outflowCount = 0;
  let openCount = 0;
  for (const entry of entries) {
    const cents = Math.max(0, entryBaseCents(entry));
    if (!isPaidInPeriod(entry, endDate, month)) {
      openCents += cents;
      openCount += 1;
    } else if (entry.direction === "income") {
      inflowCents += cents;
      inflowCount += 1;
    } else {
      outflowCents += cents;
      outflowCount += 1;
    }
  }
  const netCents = inflowCents - outflowCents;
  return {
    inflowCents,
    outflowCents,
    openCents,
    inflowCount,
    outflowCount,
    openCount,
    netCents,
    netSign: netCents > 0 ? "positive" : netCents < 0 ? "negative" : "zero",
    volumeCents: inflowCents + outflowCents + openCents,
  };
}

export function EntriesProvider({ children }: { children: ReactNode }) {
  const { toast } = useToast();
  const { refreshAll } = useWorkspaceSync();
  const { filters, replaceQuery } = useWorkspaceRoute();
  const { currentOverview, activeEndDate, activePeriodLabel, month, period, meta } = useOverview();
  const { taxonomy } = useTaxonomy();
  const { entrySort } = usePanels();
  const { markEntryPaid } = useCopilot();
  const { category: categoryFilter, entryFilter, searchQuery } = filters;

  const [markingPaidId, setMarkingPaidId] = useState<string | null>(null);
  const [entryActionError, setEntryActionError] = useState("");
  // A page count belongs to the list it was expanded on; another filter starts at one page.
  const pageKey = [
    JSON.stringify(period),
    entryFilter,
    categoryFilter,
    searchQuery,
    entrySort,
  ].join("\u0000");
  const [page, setPage] = useState({ key: "", count: PAGE_SIZE });
  const visibleCount = page.key === pageKey ? page.count : PAGE_SIZE;

  const availableCategories = useMemo(() => {
    const set = new Set<string>();
    for (const entry of currentOverview?.entries ?? []) {
      const category =
        entry.category?.trim() || (entry.direction === "income" ? "revenue" : "services");
      set.add(category.toLowerCase());
    }
    return Array.from(set).sort();
  }, [currentOverview]);

  const filteredEntries = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    const filtered = (currentOverview?.entries ?? []).filter((entry) => {
      const paid = isPaidInPeriod(entry, activeEndDate, month);
      if (entryFilter === "expense" && entry.direction !== "expense") return false;
      if (entryFilter === "income" && entry.direction !== "income") return false;
      if (entryFilter === "pending" && paid) return false;
      if (entryFilter === "recurring" && !entry.subscription_id && !entry.is_recurring) {
        return false;
      }
      if (categoryFilter && !matchesCategoryFilter(entry, categoryFilter, taxonomy)) return false;
      if (q) {
        const catMeta = getCategoryMeta(entry.category, entry.direction, taxonomy);
        const haystack = [
          entry.counterparty,
          entry.description,
          entry.category,
          catMeta.label,
          catMeta.mainLabel,
          entry.reference,
        ]
          .filter(Boolean)
          .join(" ")
          .toLowerCase();
        if (!haystack.includes(q)) return false;
      }
      return true;
    });

    const sorted = [...filtered];
    if (entrySort === "highest") {
      sorted.sort((a, b) => entryBaseCents(b) - entryBaseCents(a));
    } else if (entrySort === "counterparty") {
      sorted.sort((a, b) =>
        (a.counterparty ?? a.description ?? "").localeCompare(
          b.counterparty ?? b.description ?? "",
          undefined,
          { sensitivity: "base" },
        ),
      );
    } else {
      sorted.sort((a, b) =>
        entryDate(b, activeEndDate, month).localeCompare(entryDate(a, activeEndDate, month)),
      );
    }
    return sorted;
  }, [
    currentOverview,
    activeEndDate,
    month,
    entryFilter,
    categoryFilter,
    searchQuery,
    entrySort,
    taxonomy,
  ]);

  const visibleEntries = useMemo(
    () => filteredEntries.slice(0, visibleCount),
    [filteredEntries, visibleCount],
  );
  const filteredTxStats = useMemo(
    () => txStats(filteredEntries, activeEndDate, month),
    [filteredEntries, activeEndDate, month],
  );
  const recentEntries = useMemo(() => {
    const list = currentOverview?.entries ?? [];
    const byCategory = categoryFilter
      ? list.filter((entry) => matchesCategoryFilter(entry, categoryFilter, taxonomy))
      : list;
    return [...byCategory]
      .sort((a, b) =>
        entryDate(b, activeEndDate, month).localeCompare(entryDate(a, activeEndDate, month)),
      )
      .slice(0, 5);
  }, [currentOverview, activeEndDate, month, categoryFilter, taxonomy]);

  const setVisibleCount = useCallback(
    (next: number | ((count: number) => number)) =>
      setPage((prev) => {
        const count = prev.key === pageKey ? prev.count : PAGE_SIZE;
        return { key: pageKey, count: typeof next === "function" ? next(count) : next };
      }),
    [pageKey],
  );
  const setCategoryFilter = useCallback(
    (category: string | null) => replaceQuery({ category }),
    [replaceQuery],
  );
  const setEntryFilter = useCallback(
    (next: EntryFilter) => replaceQuery({ entryFilter: next }),
    [replaceQuery],
  );
  const setSearchQuery = useCallback(
    (next: string) => replaceQuery({ searchQuery: next }),
    [replaceQuery],
  );

  const quickMarkPaid = useLatestCallback(async (entry: LedgerEntry) => {
    if (markingPaidId) return;
    setEntryActionError("");
    setMarkingPaidId(entry.id);
    const currency = entry.currency ?? currentOverview?.currency ?? meta?.currency ?? "USD";
    try {
      const paidDate = todayIso();
      await apiPatch<LedgerEntry>("/entries/" + encodeURIComponent(entry.id), {
        direction: entry.direction,
        status: "paid",
        counterparty: entry.counterparty,
        reference: entry.reference,
        description: entry.description,
        category: entry.category,
        amount: entry.amount,
        currency,
        issued_on: entry.issued_on,
        paid_on: paidDate,
        evidence: entry.evidence,
      });
      refreshAll();
      markEntryPaid(entry.id, paidDate);
      toast({
        tone: "success",
        title: "Marked as paid",
        description: `${entry.counterparty || entry.description || "Entry"} · ${money(entry.amount, currency)}`,
      });
    } catch (error) {
      const errText = errorMessage(error);
      setEntryActionError(errText);
      toast({ tone: "warning", title: "Could not mark as paid", description: errText });
    } finally {
      setMarkingPaidId(null);
    }
  });

  const exportCsv = useLatestCallback(() => {
    const label = activePeriodLabel || "ledger";
    exportEntriesCsv(filteredEntries, label);
    toast({
      tone: "success",
      title: "CSV exported",
      description: `Downloaded ${filteredEntries.length} ${filteredEntries.length === 1 ? "entry" : "entries"} for ${label}.`,
    });
  });

  const value = useMemo<EntriesState>(
    () => ({
      categoryFilter,
      setCategoryFilter,
      entryFilter,
      setEntryFilter,
      searchQuery,
      setSearchQuery,
      availableCategories,
      filteredEntries,
      visibleEntries,
      setVisibleCount,
      filteredTxStats,
      recentEntries,
      markingPaidId,
      entryActionError,
      quickMarkPaid: (entry) => void quickMarkPaid(entry),
      exportCsv,
    }),
    [
      categoryFilter,
      setCategoryFilter,
      entryFilter,
      setEntryFilter,
      searchQuery,
      setSearchQuery,
      availableCategories,
      filteredEntries,
      visibleEntries,
      setVisibleCount,
      filteredTxStats,
      recentEntries,
      markingPaidId,
      entryActionError,
      quickMarkPaid,
      exportCsv,
    ],
  );
  return <EntriesContext value={value}>{children}</EntriesContext>;
}

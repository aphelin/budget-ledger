import { getCategoryMeta, inferClientCategory, type CategoryMainItem } from "@/lib/categories";
import { money, type Draft, type LedgerDocument } from "@/lib/ledger";
import type { ToastOptions } from "../toast";

export function inferredCategory(draft: Draft | null): string | null {
  return !draft?.category
    ? inferClientCategory(
        draft?.counterparty ?? "",
        draft?.description ?? "",
        draft?.direction ?? "",
      )
    : null;
}

export function confirmAllToast(
  saved: number,
  total: number,
  failed: number,
  skipped: number,
): ToastOptions {
  if (saved > 0 && failed === 0 && skipped === 0) {
    return {
      tone: "success",
      title: `Saved ${saved} ${saved === 1 ? "receipt" : "receipts"}`,
      description: "Updated your ledger totals and budgets.",
    };
  }
  if (saved > 0) {
    return {
      tone: "warning",
      title: `Saved ${saved} of ${total} receipts`,
      description:
        failed > 0 && skipped > 0
          ? `${failed} failed and ${skipped} need review.`
          : failed > 0
            ? `${failed} failed to save. Check the card errors.`
            : `${skipped} still ${skipped === 1 ? "needs" : "need"} review.`,
    };
  }
  if (failed > 0) {
    return {
      tone: "danger",
      title: `Could not save ${failed} ${failed === 1 ? "receipt" : "receipts"}`,
      description:
        skipped > 0
          ? `All save requests failed and ${skipped} need review.`
          : "Check the error on each card above and try again.",
    };
  }
  return {
    tone: "warning",
    title: "Drafts need review",
    description: `${skipped} ${skipped === 1 ? "draft needs" : "drafts need"} a valid amount or date first.`,
  };
}

export function confirmAllSummary(saved: number, failed: number, skipped: number): string {
  const issues: string[] = [];
  if (failed > 0) {
    issues.push(
      `${failed} ${failed === 1 ? "receipt" : "receipts"} failed to save (check the error on each card above)`,
    );
  }
  if (skipped > 0) {
    issues.push(`${skipped} still ${skipped === 1 ? "needs" : "need"} a valid amount or date before saving`);
  }
  if (saved > 0 && issues.length === 0) {
    return `Saved all ${saved} ${saved === 1 ? "receipt" : "receipts"} to your ledger and updated your totals.`;
  }
  return saved > 0
    ? `Saved ${saved} ${saved === 1 ? "receipt" : "receipts"} to your ledger. ${issues.join("; ")}.`
    : `No receipts were saved. ${issues.join("; ")}.`;
}

/** The chat's question after reading a receipt. */
export function receiptSummary(
  doc: LedgerDocument,
  taxonomy: readonly CategoryMainItem[],
  activeCurrency: string,
): string {
  const draft = doc.draft;
  const catMeta = getCategoryMeta(
    draft?.category ??
      inferredCategory(draft) ??
      (draft?.direction === "income" ? "revenue" : "services"),
    draft?.direction,
    taxonomy,
  );
  const cpLabel = draft?.counterparty?.trim() || draft?.description?.trim() || doc.filename;
  const amtLabel = draft?.amount
    ? money(draft.amount, draft.currency ?? activeCurrency)
    : "amount needs review";
  const statusDate =
    draft?.status === "paid"
      ? `Paid ${draft.paid_on ?? draft.issued_on ?? "date pending"}`
      : `Open · ${draft?.issued_on ?? "date pending"}`;
  return `Read **${doc.filename}**: **${cpLabel}** (${amtLabel}, ${catMeta.label}, ${statusDate}). Save this to your ledger?`;
}

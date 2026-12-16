import type { DocumentFileInfo, LedgerDocument } from "@/lib/ledger";
import type { InspectorOpenOptions, InspectorTarget } from "./types";

/**
 * What the inspector shows for a document. The listed document is used when there is one;
 * otherwise the original's own headers name it (subscription charge notes are not listed), and
 * the caller's label is the last resort.
 */
export function inspectorTarget(
  documentId: string,
  document: LedgerDocument | undefined,
  opts: InspectorOpenOptions = {},
  file: DocumentFileInfo | null = null,
): InspectorTarget {
  return {
    documentId,
    filename: document?.filename ?? file?.filename ?? opts.fallbackName ?? "Source document",
    entry: opts.entry ?? null,
    excerpt: opts.excerpt ?? document?.draft?.evidence ?? null,
    sourceText: document?.source?.text ?? null,
    subtitle: document?.source?.label ?? null,
    initialTab: opts.tab ?? "document",
  };
}

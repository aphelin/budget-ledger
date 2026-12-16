import { api, type LedgerDocument } from "@/lib/ledger";
import type { InspectorOpenOptions, InspectorTarget } from "./types";

/**
 * What the inspector shows for a document. The listed document is used when there is one;
 * otherwise the document's own record names it (subscription charge notes are not listed), and
 * the caller's label is the last resort.
 */
export function inspectorTarget(
  documentId: string,
  document: LedgerDocument | undefined,
  opts: InspectorOpenOptions = {},
  recordedFilename: string | null = null,
): InspectorTarget {
  return {
    documentId,
    filename: document?.filename ?? recordedFilename ?? opts.fallbackName ?? "Source document",
    entry: opts.entry ?? null,
    excerpt: opts.excerpt ?? document?.draft?.evidence ?? null,
    sourceText: document?.source?.text ?? null,
    subtitle: document?.source?.label ?? null,
    initialTab: opts.tab ?? "document",
  };
}

/**
 * The inspector target for a document the list leaves out, such as the note behind a billed
 * subscription charge. Its name gives its type, so the preview opens the note as text; the note
 * itself says which cycle it bills.
 */
export async function loadInspectorTarget(
  documentId: string,
  opts: InspectorOpenOptions = {},
): Promise<InspectorTarget> {
  const recorded = await api<LedgerDocument>("/documents/" + encodeURIComponent(documentId)).catch(
    () => null,
  );
  return inspectorTarget(documentId, undefined, opts, recorded?.filename ?? null);
}

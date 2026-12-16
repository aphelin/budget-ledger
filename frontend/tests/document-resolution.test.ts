import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { inspectorTarget, loadInspectorTarget } from "@/components/dashboard/inspector-target";
import {
  documentFileInfo,
  filenameFromDisposition,
  materializeDueSubscriptions,
} from "@/lib/api-client";
import { fileKindBadge } from "@/lib/formatters";
import type { LedgerDocument, LedgerEntry } from "@/lib/types";

const NOTE_ID = "0f8fad5b-d9cb-469f-a165-70867728950e";
let fetchMock: ReturnType<typeof vi.fn>;

beforeEach(() => {
  fetchMock = vi.fn();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("materializing due subscriptions", () => {
  it("posts once and reports nothing on success", async () => {
    fetchMock.mockResolvedValueOnce(Response.json({ materialized_count: 2 }));
    await expect(materializeDueSubscriptions()).resolves.toBeNull();
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("/api/subscriptions/materialize");
    expect(init.method).toBe("POST");
  });

  it("stays quiet when another request just ran it", async () => {
    fetchMock.mockResolvedValueOnce(
      Response.json({ detail: "Too many requests." }, { status: 429, headers: { "retry-after": "30" } }),
    );
    await expect(materializeDueSubscriptions()).resolves.toBeNull();
  });

  it("returns a message for the toast when it fails", async () => {
    fetchMock.mockResolvedValueOnce(Response.json({ detail: "Database is down." }, { status: 500 }));
    await expect(materializeDueSubscriptions()).resolves.toBe("Database is down.");
  });

  it("says nothing once the dashboard has closed", async () => {
    const controller = new AbortController();
    fetchMock.mockImplementationOnce(async () => {
      controller.abort();
      throw new DOMException("aborted", "AbortError");
    });
    await expect(materializeDueSubscriptions(controller.signal)).resolves.toBeNull();
  });
});

describe("resolving an entry's own document", () => {
  it("reads RFC 5987 and quoted filenames", () => {
    expect(filenameFromDisposition("inline; filename*=UTF-8''sub-netflix-2026-12-16-ab12cd.txt")).toBe(
      "sub-netflix-2026-12-16-ab12cd.txt",
    );
    expect(filenameFromDisposition("attachment; filename*=UTF-8''r%C3%A9sum%C3%A9.pdf")).toBe("résumé.pdf");
    expect(filenameFromDisposition('inline; filename="receipt.png"')).toBe("receipt.png");
    expect(filenameFromDisposition(null)).toBeNull();
  });

  it("reads the name and type from the original's headers by id", async () => {
    const cancel = vi.fn(async () => {});
    const response = new Response("Netflix charge note", {
      headers: {
        "content-type": "text/plain; charset=utf-8",
        "content-disposition": "inline; filename*=UTF-8''sub-netflix-2026-12-16-ab12cd.txt",
      },
    });
    vi.spyOn(response.body!, "cancel").mockImplementation(cancel);
    fetchMock.mockResolvedValueOnce(response);
    await expect(documentFileInfo(NOTE_ID)).resolves.toEqual({
      filename: "sub-netflix-2026-12-16-ab12cd.txt",
      mediaType: "text/plain; charset=utf-8",
    });
    expect(fetchMock.mock.calls[0][0]).toBe(`/api/documents/${NOTE_ID}/file`);
    expect(cancel).toHaveBeenCalled();
  });

  it("gives up on a missing original", async () => {
    fetchMock.mockResolvedValueOnce(Response.json({ detail: "Document not found." }, { status: 404 }));
    await expect(documentFileInfo(NOTE_ID)).resolves.toBeNull();
  });

  // A materialized subscription charge's note is left out of GET /api/documents, so the
  // inspector used to fall back to the counterparty and could not tell the file was text.
  it("names an unlisted subscription note from its own record", async () => {
    fetchMock.mockResolvedValueOnce(
      Response.json({
        id: NOTE_ID,
        filename: "sub-netflix-2026-12-16-ab12cd.txt",
        status: "approved",
        created_at: "2026-12-16T12:00:00Z",
        draft: null,
        source: { label: "Recurring subscription", text: "RECURRING SUBSCRIPTION CHARGE" },
      }),
    );
    const entry = { id: "e1", document_id: NOTE_ID, counterparty: "Netflix" } as LedgerEntry;
    const target = await loadInspectorTarget(NOTE_ID, { fallbackName: "Netflix", entry, tab: "document" });
    expect(target.filename).toBe("sub-netflix-2026-12-16-ab12cd.txt");
    expect(fileKindBadge(target.filename)).toBe("TXT");
    expect(target.entry).toBe(entry);
  });

  // Reading the name must not start a download of the original.
  it("asks for the record, not the original file", async () => {
    fetchMock.mockResolvedValueOnce(Response.json({ detail: "Document not found." }, { status: 404 }));
    const target = await loadInspectorTarget(NOTE_ID, { fallbackName: "Netflix" });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock.mock.calls[0][0]).toBe(`/api/documents/${NOTE_ID}`);
    expect(target.filename).toBe("Netflix");
  });

  it("prefers the listed document and falls back to the caller's label", () => {
    const listed = {
      id: "d1",
      filename: "invoice.pdf",
      status: "approved",
      created_at: "",
      draft: null,
      source: { label: "Page 1", text: "Total 10.00" },
    } as LedgerDocument;
    expect(inspectorTarget("d1", listed, { fallbackName: "Vendor" })).toMatchObject({
      filename: "invoice.pdf",
      sourceText: "Total 10.00",
      subtitle: "Page 1",
      initialTab: "document",
    });
    expect(inspectorTarget("d2", undefined, { fallbackName: "Vendor" }, null).filename).toBe("Vendor");
  });
});

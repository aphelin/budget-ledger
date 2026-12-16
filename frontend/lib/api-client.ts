import { ISO_DATE_RE, MONTH_RE, localMonth, todayIso } from "./formatters";
import type { AuthStatus, PeriodSelection } from "./types";

export function overviewQuery(period: PeriodSelection): string {
  if (period.mode === "month") {
    const safeMonth = MONTH_RE.test(period.month) ? period.month : localMonth();
    return "/overview?month=" + encodeURIComponent(safeMonth);
  }

  if (period.mode === "months") {
    const rawStart = MONTH_RE.test(period.startMonth) ? period.startMonth : localMonth();
    const rawEnd = MONTH_RE.test(period.endMonth) ? period.endMonth : rawStart;
    const [startMonth, endMonth] = rawStart <= rawEnd ? [rawStart, rawEnd] : [rawEnd, rawStart];
    if (startMonth === endMonth) {
      return "/overview?month=" + encodeURIComponent(startMonth);
    }
    return (
      "/overview?start_month=" +
      encodeURIComponent(startMonth) +
      "&end_month=" +
      encodeURIComponent(endMonth)
    );
  }

  const rawStart = ISO_DATE_RE.test(period.startDate) ? period.startDate : todayIso();
  const rawEnd = ISO_DATE_RE.test(period.endDate) ? period.endDate : rawStart;
  const [startDate, endDate] = rawStart <= rawEnd ? [rawStart, rawEnd] : [rawEnd, rawStart];
  return (
    "/overview?start_date=" +
    encodeURIComponent(startDate) +
    "&end_date=" +
    encodeURIComponent(endDate)
  );
}

export function originalUrl(documentId: string, download = false): string {
  const base = "/api/documents/" + encodeURIComponent(documentId) + "/file";
  return download ? base + "?download=true" : base;
}

export class ApiError extends Error {
  readonly status: number;
  readonly retryAfterSeconds: number | null;

  constructor(message: string, status: number, retryAfterSeconds: number | null = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.retryAfterSeconds = retryAfterSeconds;
  }
}

export function isApiError(error: unknown): error is ApiError {
  return error instanceof ApiError;
}

export function getErrorStatus(error: unknown): number | null {
  return error instanceof ApiError ? error.status : null;
}

export const UNAUTHORIZED_EVENT = "budget-ledger:unauthorized";

export function subscribeUnauthorized(
  listener: (detail: { message: string }) => void,
): () => void {
  if (typeof window === "undefined") return () => {};
  const handler = (event: Event) => {
    const custom = event as CustomEvent<{ message?: string }>;
    listener({
      message:
        typeof custom.detail?.message === "string" && custom.detail.message.trim()
          ? custom.detail.message.trim()
          : "Your session expired — please sign in again.",
    });
  };
  window.addEventListener(UNAUTHORIZED_EVENT, handler);
  return () => window.removeEventListener(UNAUTHORIZED_EVENT, handler);
}

export function parseRetryAfterSeconds(headerValue: string | null): number | null {
  if (!headerValue) return null;
  const trimmed = headerValue.trim();
  if (!trimmed) return null;
  if (/^\d+$/.test(trimmed)) {
    const secs = Number(trimmed);
    return Number.isFinite(secs) && secs > 0 ? secs : null;
  }
  const parsedMs = Date.parse(trimmed);
  if (Number.isFinite(parsedMs)) {
    const diffSecs = Math.ceil((parsedMs - Date.now()) / 1000);
    return diffSecs > 0 ? diffSecs : null;
  }
  return null;
}

function friendlyHttpMessage(
  status: number,
  serverMessage: string | null,
  retryAfterSeconds: number | null,
): string {
  if (status === 401) {
    return serverMessage || "Your session expired — please sign in again.";
  }
  if (status === 413) {
    return serverMessage || "File is too large. Maximum upload size is 8 MB.";
  }
  if (status === 429) {
    if (serverMessage) {
      if (retryAfterSeconds && !/\b\d+\s*(?:s|sec|second)/i.test(serverMessage)) {
        return `${serverMessage} Try again in ${retryAfterSeconds}s.`;
      }
      return serverMessage;
    }
    if (retryAfterSeconds) {
      return `Too many requests. Wait ${retryAfterSeconds} seconds and try again.`;
    }
    return "Too many requests. Please wait a moment and try again.";
  }
  if (status >= 500) {
    return serverMessage || "Budget Ledger hit a temporary server error. Try again in a moment.";
  }
  return serverMessage ?? "Request failed (" + status + ").";
}

export function errorMessage(error: unknown): string {
  if (error instanceof TypeError) return "Could not connect to Budget Ledger. Try again.";
  return error instanceof Error ? error.message : "Something went wrong. Try again.";
}

function detailMessage(detail: unknown): string | null {
  if (typeof detail === "string") return detail;
  if (!Array.isArray(detail)) return null;

  const messages = detail.flatMap((item) => {
    if (!item || typeof item.msg !== "string") return [];
    const field = Array.isArray(item.loc) ? item.loc.at(-1) : null;
    if (!field || field === "body" || field === "draft") return [item.msg];
    return [String(field).replaceAll("_", " ") + ": " + item.msg];
  });
  return messages.length ? messages.join(" ") : null;
}

export async function api<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch("/api" + path, options);
  if (!response.ok) {
    let message: string | null = null;
    const retryAfterSeconds = parseRetryAfterSeconds(response.headers.get("retry-after"));
    const rawText = await response.text().catch(() => "");
    if (rawText) {
      try {
        const data = JSON.parse(rawText) as { detail?: unknown; message?: unknown };
        message =
          detailMessage(data?.detail) ??
          (typeof data?.message === "string" ? data.message : null);
      } catch {
        const trimmed = rawText.trim();
        if (trimmed && !trimmed.startsWith("<")) {
          message = trimmed.slice(0, 240);
        }
      }
    }
    const friendly = friendlyHttpMessage(response.status, message, retryAfterSeconds);
    if (
      response.status === 401 &&
      !path.startsWith("/auth/") &&
      typeof window !== "undefined"
    ) {
      window.dispatchEvent(
        new CustomEvent(UNAUTHORIZED_EVENT, { detail: { message: friendly } }),
      );
    }
    throw new ApiError(friendly, response.status, retryAfterSeconds);
  }
  const text = await response.text();
  if (!text.trim()) return undefined as T;
  try {
    return JSON.parse(text) as T;
  } catch {
    throw new Error("Received an invalid response from Budget Ledger.");
  }
}

export const fetchJson = api;

export function json(body: unknown): RequestInit {
  return {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
}

export async function apiPut<T>(path: string, body: unknown): Promise<T> {
  return api<T>(path, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export async function apiPatch<T>(path: string, body: unknown): Promise<T> {
  return api<T>(path, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export async function apiDelete<T>(path: string): Promise<T> {
  return api<T>(path, { method: "DELETE" });
}

/**
 * Bills subscription cycles that have come due, so the first overview already shows them.
 * Resolves with a message only when the user should hear about a failure: a 429 means another
 * request ran it moments ago, and an abort means the workspace closed.
 */
export async function materializeDueSubscriptions(signal?: AbortSignal): Promise<string | null> {
  try {
    await api<{ materialized_count: number }>("/subscriptions/materialize", {
      method: "POST",
      signal,
    });
    return null;
  } catch (error) {
    if (signal?.aborted || getErrorStatus(error) === 429) return null;
    return errorMessage(error);
  }
}

export type DocumentFileInfo = { filename: string | null; mediaType: string | null };

export function filenameFromDisposition(header: string | null): string | null {
  if (!header) return null;
  const encoded = /filename\*\s*=\s*UTF-8''([^;]+)/i.exec(header)?.[1];
  if (encoded) {
    try {
      return decodeURIComponent(encoded.trim());
    } catch {
      return null;
    }
  }
  return /filename\s*=\s*"([^"]*)"/i.exec(header)?.[1] ?? null;
}

/**
 * Reads a document's name and type from its original's headers. Subscription charge notes are
 * left out of GET /api/documents, so this is how the inspector learns what such a file is.
 */
export async function documentFileInfo(
  documentId: string,
  signal?: AbortSignal,
): Promise<DocumentFileInfo | null> {
  const response = await fetch(originalUrl(documentId), { signal });
  // Only the headers are needed; the body can be large.
  void response.body?.cancel().catch(() => {});
  if (!response.ok) return null;
  return {
    filename: filenameFromDisposition(response.headers.get("content-disposition")),
    mediaType: response.headers.get("content-type"),
  };
}

export const LOGGED_OUT: AuthStatus = {
  authenticated: false,
  auto_demo: false,
  user: null,
};

export const authApi = {
  // Only a 401 means "signed out"; any other failure means the API could not answer.
  async me(signal?: AbortSignal): Promise<AuthStatus> {
    try {
      return await api<AuthStatus>("/auth/me", { signal });
    } catch (error) {
      if (getErrorStatus(error) === 401) return LOGGED_OUT;
      throw error;
    }
  },
  guest(): Promise<AuthStatus> {
    return api<AuthStatus>("/auth/guest", { method: "POST" });
  },
  logout(): Promise<{ ok: boolean }> {
    return api<{ ok: boolean }>("/auth/logout", { method: "POST" });
  },
};

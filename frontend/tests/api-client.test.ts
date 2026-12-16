import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { guestDemoFailureToast } from "@/components/use-guest-demo";
import {
  ApiError,
  LOGGED_OUT,
  api,
  apiPut,
  authApi,
  errorMessage,
  getErrorStatus,
  overviewQuery,
  parseRetryAfterSeconds,
  subscribeUnauthorized,
} from "@/lib/api-client";

let fetchMock: ReturnType<typeof vi.fn>;

function respond(status: number, body: unknown, headers: Record<string, string> = {}) {
  const text = typeof body === "string" ? body : JSON.stringify(body);
  fetchMock.mockResolvedValueOnce(new Response(status === 204 ? null : text, { status, headers }));
}

beforeEach(() => {
  fetchMock = vi.fn();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("api", () => {
  it("prefixes /api and parses JSON", async () => {
    respond(200, { ok: true });
    await expect(api("/budgets")).resolves.toEqual({ ok: true });
    expect(fetchMock).toHaveBeenCalledWith("/api/budgets", undefined);
  });

  it("returns undefined for an empty body", async () => {
    respond(204, "");
    await expect(api("/auth/logout", { method: "POST" })).resolves.toBeUndefined();
  });

  it("rejects a malformed success body", async () => {
    respond(200, "<html>");
    await expect(api("/meta")).rejects.toThrow("Received an invalid response from Budget Ledger.");
  });

  it("sends JSON bodies for PUT", async () => {
    respond(200, { budgets: [] });
    await apiPut("/budgets", { budgets: [] });
    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(init.method).toBe("PUT");
    expect(new Headers(init.headers).get("content-type")).toBe("application/json");
    expect(init.body).toBe('{"budgets":[]}');
  });

  it("uses the server detail and status for errors", async () => {
    respond(409, { detail: "Duplicate document." });
    const error = await api("/documents").catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(getErrorStatus(error)).toBe(409);
    expect(errorMessage(error)).toBe("Duplicate document.");
  });

  it("joins FastAPI validation errors with their field names", async () => {
    respond(422, { detail: [{ loc: ["body", "monthly_limit"], msg: "must be positive" }] });
    await expect(api("/budgets")).rejects.toThrow("monthly limit: must be positive");
  });

  it("adds the Retry-After wait to rate-limit errors", async () => {
    respond(429, { detail: "Too many requests." }, { "retry-after": "60" });
    const error = (await api("/ask").catch((e: unknown) => e)) as ApiError;
    expect(error.retryAfterSeconds).toBe(60);
    expect(error.message).toBe("Too many requests. Try again in 60s.");
  });

  it("falls back to a friendly message for HTML error pages", async () => {
    respond(502, "<html>Bad gateway</html>");
    await expect(api("/overview")).rejects.toThrow(
      "Budget Ledger hit a temporary server error. Try again in a moment.",
    );
  });

  it("announces an expired session outside the auth routes", async () => {
    const target = new EventTarget();
    vi.stubGlobal("window", target);
    const listener = vi.fn();
    const unsubscribe = subscribeUnauthorized(listener);

    respond(401, { detail: "Session expired." });
    await api("/budgets").catch(() => undefined);
    respond(401, { detail: "Session expired." });
    await api("/auth/me").catch(() => undefined);

    unsubscribe();
    expect(listener).toHaveBeenCalledTimes(1);
    expect(listener).toHaveBeenCalledWith({ message: "Session expired." });
  });

  it("reports a network failure as a connection problem", () => {
    expect(errorMessage(new TypeError("fetch failed"))).toBe(
      "Could not connect to Budget Ledger. Try again.",
    );
  });
});

describe("authApi.me", () => {
  it("returns the session when the API answers", async () => {
    const status = { authenticated: true, user: { id: "u1", email: "a@b.c", name: "A", is_guest: false } };
    respond(200, status);
    await expect(authApi.me()).resolves.toEqual(status);
  });

  it("treats 401 as signed out", async () => {
    respond(401, { detail: "Not signed in." });
    await expect(authApi.me()).resolves.toEqual(LOGGED_OUT);
  });

  it("does not mistake an unreachable backend for a signed-out user", async () => {
    respond(503, { detail: "Budget Ledger could not reach its backend." });
    await expect(authApi.me()).rejects.toMatchObject({ status: 503 });

    fetchMock.mockRejectedValueOnce(new TypeError("fetch failed"));
    await expect(authApi.me()).rejects.toBeInstanceOf(TypeError);
  });
});

describe("guest demo", () => {
  it("posts to the guest endpoint through the shared client", async () => {
    respond(200, { authenticated: true, user: null });
    await authApi.guest();
    expect(fetchMock).toHaveBeenCalledWith("/api/auth/guest", { method: "POST" });
  });

  it("explains a rate limit with the wait time on every entry page", async () => {
    respond(429, { detail: "Too many requests. Please try again later." }, { "retry-after": "30" });
    const error = await authApi.guest().catch((e: unknown) => e);
    expect(guestDemoFailureToast(error, "Guest Demo unavailable")).toEqual({
      tone: "warning",
      title: "Rate limit reached",
      description: "Too many requests. Please try again later. Try again in 30s.",
    });
  });

  it("keeps the caller's title for other failures", async () => {
    respond(403, { detail: "Guest demo access is disabled on this workspace." });
    const error = await authApi.guest().catch((e: unknown) => e);
    expect(guestDemoFailureToast(error, "Could not switch workspace")).toMatchObject({
      title: "Could not switch workspace",
      description: "Guest demo access is disabled on this workspace.",
    });
  });
});

describe("parseRetryAfterSeconds", () => {
  it("accepts delta seconds and HTTP dates", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-12-16T12:00:00Z"));
    expect(parseRetryAfterSeconds("45")).toBe(45);
    expect(parseRetryAfterSeconds("Wed, 16 Dec 2026 12:01:30 GMT")).toBe(90);
    expect(parseRetryAfterSeconds("0")).toBeNull();
    expect(parseRetryAfterSeconds("soon")).toBeNull();
    expect(parseRetryAfterSeconds(null)).toBeNull();
  });
});

describe("overviewQuery", () => {
  it("builds month, month-range and day-range queries", () => {
    expect(overviewQuery({ mode: "month", month: "2026-05" })).toBe("/overview?month=2026-05");
    expect(overviewQuery({ mode: "months", startMonth: "2026-09", endMonth: "2026-07" })).toBe(
      "/overview?start_month=2026-07&end_month=2026-09",
    );
    expect(overviewQuery({ mode: "months", startMonth: "2026-07", endMonth: "2026-07" })).toBe(
      "/overview?month=2026-07",
    );
    expect(overviewQuery({ mode: "days", startDate: "2026-05-09", endDate: "2026-05-01" })).toBe(
      "/overview?start_date=2026-05-01&end_date=2026-05-09",
    );
  });
});

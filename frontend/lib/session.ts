import type { Metadata } from "next";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { cache } from "react";

import type { AuthStatus } from "./types";

export type SessionLookup = { status: AuthStatus; error: null } | { status: null; error: string };

const SESSION_TIMEOUT_MS = 10_000;
const LOGGED_OUT: AuthStatus = { authenticated: false, auto_demo: false, user: null };
const UNREACHABLE =
  "Budget Ledger could not reach its backend. Check the local services and try again.";

/**
 * Asks the API who the request's cookie belongs to. Cached per request, so the layout, the page
 * and its metadata share one call.
 */
export const getSession = cache(async (): Promise<SessionLookup> => {
  const cookieHeader = (await cookies()).toString();
  try {
    const response = await fetch(
      new URL("/api/auth/me", process.env.BACKEND_URL ?? "http://127.0.0.1:8765"),
      {
        headers: cookieHeader ? { cookie: cookieHeader } : {},
        cache: "no-store",
        redirect: "error",
        signal: AbortSignal.timeout(SESSION_TIMEOUT_MS),
      },
    );
    if (response.status === 401) return { status: LOGGED_OUT, error: null };
    if (!response.ok) {
      return {
        status: null,
        error:
          response.status >= 500
            ? "Budget Ledger hit a temporary server error. Try again in a moment."
            : `Budget Ledger could not check your session (${response.status}).`,
      };
    }
    return { status: (await response.json()) as AuthStatus, error: null };
  } catch {
    return { status: null, error: UNREACHABLE };
  }
});

/** Signed in, or a demo workspace the API opens for everyone (REQUIRE_AUTH=false). */
export function workspaceOpen(status: AuthStatus | null): boolean {
  return Boolean(status && (status.authenticated || status.auto_demo));
}

/** The month the server renders with until the browser learns the ledger's own date. */
export function serverMonth(): string {
  return new Date().toISOString().slice(0, 7);
}

/** App views hold private data, so search engines index only the landing page. */
export function viewMetadata(title: string): Metadata {
  return { title, robots: { index: false, follow: false } };
}

/** Sends a visitor without a session from a view URL to the landing page. */
export async function requireWorkspace(): Promise<void> {
  const { status } = await getSession();
  // Without an answer from the API the layout shows its own error instead.
  if (status !== null && !workspaceOpen(status)) redirect("/");
}

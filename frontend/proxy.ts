import { NextResponse, type NextRequest } from "next/server";

import { createNonce, pageContentSecurityPolicy } from "@/lib/csp";

const SESSION_COOKIE = "bl_session";
const SESSION_CHECK_TIMEOUT_MS = 3_000;

/**
 * The Set-Cookie headers with which the API deletes a session cookie it no longer knows. It
 * sends them only on its own responses, and pages read the session on the server, so without
 * this a stale cookie stays and fails every later API request. Client-side navigations reuse
 * the check their document load made.
 */
async function staleSessionDeletion(request: NextRequest): Promise<string[]> {
  if (!request.cookies.has(SESSION_COOKIE) || request.headers.has("rsc")) return [];
  try {
    const response = await fetch(
      new URL("/api/auth/me", process.env.BACKEND_URL ?? "http://127.0.0.1:8765"),
      {
        headers: { cookie: request.headers.get("cookie") ?? "" },
        cache: "no-store",
        redirect: "error",
        signal: AbortSignal.timeout(SESSION_CHECK_TIMEOUT_MS),
      },
    );
    if (!response.ok) return [];
    return response.headers
      .getSetCookie()
      .filter((cookie) => cookie.startsWith(`${SESSION_COOKIE}=`));
  } catch {
    // The page's own session check reports an API that is down or slow.
    return [];
  }
}

export async function proxy(request: NextRequest) {
  const deletion = await staleSessionDeletion(request);
  // The page then renders as the API will see the browser: without the cookie.
  if (deletion.length > 0) request.cookies.delete(SESSION_COOKIE);

  // A fresh nonce per page request. Next.js finds it in the request's CSP header and puts it on
  // the scripts it renders; the layout passes it to the inline theme script.
  const nonce = createNonce();
  const policy = pageContentSecurityPolicy(nonce, process.env.NODE_ENV === "development");
  const requestHeaders = new Headers(request.headers);
  requestHeaders.set("x-nonce", nonce);
  requestHeaders.set("Content-Security-Policy", policy);
  const response = NextResponse.next({ request: { headers: requestHeaders } });
  response.headers.set("Content-Security-Policy", policy);
  for (const cookie of deletion) response.headers.append("set-cookie", cookie);
  return response;
}

export const config = {
  matcher: [
    {
      // Pages only: the API proxy, build assets and public files carry no scripts to allow.
      source: "/((?!api/|_next/static|_next/image|.*\\.(?:png|webp|svg|ico|txt|webmanifest)$).*)",
      missing: [
        { type: "header", key: "next-router-prefetch" },
        { type: "header", key: "purpose", value: "prefetch" },
      ],
    },
  ],
};

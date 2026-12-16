import { NextResponse, type NextRequest } from "next/server";

import { createNonce, pageContentSecurityPolicy } from "@/lib/csp";

// A fresh nonce per page request. Next.js finds it in the request's CSP header and puts it on
// the scripts it renders; the layout passes it to the inline theme script.
export function proxy(request: NextRequest) {
  const nonce = createNonce();
  const policy = pageContentSecurityPolicy(nonce, process.env.NODE_ENV === "development");
  const requestHeaders = new Headers(request.headers);
  requestHeaders.set("x-nonce", nonce);
  requestHeaders.set("Content-Security-Policy", policy);
  const response = NextResponse.next({ request: { headers: requestHeaders } });
  response.headers.set("Content-Security-Policy", policy);
  return response;
}

export const config = {
  matcher: [
    {
      // Pages only: the API proxy, build assets and public files carry no scripts to allow.
      source: "/((?!api/|_next/static|_next/image|.*\\.(?:png|svg|ico|txt|webmanifest)$).*)",
      missing: [
        { type: "header", key: "next-router-prefetch" },
        { type: "header", key: "purpose", value: "prefetch" },
      ],
    },
  ],
};

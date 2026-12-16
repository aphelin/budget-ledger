import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { config, proxy } from "@/proxy";

const DELETION = 'bl_session=""; HttpOnly; Max-Age=0; Path=/; SameSite=lax';
let backend: ReturnType<typeof vi.fn>;

function page(headers: Record<string, string> = {}) {
  return new NextRequest("http://127.0.0.1:3030/transactions?month=2026-12", { headers });
}

/** The cookie header the page itself is rendered with. */
function forwardedCookie(response: Response): string | null {
  return response.headers.get("x-middleware-request-cookie");
}

beforeEach(() => {
  backend = vi.fn(async () => Response.json({ authenticated: true }));
  vi.stubGlobal("fetch", backend);
  vi.stubEnv("BACKEND_URL", "http://api:8000");
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

describe("page proxy session cookie", () => {
  it("does not call the API for a visitor without a session cookie", async () => {
    const response = await proxy(page({ cookie: "other=1" }));
    expect(backend).not.toHaveBeenCalled();
    expect(response.headers.get("set-cookie")).toBeNull();
    expect(response.headers.get("content-security-policy")).toContain("'nonce-");
  });

  it("leaves a valid session alone", async () => {
    const response = await proxy(page({ cookie: "bl_session=good; other=1" }));
    const [url, init] = backend.mock.calls[0] as [URL, RequestInit];
    expect(String(url)).toBe("http://api:8000/api/auth/me");
    expect(new Headers(init.headers).get("cookie")).toBe("bl_session=good; other=1");
    expect(response.headers.get("set-cookie")).toBeNull();
    expect(forwardedCookie(response)).toContain("bl_session=good");
  });

  // REQUIRE_AUTH=false opens the demo workspace with a stale cookie, and every data request
  // then answered 401, so every load ended on "Session expired".
  it("deletes a stale session cookie and renders the page without it", async () => {
    backend.mockResolvedValueOnce(
      Response.json(
        { authenticated: false, auto_demo: true },
        { headers: { "set-cookie": DELETION } },
      ),
    );
    const response = await proxy(page({ cookie: "bl_session=stale; other=1" }));
    expect(response.headers.getSetCookie()).toEqual([DELETION]);
    expect(forwardedCookie(response)).toBe("other=1");
  });

  it("carries on when the API cannot answer", async () => {
    backend.mockRejectedValueOnce(new TypeError("fetch failed"));
    const response = await proxy(page({ cookie: "bl_session=maybe" }));
    expect(response.headers.get("set-cookie")).toBeNull();
    expect(response.headers.get("content-security-policy")).toContain("'nonce-");
  });

  it("does not ask again on client-side navigations", async () => {
    await proxy(page({ cookie: "bl_session=good", rsc: "1" }));
    expect(backend).not.toHaveBeenCalled();
  });

  it("skips public images, the WebP artwork included", () => {
    const pattern = new RegExp(`^${config.matcher[0].source}$`);
    expect(pattern.test("/transactions")).toBe(true);
    expect(pattern.test("/landing-moss-hero.webp")).toBe(false);
    expect(pattern.test("/brand-logo.png")).toBe(false);
  });
});

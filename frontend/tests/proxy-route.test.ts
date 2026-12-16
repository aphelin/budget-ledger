import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { DELETE, GET, PATCH, POST, PUT } from "@/app/api/[...path]/route";

const ORIGIN = "http://127.0.0.1:3030";
const DOC_ID = "0f8fad5b-d9cb-469f-a165-70867728950e";

type Handler = typeof GET;

function call(
  handler: Handler,
  path: string[],
  init: { method?: string; headers?: Record<string, string>; body?: string; query?: string } = {},
) {
  const url = `${ORIGIN}/api/${path.join("/")}${init.query ?? ""}`;
  const request = new NextRequest(url, {
    method: init.method ?? "GET",
    headers: { host: "127.0.0.1:3030", ...init.headers },
    body: init.body,
  });
  return handler(request, { params: Promise.resolve({ path }) });
}

let upstream: ReturnType<typeof vi.fn>;

function lastUpstreamRequest(): { url: string; headers: Headers; method: string } {
  const [target, options] = upstream.mock.calls.at(-1) as [URL, RequestInit];
  return {
    url: String(target),
    headers: new Headers(options.headers),
    method: String(options.method),
  };
}

beforeEach(() => {
  upstream = vi.fn(async () => Response.json({ ok: true }));
  vi.stubGlobal("fetch", upstream);
  vi.stubEnv("BACKEND_URL", "http://api:8000");
  vi.stubEnv("PUBLIC_ORIGIN", "");
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

describe("route allowlist", () => {
  it.each([
    ["GET", ["budgets"]],
    ["PUT", ["categories"]],
    ["GET", ["auth", "me"]],
    ["POST", ["auth", "guest"]],
    ["PATCH", ["entries", DOC_ID]],
    ["GET", ["documents", DOC_ID]],
    ["GET", ["documents", DOC_ID, "file"]],
    ["POST", ["documents", DOC_ID, "review"]],
    ["POST", ["subscriptions", "materialize"]],
  ])("forwards %s /api/%s", async (method, path) => {
    const handler = { GET, POST, PUT, PATCH, DELETE }[method as "GET"];
    const response = await call(handler, path, { method });
    expect(response.status).toBe(200);
    expect(lastUpstreamRequest().url).toBe(`http://api:8000/api/${path.join("/")}`);
  });

  it.each([
    ["DELETE", ["budgets"]],
    ["GET", ["auth", "users"]],
    ["PATCH", ["entries", "not-a-uuid"]],
    ["GET", ["documents", DOC_ID, "review"]],
    ["GET", ["documents", "not-a-uuid"]],
    ["DELETE", ["documents", DOC_ID]],
    ["GET", ["documents", "..", "file"]],
    ["GET", ["documents", "..%2F..%2Fadmin", "file"]],
    ["GET", ["budgets", "extra"]],
    ["GET", ["openapi.json"]],
  ])("rejects %s /api/%s without calling the backend", async (method, path) => {
    const handler = { GET, POST, PUT, PATCH, DELETE }[method as "GET"];
    const response = await call(handler, path, { method });
    expect(response.status).toBe(404);
    expect(upstream).not.toHaveBeenCalled();
  });
});

describe("cross-origin write protection", () => {
  it.each([
    ["Sec-Fetch-Site cross-site", { "sec-fetch-site": "cross-site", origin: ORIGIN }],
    ["Sec-Fetch-Site same-site", { "sec-fetch-site": "same-site" }],
    ["foreign Origin", { origin: "https://evil.example" }],
    ["foreign Referer without Origin", { referer: "https://evil.example/form" }],
    ["unparseable Origin", { origin: "not a url" }],
  ])("blocks a write with %s", async (_label, headers) => {
    const response = await call(PUT, ["budgets"], { method: "PUT", headers, body: "{}" });
    expect(response.status).toBe(403);
    expect(upstream).not.toHaveBeenCalled();
  });

  it("allows a same-origin write", async () => {
    const response = await call(PUT, ["budgets"], {
      method: "PUT",
      headers: { origin: ORIGIN, "sec-fetch-site": "same-origin" },
      body: "{}",
    });
    expect(response.status).toBe(200);
  });

  it("allows a write without Origin or Referer", async () => {
    const response = await call(POST, ["auth", "logout"], { method: "POST" });
    expect(response.status).toBe(200);
  });

  it("does not apply the write check to reads", async () => {
    const response = await call(GET, ["budgets"], { headers: { origin: "https://evil.example" } });
    expect(response.status).toBe(200);
  });

  it("locks writes to PUBLIC_ORIGIN when it is set", async () => {
    vi.stubEnv("PUBLIC_ORIGIN", "https://ledger.example");
    const blocked = await call(PUT, ["budgets"], { method: "PUT", headers: { origin: ORIGIN } });
    expect(blocked.status).toBe(403);
    const allowed = await call(PUT, ["budgets"], {
      method: "PUT",
      headers: { origin: "https://ledger.example" },
    });
    expect(allowed.status).toBe(200);
  });

  it("derives the expected origin from X-Forwarded-Proto behind TLS", async () => {
    const response = await call(PUT, ["budgets"], {
      method: "PUT",
      headers: { origin: "https://127.0.0.1:3030", "x-forwarded-proto": "https" },
    });
    expect(response.status).toBe(200);
  });
});

describe("forwarded request headers", () => {
  it("forwards only the allowlisted headers", async () => {
    await call(POST, ["entries"], {
      method: "POST",
      headers: {
        "content-type": "application/json",
        cookie: "bl_session=abc",
        authorization: "Bearer leak",
        origin: ORIGIN,
      },
      body: "{}",
    });
    const { headers } = lastUpstreamRequest();
    expect(headers.get("content-type")).toBe("application/json");
    expect(headers.get("cookie")).toBe("bl_session=abc");
    expect(headers.get("authorization")).toBeNull();
    expect(headers.get("origin")).toBeNull();
    expect(headers.get("x-forwarded-proto")).toBe("http");
  });

  it("forwards the address seen by the nearest hop as X-Forwarded-For", async () => {
    await call(GET, ["budgets"], {
      headers: { "x-forwarded-for": "10.9.9.9, 203.0.113.7" },
    });
    expect(lastUpstreamRequest().headers.get("x-forwarded-for")).toBe("203.0.113.7");
  });

  it("gives two clients two different forwarded addresses", async () => {
    await call(POST, ["auth", "login"], {
      method: "POST",
      headers: { "x-forwarded-for": "198.51.100.1" },
    });
    const first = lastUpstreamRequest().headers.get("x-forwarded-for");
    await call(POST, ["auth", "login"], {
      method: "POST",
      headers: { "x-forwarded-for": "198.51.100.2" },
    });
    const second = lastUpstreamRequest().headers.get("x-forwarded-for");
    expect(first).toBe("198.51.100.1");
    expect(second).toBe("198.51.100.2");
  });

  it("unwraps IPv4-mapped IPv6 socket addresses", async () => {
    await call(GET, ["meta"], { headers: { "x-forwarded-for": "::ffff:172.18.0.1" } });
    expect(lastUpstreamRequest().headers.get("x-forwarded-for")).toBe("172.18.0.1");
  });

  it("keeps IPv6 addresses", async () => {
    await call(GET, ["meta"], { headers: { "x-forwarded-for": "2001:db8::1" } });
    expect(lastUpstreamRequest().headers.get("x-forwarded-for")).toBe("2001:db8::1");
  });

  it("drops a malformed nearest hop instead of forwarding it", async () => {
    await call(GET, ["meta"], { headers: { "x-forwarded-for": "198.51.100.1, unknown" } });
    expect(lastUpstreamRequest().headers.get("x-forwarded-for")).toBeNull();
  });
});

describe("responses", () => {
  it("passes Retry-After and Set-Cookie through", async () => {
    upstream.mockResolvedValueOnce(
      new Response(JSON.stringify({ detail: "Too many requests." }), {
        status: 429,
        headers: [
          ["content-type", "application/json"],
          ["retry-after", "60"],
          ["set-cookie", "bl_session=new; HttpOnly"],
        ],
      }),
    );
    const response = await call(POST, ["auth", "guest"], { method: "POST" });
    expect(response.status).toBe(429);
    expect(response.headers.get("retry-after")).toBe("60");
    expect(response.headers.get("set-cookie")).toContain("bl_session=new");
    expect(response.headers.get("cache-control")).toBe("no-store");
  });

  it("sandboxes document files", async () => {
    upstream.mockResolvedValueOnce(
      new Response("<svg/>", { headers: { "content-type": "image/svg+xml" } }),
    );
    const response = await call(GET, ["documents", DOC_ID, "file"]);
    expect(response.headers.get("content-security-policy")).toContain("sandbox");
    expect(response.headers.get("x-frame-options")).toBe("SAMEORIGIN");
  });

  it("keeps the sandbox on inline PDF previews", async () => {
    upstream.mockResolvedValueOnce(
      new Response("%PDF-1.4", {
        headers: {
          "content-type": "application/pdf",
          "content-security-policy": "default-src 'none'",
        },
      }),
    );
    const response = await call(GET, ["documents", DOC_ID, "file"]);
    const policy = response.headers.get("content-security-policy") ?? "";
    expect(policy.split(";").map((part) => part.trim())).toContain("sandbox");
    expect(policy).not.toContain("allow-scripts");
  });

  it("passes overview query parameters through unchanged", async () => {
    await call(GET, ["overview"], { query: "?start_month=2026-01&end_month=2026-03" });
    expect(new URL(lastUpstreamRequest().url).search).toBe("?start_month=2026-01&end_month=2026-03");
  });

  it("reports an unreachable backend as 503", async () => {
    upstream.mockRejectedValueOnce(new TypeError("fetch failed"));
    const response = await call(GET, ["auth", "me"]);
    expect(response.status).toBe(503);
  });
});

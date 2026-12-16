import { isIP } from "node:net";
import type { NextRequest } from "next/server";

type RouteContext = { params: Promise<{ path: string[] }> };
type StreamInit = RequestInit & { duplex?: "half" };

const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const DOCUMENT_FILE_CSP =
  "default-src 'none'; img-src 'self' data:; style-src 'unsafe-inline'; frame-ancestors 'self'; sandbox";
const DOCUMENT_PDF_CSP =
  "default-src 'none'; frame-ancestors 'self'; object-src 'self'; style-src 'unsafe-inline'";

function isDocumentFileRequest(method: string, segments: string[]) {
  return (
    method === "GET" &&
    segments.length === 3 &&
    segments[0] === "documents" &&
    uuid.test(segments[1]) &&
    segments[2] === "file"
  );
}

function supported(method: string, segments: string[]) {
  const [resource, id, action] = segments;

  if (segments.length === 1) {
    if (method === "GET") {
      return [
        "health",
        "meta",
        "overview",
        "documents",
        "budgets",
        "categories",
        "fx",
        "subscriptions",
      ].includes(resource);
    }
    if (method === "POST") return ["ask", "documents", "entries", "subscriptions"].includes(resource);
    if (method === "PUT") return ["budgets", "categories"].includes(resource);
    if (method === "DELETE") return resource === "categories";
    return false;
  }
  if (segments.length === 2 && resource === "auth") {
    if (method === "GET") return id === "me";
    if (method === "POST") return ["signup", "login", "guest", "logout"].includes(id);
    return false;
  }
  if (segments.length === 2 && resource === "entries" && uuid.test(id)) {
    return method === "PATCH" || method === "DELETE";
  }
  if (segments.length === 2 && resource === "subscriptions") {
    if (id === "materialize") return method === "POST";
    if (uuid.test(id)) return method === "GET" || method === "PATCH" || method === "DELETE";
    return false;
  }
  if (segments.length !== 3 || resource !== "documents" || !uuid.test(id)) return false;
  return method === "GET" ? action === "file" : method === "POST" && action === "review";
}

function resolveForwardedProto(request: NextRequest): "http" | "https" | null {
  const forwardedProto = request.headers
    .get("x-forwarded-proto")
    ?.split(",")[0]
    ?.trim()
    .toLowerCase()
    .replace(/:+$/, "");
  if (forwardedProto === "http" || forwardedProto === "https") {
    return forwardedProto;
  }
  const urlProto = request.nextUrl.protocol.replace(/:+$/, "").toLowerCase();
  return urlProto === "http" || urlProto === "https" ? urlProto : null;
}

function resolveExpectedOrigin(request: NextRequest): string | null {
  const configuredOrigin = process.env.PUBLIC_ORIGIN?.trim();
  if (configuredOrigin) {
    try {
      return new URL(configuredOrigin).origin;
    } catch {
      return null;
    }
  }

  const proto = resolveForwardedProto(request) ?? "http";
  const host = request.headers.get("host")?.trim() || request.nextUrl.host;
  if (!host) return null;

  try {
    return new URL(`${proto}://${host}`).origin;
  } catch {
    return null;
  }
}

function isCrossOriginWrite(request: NextRequest) {
  if (!["POST", "PUT", "PATCH", "DELETE"].includes(request.method)) return false;

  const fetchSite = request.headers.get("sec-fetch-site")?.trim().toLowerCase();
  if (fetchSite === "cross-site" || fetchSite === "same-site") return true;

  const origin = request.headers.get("origin")?.trim();
  const referer = request.headers.get("referer")?.trim();
  const candidate = origin || referer;
  if (!candidate) return false;

  const expectedOrigin = resolveExpectedOrigin(request);
  if (!expectedOrigin) return true;

  try {
    const normalizedOrigin = new URL(candidate).origin;
    return normalizedOrigin !== expectedOrigin;
  } catch {
    return true;
  }
}

// The API trusts this container (TRUSTED_PROXY_IPS) and keys its per-IP rate limits on the
// address forwarded here, so those limits are only as good as the edge proxy in front of web.
// Next.js fills x-forwarded-for with the socket peer only when the request has none (`??=` in
// next/dist/server/base-server.js) and never appends, so the rightmost entry is the one the
// nearest hop vouches for. That is the client only when the edge proxy appends the address it
// saw to X-Forwarded-For or overwrites the header. A client that reaches web directly, or
// through a proxy that passes the header on untouched, picks its own bucket by sending one; an
// edge proxy that sets only X-Real-IP puts every client in that proxy's bucket.
function forwardedClientIp(request: NextRequest): string | null {
  const nearest = request.headers.get("x-forwarded-for")?.split(",").at(-1)?.trim() ?? "";
  const address = nearest.replace(/^::ffff:(?=\d{1,3}(?:\.\d{1,3}){3}$)/i, "");
  return isIP(address) ? address : null;
}

async function proxy(request: NextRequest, context: RouteContext) {
  const { path } = await context.params;
  if (!supported(request.method, path)) {
    return Response.json({ detail: "This endpoint does not exist." }, { status: 404 });
  }
  if (isCrossOriginWrite(request)) {
    return Response.json({ detail: "Submit changes from the Budget Ledger dashboard." }, { status: 403 });
  }

  try {
    const target = new URL("/api/" + path.join("/"), process.env.BACKEND_URL ?? "http://127.0.0.1:8765");
    const searchParams = new URLSearchParams(request.nextUrl.searchParams);
    if (request.method === "GET" && path.length === 1 && path[0] === "overview") {
      const materialize = request.nextUrl.searchParams.get("materialize");
      if (materialize !== null) {
        searchParams.set("materialize", materialize);
      }
    }
    const serializedSearch = searchParams.toString();
    target.search = serializedSearch ? `?${serializedSearch}` : "";

    const headers = new Headers();
    for (const name of ["content-type", "content-length", "cookie"]) {
      const value = request.headers.get(name);
      if (value) headers.set(name, value);
    }
    const forwardedProto = resolveForwardedProto(request);
    if (forwardedProto) {
      headers.set("x-forwarded-proto", forwardedProto);
    }
    const clientIp = forwardedClientIp(request);
    if (clientIp) {
      headers.set("x-forwarded-for", clientIp);
    }

    const options: StreamInit = {
      method: request.method,
      headers,
      signal: request.signal,
      cache: "no-store",
      redirect: "error",
    };
    if (request.body && request.method !== "GET" && request.method !== "HEAD") {
      options.body = request.body;
      options.duplex = "half";
    }

    const upstream = await fetch(target, options);
    const responseHeaders = new Headers({
      "Cache-Control": "no-store",
      "X-Content-Type-Options": "nosniff",
    });
    for (const name of [
      "content-type",
      "content-disposition",
      "content-security-policy",
      "retry-after",
    ]) {
      const value = upstream.headers.get(name);
      if (value) responseHeaders.set(name, value);
    }
    if (isDocumentFileRequest(request.method, path)) {
      const contentType = upstream.headers.get("content-type")?.toLowerCase() ?? "";
      const isInlinePdf =
        contentType.startsWith("application/pdf") &&
        request.nextUrl.searchParams.get("download") !== "true";
      responseHeaders.set(
        "Content-Security-Policy",
        isInlinePdf ? DOCUMENT_PDF_CSP : DOCUMENT_FILE_CSP,
      );
      responseHeaders.set("X-Frame-Options", "SAMEORIGIN");
    }
    const setCookies =
      typeof upstream.headers.getSetCookie === "function"
        ? upstream.headers.getSetCookie()
        : [];
    if (setCookies.length > 0) {
      for (const cookie of setCookies) {
        responseHeaders.append("set-cookie", cookie);
      }
    } else {
      const single = upstream.headers.get("set-cookie");
      if (single) responseHeaders.append("set-cookie", single);
    }
    return new Response(upstream.body, {
      status: upstream.status,
      headers: responseHeaders,
    });
  } catch {
    if (request.signal.aborted) {
      return Response.json({ detail: "Request cancelled." }, { status: 499 });
    }
    return Response.json(
      { detail: "Budget Ledger could not reach its backend. Check the local services and try again." },
      { status: 503 },
    );
  }
}

export { proxy as GET, proxy as POST, proxy as PUT, proxy as PATCH, proxy as DELETE };

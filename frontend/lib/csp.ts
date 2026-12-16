/**
 * The policy for every page. Scripts run only with the request's nonce: Next.js reads it from
 * this header and stamps its own scripts, and 'strict-dynamic' lets those load their chunks.
 * Styles keep 'unsafe-inline' because React renders style attributes, which nonces cannot cover.
 */
export function pageContentSecurityPolicy(nonce: string, development = false): string {
  return [
    "default-src 'self'",
    `script-src 'self' 'nonce-${nonce}' 'strict-dynamic'${development ? " 'unsafe-eval'" : ""}`,
    "style-src 'self' 'unsafe-inline'",
    "font-src 'self'",
    "img-src 'self' data: blob:",
    "connect-src 'self'",
    "frame-ancestors 'none'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
  ].join("; ");
}

export function createNonce(): string {
  return btoa(crypto.randomUUID());
}

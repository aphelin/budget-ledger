import { describe, expect, it } from "vitest";

import { createNonce, pageContentSecurityPolicy } from "@/lib/csp";

function directive(policy: string, name: string): string {
  return policy.split(";").map((part) => part.trim()).find((part) => part.startsWith(name + " ")) ?? "";
}

describe("page content security policy", () => {
  it("allows scripts only by nonce in production", () => {
    const scripts = directive(pageContentSecurityPolicy("abc123"), "script-src");
    expect(scripts).toContain("'nonce-abc123'");
    expect(scripts).toContain("'strict-dynamic'");
    expect(scripts).not.toContain("'unsafe-inline'");
    expect(scripts).not.toContain("'unsafe-eval'");
  });

  it("adds eval only for the development server", () => {
    expect(directive(pageContentSecurityPolicy("n", true), "script-src")).toContain("'unsafe-eval'");
  });

  it("serves fonts from this origin only and forbids framing", () => {
    const policy = pageContentSecurityPolicy("n");
    expect(directive(policy, "font-src")).toBe("font-src 'self'");
    expect(policy).not.toContain("googleapis");
    expect(policy).not.toContain("gstatic");
    expect(directive(policy, "frame-ancestors")).toBe("frame-ancestors 'none'");
  });

  it("makes a fresh nonce each time", () => {
    expect(createNonce()).not.toBe(createNonce());
    expect(createNonce()).toMatch(/^[A-Za-z0-9+/]+=*$/);
  });
});

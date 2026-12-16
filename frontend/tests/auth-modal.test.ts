import { describe, expect, it } from "vitest";

import { authFailureMessage } from "@/components/auth-modal";

const NEUTRAL_SIGNUP_CONFLICT =
  "Could not create a workspace with these details. Sign in if you already have an account, or use a different email.";

describe("authFailureMessage", () => {
  it("does not say whether an email is registered when a signup conflicts", () => {
    const message = authFailureMessage(409, null, true, null);
    expect(message).toBe(NEUTRAL_SIGNUP_CONFLICT);
    expect(message).not.toMatch(/already exists/i);
  });

  it("prefers the API's own detail", () => {
    expect(authFailureMessage(409, { detail: NEUTRAL_SIGNUP_CONFLICT }, true, null)).toBe(
      NEUTRAL_SIGNUP_CONFLICT,
    );
    expect(authFailureMessage(401, { detail: "Invalid email or password." }, false, null)).toBe(
      "Invalid email or password.",
    );
  });

  it("adds the wait to a rate-limit message that lacks one", () => {
    expect(authFailureMessage(429, { detail: "Too many requests." }, false, "12")).toBe(
      "Too many requests. Try again in 12s.",
    );
    expect(authFailureMessage(429, null, false, "12")).toBe(
      "Too many attempts. Wait 12 seconds and try again.",
    );
  });

  it("falls back to wording for the attempted action", () => {
    expect(authFailureMessage(500, null, true, null)).toBe(
      "Could not create your workspace right now. Try again in a moment.",
    );
    expect(authFailureMessage(500, null, false, null)).toBe(
      "Could not sign you in right now. Try again in a moment.",
    );
  });
});

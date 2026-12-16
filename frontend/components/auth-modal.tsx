"use client";

import Image from "next/image";
import {
  useEffect,
  useId,
  useRef,
  useState,
  type FormEvent,
} from "react";
import { parseRetryAfterSeconds, trapDialogFocusKeyDown } from "@/lib/ledger";
import { ThemeToggle } from "./theme-toggle";
import "@/app/landing.css";

export type AuthModalStatus = {
  authenticated: boolean;
  user: {
    id: string;
    email: string;
    name: string;
    is_guest: boolean;
  } | null;
};

export type AuthModalProps = {
  open: boolean;
  mode: "login" | "signup";
  notice?: string | null;
  onModeChange: (m: "login" | "signup") => void;
  onClose: () => void;
  onAuthSuccess: (status: AuthModalStatus) => void;
  onTryDemo: () => Promise<void> | void;
  demoBusy?: boolean;
  demoDocumentsCount?: number;
};

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const AUTH_EXIT_DURATION_MS = 190;

type AuthPresenceState = "entering" | "open" | "closing";

function extractErrorMessage(payload: unknown, fallback: string): string {
  if (!payload || typeof payload !== "object") return fallback;
  const record = payload as Record<string, unknown>;
  if (typeof record.detail === "string" && record.detail.trim()) {
    return record.detail.trim();
  }
  if (Array.isArray(record.detail) && record.detail.length > 0) {
    const first = record.detail[0];
    if (first && typeof first === "object" && "msg" in first) {
      const msg = String((first as { msg?: unknown }).msg ?? "").trim();
      if (msg) return msg;
    }
  }
  if (typeof record.message === "string" && record.message.trim()) {
    return record.message.trim();
  }
  return fallback;
}

export function authFailureMessage(
  status: number,
  payload: unknown,
  isSignup: boolean,
  retryAfter: string | null,
): string {
  if (status === 429) {
    const retrySecs = parseRetryAfterSeconds(retryAfter);
    const fallback = retrySecs
      ? `Too many attempts. Wait ${retrySecs} seconds and try again.`
      : "Too many attempts. Please wait a moment and try again.";
    const msg = extractErrorMessage(payload, fallback);
    return retrySecs && !/\b\d+\s*(?:s|sec|second)/i.test(msg)
      ? `${msg} Try again in ${retrySecs}s.`
      : msg;
  }
  if (status === 409) {
    // Same wording as the API: saying the email is taken would reveal who has an account.
    return extractErrorMessage(
      payload,
      "Could not create a workspace with these details. Sign in if you already have an account, or use a different email.",
    );
  }
  if (status === 401) {
    return extractErrorMessage(
      payload,
      "That email and password did not match. Check both and try again.",
    );
  }
  return extractErrorMessage(
    payload,
    isSignup
      ? "Could not create your workspace right now. Try again in a moment."
      : "Could not sign you in right now. Try again in a moment.",
  );
}

export function AuthModal({
  open,
  mode,
  notice = null,
  onModeChange,
  onClose,
  onAuthSuccess,
  onTryDemo,
  demoBusy = false,
  demoDocumentsCount,
}: AuthModalProps) {
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [mounted, setMounted] = useState(open);
  const [presenceState, setPresenceState] = useState<AuthPresenceState>(
    open ? "open" : "closing",
  );
  const mountedRef = useRef(mounted);
  mountedRef.current = mounted;

  const headingId = useId();
  const descId = useId();
  const nameId = useId();
  const emailId = useId();
  const passwordId = useId();
  const dialogRef = useRef<HTMLDivElement>(null);
  const firstFieldRef = useRef<HTMLInputElement>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);
  const focusOpenRef = useRef(false);
  const submittingRef = useRef(false);
  const prevModeRef = useRef(mode);

  const isSignup = mode === "signup";
  const busy = submitting || demoBusy;

  const demoCountLabel =
    typeof demoDocumentsCount === "number" && demoDocumentsCount > 0
      ? `${demoDocumentsCount} ${demoDocumentsCount === 1 ? "file" : "files"}`
      : "sample ledger";

  useEffect(() => {
    const reducedMotion =
      typeof window !== "undefined" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    if (open) {
      setMounted(true);
      if (reducedMotion) {
        setPresenceState("open");
        return;
      }
      setPresenceState("entering");
      let raf2 = 0;
      const raf1 = window.requestAnimationFrame(() => {
        raf2 = window.requestAnimationFrame(() => {
          setPresenceState("open");
        });
      });
      return () => {
        window.cancelAnimationFrame(raf1);
        window.cancelAnimationFrame(raf2);
      };
    }

    if (!mountedRef.current) {
      return;
    }

    if (reducedMotion) {
      setPresenceState("closing");
      setMounted(false);
      return;
    }

    setPresenceState("closing");
    const exitTimer = window.setTimeout(() => {
      setMounted(false);
    }, AUTH_EXIT_DURATION_MS);

    return () => {
      window.clearTimeout(exitTimer);
    };
  }, [open]);

  useEffect(() => {
    const modeChanged = prevModeRef.current !== mode;
    prevModeRef.current = mode;
    if (!open || modeChanged) {
      setName("");
      setEmail("");
      setPassword("");
      setShowPassword(false);
      setError(null);
    } else {
      setError(null);
    }
  }, [mode, open]);

  useEffect(() => {
    if (!mounted) return;

    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";

    return () => {
      document.body.style.overflow = prevOverflow;
    };
  }, [mounted]);

  useEffect(() => {
    if (open && !focusOpenRef.current) {
      focusOpenRef.current = true;
      previousFocusRef.current =
        typeof document !== "undefined" && document.activeElement instanceof HTMLElement
          ? document.activeElement
          : null;
    } else if (!open && focusOpenRef.current) {
      focusOpenRef.current = false;
      const prev = previousFocusRef.current;
      previousFocusRef.current = null;
      if (prev && prev.isConnected) {
        prev.focus();
      }
    }
  }, [open]);

  useEffect(() => {
    return () => {
      if (focusOpenRef.current) {
        focusOpenRef.current = false;
        const prev = previousFocusRef.current;
        previousFocusRef.current = null;
        if (prev && prev.isConnected) {
          prev.focus();
        }
      }
    };
  }, []);

  useEffect(() => {
    if (!open || !mounted) return;

    const focusTimer = window.setTimeout(() => {
      firstFieldRef.current?.focus();
    }, 40);

    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Tab") {
        trapDialogFocusKeyDown(event, dialogRef.current);
        return;
      }
      if (event.defaultPrevented) return;
      if (event.key === "Escape") {
        event.preventDefault();
        if (!busy) {
          onClose();
        }
      }
    }

    document.addEventListener("keydown", handleKeyDown);
    return () => {
      window.clearTimeout(focusTimer);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [open, mounted, busy, onClose]);

  if (!mounted) return null;

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || submittingRef.current) return;

    const trimmedName = name.trim();
    const trimmedEmail = email.trim().toLowerCase();

    if (isSignup && trimmedName.length < 2) {
      setError("Enter your name (at least 2 characters) to continue.");
      return;
    }
    if (!EMAIL_PATTERN.test(trimmedEmail)) {
      setError("Enter a valid email address so you can sign back in later.");
      return;
    }
    if (isSignup && password.length < 6) {
      setError("Choose a password with at least 6 characters.");
      return;
    }
    if (!isSignup && password.length === 0) {
      setError("Enter your password to sign in.");
      return;
    }

    setError(null);
    submittingRef.current = true;
    setSubmitting(true);

    try {
      const endpoint = isSignup ? "/api/auth/signup" : "/api/auth/login";
      const body = isSignup
        ? { name: trimmedName, email: trimmedEmail, password }
        : { email: trimmedEmail, password };

      const response = await fetch(endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "same-origin",
        body: JSON.stringify(body),
      });

      let payload: unknown = null;
      try {
        payload = await response.json();
      } catch {
        payload = null;
      }

      if (!response.ok) {
        setError(
          authFailureMessage(
            response.status,
            payload,
            isSignup,
            response.headers.get("retry-after"),
          ),
        );
        return;
      }

      const status = payload as AuthModalStatus;
      setPassword("");
      onAuthSuccess({
        authenticated: Boolean(status?.authenticated),
        user: status?.user ?? null,
      });
    } catch {
      setError("Could not reach the server. Check your connection and try again.");
    } finally {
      submittingRef.current = false;
      setSubmitting(false);
    }
  }

  const displayedAlert = error ?? notice;

  return (
    <div
      className="auth-backdrop"
      data-state={presenceState}
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget && open && !busy) {
          onClose();
        }
      }}
    >
      <div
        ref={dialogRef}
        tabIndex={-1}
        className="auth-dialog"
        data-state={presenceState}
        role="dialog"
        aria-modal="true"
        aria-labelledby={headingId}
        aria-describedby={descId}
      >
        <aside className="auth-visual-panel" aria-hidden="true">
          <Image
            src="/auth-visual-dark.webp"
            alt=""
            width={720}
            height={960}
            unoptimized
            loading="lazy"
            className="auth-visual-bg auth-visual-bg-dark"
          />
          <Image
            src="/auth-visual-light.webp"
            alt=""
            width={720}
            height={960}
            unoptimized
            loading="lazy"
            className="auth-visual-bg auth-visual-bg-light"
          />
          <div className="auth-visual-scrim" />
          <div className="auth-visual-content">
            <div className="auth-visual-top">
              <div className="auth-visual-brand">
                <img
                  src="/brand-logo.png"
                  alt=""
                  width={36}
                  height={36}
                  className="auth-brand-logo"
                />
                <div>
                  <div className="auth-brand-name">Budget Ledger</div>
                  <div className="auth-brand-sub">Personal finance ledger</div>
                </div>
              </div>
            </div>

            <div className="auth-visual-copy">
              <p className="auth-visual-lead">
                Your receipts and monthly budgets stay private to your account.
              </p>
              <ul className="auth-visual-list">
                <li>
                  <span className="auth-visual-bullet" />
                  <span>Upload PDF, image, Word, or text receipts</span>
                </li>
                <li>
                  <span className="auth-visual-bullet" />
                  <span>Convert 34 currencies into one base ledger</span>
                </li>
                <li>
                  <span className="auth-visual-bullet" />
                  <span>Trace any total back to its original file</span>
                </li>
              </ul>
            </div>
          </div>
        </aside>

        <div className="auth-form-panel">
          <div className="auth-top-bar">
            <div className="auth-mobile-brand">
              <img
                src="/brand-logo.png"
                alt="Budget Ledger"
                width={30}
                height={30}
                className="auth-brand-logo"
              />
              <span className="auth-mobile-brand-name">Budget Ledger</span>
            </div>
            <div className="auth-top-controls">
              <ThemeToggle compact />
              <button
                type="button"
                className="auth-close-btn"
                onClick={onClose}
                disabled={busy || !open}
                aria-label="Close sign in dialog"
              >
                <svg
                  width="18"
                  height="18"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.9"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  aria-hidden="true"
                >
                  <path d="M18 6 6 18" />
                  <path d="m6 6 12 12" />
                </svg>
              </button>
            </div>
          </div>

          <div className="auth-heading-block">
            <h2 id={headingId} className="auth-heading">
              {isSignup ? "Create empty workspace" : "Sign in to your ledger"}
            </h2>
            <p id={descId} className="auth-sub">
              {isSignup
                ? "Start with an empty private ledger with no sample data."
                : "Open your saved receipts and monthly budgets."}
            </p>
          </div>

          {displayedAlert && (
            <div className="auth-error-banner" role="alert">
              <svg
                width="17"
                height="17"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.8"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
              >
                <circle cx="12" cy="12" r="9.5" />
                <path d="M12 8v4.5" />
                <path d="M12 16h.01" />
              </svg>
              <span>{displayedAlert}</span>
            </div>
          )}

          <form className="auth-form" onSubmit={handleSubmit} noValidate>
            {isSignup && (
              <div className="auth-field">
                <label htmlFor={nameId} className="auth-label">
                  Full name
                </label>
                <input
                  ref={isSignup ? firstFieldRef : undefined}
                  id={nameId}
                  name="name"
                  type="text"
                  autoComplete="name"
                  required
                  className="auth-input"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="Hannah Novak"
                  disabled={busy}
                />
              </div>
            )}

            <div className="auth-field">
              <label htmlFor={emailId} className="auth-label">
                Email address
              </label>
              <input
                ref={!isSignup ? firstFieldRef : undefined}
                id={emailId}
                name="email"
                type="email"
                autoComplete="email"
                required
                className="auth-input"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="hannah@novak.co"
                disabled={busy}
              />
            </div>

            <div className="auth-field">
              <div className="auth-label-row">
                <label htmlFor={passwordId} className="auth-label">
                  Password
                </label>
                {isSignup && (
                  <span className="auth-field-hint">At least 6 characters</span>
                )}
              </div>
              <div className="auth-password-wrap">
                <input
                  id={passwordId}
                  name="password"
                  type={showPassword ? "text" : "password"}
                  autoComplete={isSignup ? "new-password" : "current-password"}
                  required
                  minLength={isSignup ? 6 : 1}
                  className="auth-input auth-password-input"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder={isSignup ? "Choose a password" : "Enter your password"}
                  disabled={busy}
                />
                <button
                  type="button"
                  className="auth-password-toggle"
                  onClick={() => setShowPassword((prev) => !prev)}
                  aria-label={showPassword ? "Hide password" : "Show password"}
                  aria-pressed={showPassword}
                  disabled={busy}
                >
                  {showPassword ? "Hide" : "Show"}
                </button>
              </div>
            </div>

            <button
              type="submit"
              className="auth-submit-btn"
              disabled={busy}
            >
              {submitting
                ? isSignup
                  ? "Creating workspace..."
                  : "Signing in..."
                : isSignup
                  ? "Create empty workspace"
                  : "Sign in"}
            </button>
          </form>

          <div className="auth-switch-row">
            <span>
              {isSignup ? "Already have an account?" : "Need a workspace?"}
            </span>
            <button
              type="button"
              className="auth-switch-btn"
              onClick={() => onModeChange(isSignup ? "login" : "signup")}
              disabled={busy}
            >
              {isSignup ? "Sign in" : "Sign up"}
            </button>
          </div>

          <div className="auth-divider" aria-hidden="true">
            <span>or try the sample ledger</span>
          </div>

          <button
            type="button"
            className="auth-demo-btn"
            onClick={() => {
              if (!busy) void onTryDemo();
            }}
            disabled={busy}
          >
            <svg
              width="17"
              height="17"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.8"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              <polygon points="6 4 20 12 6 20 6 4" />
            </svg>
            <span>
              {demoBusy
                ? "Launching Guest Demo..."
                : `Launch Guest Demo (${demoCountLabel})`}
            </span>
          </button>
        </div>
      </div>
    </div>
  );
}

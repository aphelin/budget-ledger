"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { AuthModal } from "@/components/auth-modal";
import { Dashboard } from "@/components/dashboard";
import { LandingPage } from "@/components/landing-page";
import {
  errorMessage,
  parseFxRates,
  parseRetryAfterSeconds,
  subscribeUnauthorized,
  type AuthStatus,
  type FxRatesResponse,
} from "@/lib/ledger";
import { useToast } from "@/components/toast";

export default function Page() {
  const { toast } = useToast();
  const [auth, setAuth] = useState<AuthStatus | null>(null);
  const [fxRates, setFxRates] = useState<Record<string, number> | undefined>(undefined);
  const [authModalOpen, setAuthModalOpen] = useState(false);
  const [authModalMode, setAuthModalMode] = useState<"login" | "signup">("signup");
  const [authModalNotice, setAuthModalNotice] = useState<string | null>(null);
  const [demoBusy, setDemoBusy] = useState(false);
  const lastUnauthorizedAtRef = useRef(0);

  useEffect(() => {
    const controller = new AbortController();

    fetch("/api/auth/me", { credentials: "same-origin", signal: controller.signal })
      .then(async (res) => {
        if (!res.ok) {
          throw new Error(`Auth status ${res.status}`);
        }
        return (await res.json()) as AuthStatus;
      })
      .then((data) => {
        if (!controller.signal.aborted) {
          setAuth(data);
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setAuth({
            authenticated: false,
            auto_demo: false,
            user: null,
            base_currency: "USD",
          });
        }
      });

    fetch("/api/fx", { credentials: "same-origin", signal: controller.signal })
      .then((res) => (res.ok ? (res.json() as Promise<FxRatesResponse>) : null))
      .then((data) => {
        if (!controller.signal.aborted && data) {
          const parsed = parseFxRates(data);
          if (parsed) setFxRates(parsed);
        }
      })
      .catch(() => {});

    return () => controller.abort();
  }, []);

  useEffect(() => {
    return subscribeUnauthorized(({ message }) => {
      const now = Date.now();
      if (now - lastUnauthorizedAtRef.current < 3000) return;
      lastUnauthorizedAtRef.current = now;
      const friendly =
        message && !/^\d+$/.test(message)
          ? message
          : "Your session expired — please sign in again.";
      setAuth((prev) => ({
        demo_documents: prev?.demo_documents,
        base_currency: prev?.base_currency,
        authenticated: false,
        auto_demo: false,
        user: null,
      }));
      setAuthModalMode("login");
      setAuthModalNotice("Your session expired — please sign in again.");
      setAuthModalOpen(true);
      toast({
        tone: "warning",
        title: "Session expired",
        description: friendly,
      });
    });
  }, [toast]);

  const handleOpenAuth = useCallback((mode: "login" | "signup") => {
    setAuthModalNotice(null);
    setAuthModalMode(mode);
    setAuthModalOpen(true);
  }, []);

  const handleAuthChange = useCallback((next: AuthStatus) => {
    setAuth((prev) => ({
      demo_documents: prev?.demo_documents,
      base_currency: prev?.base_currency,
      ...next,
    }));
  }, []);

  const handleAuthSuccess = useCallback(
    (status: {
      authenticated: boolean;
      user: { id: string; email: string; name: string; is_guest: boolean } | null;
    }) => {
      setAuth((prev) => ({
        demo_documents: prev?.demo_documents,
        base_currency: prev?.base_currency,
        authenticated: status.authenticated,
        auto_demo: false,
        user: status.user,
      }));
      setAuthModalNotice(null);
      setAuthModalOpen(false);
      const who = status.user?.name || status.user?.email;
      toast({
        tone: "success",
        title: authModalMode === "signup" ? "Workspace created" : "Signed in",
        description: who ? `Welcome, ${who}.` : "Your private ledger is ready.",
      });
    },
    [authModalMode, toast],
  );

  const handleTryDemo = useCallback(async () => {
    if (demoBusy) return;
    setDemoBusy(true);
    try {
      const response = await fetch("/api/auth/guest", {
        method: "POST",
        credentials: "same-origin",
      });
      if (!response.ok) {
        const body = await response.json().catch(() => null);
        const retrySecs = parseRetryAfterSeconds(response.headers.get("retry-after"));
        const detail =
          response.status === 429
            ? retrySecs
              ? `Too many requests. Wait ${retrySecs} seconds and try again.`
              : typeof body?.detail === "string"
                ? body.detail
                : "Too many requests. Please wait a moment and try again."
            : typeof body?.detail === "string"
              ? body.detail
              : `Could not open Guest Demo (${response.status}).`;
        toast({
          tone: "warning",
          title: response.status === 429 ? "Rate limit reached" : "Guest Demo unavailable",
          description: detail,
        });
        return;
      }
      const nextStatus = (await response.json()) as AuthStatus;
      setAuth((prev) => ({
        demo_documents: prev?.demo_documents,
        base_currency: prev?.base_currency,
        ...nextStatus,
        authenticated: true,
      }));
      setAuthModalNotice(null);
      setAuthModalOpen(false);
      toast({
        tone: "info",
        title: "Guest Demo ready",
        description: "Loaded the 2026 sample ledger and budgets.",
      });
    } catch (error) {
      toast({
        tone: "warning",
        title: "Guest Demo unavailable",
        description: errorMessage(error),
      });
    } finally {
      setDemoBusy(false);
    }
  }, [demoBusy, toast]);

  const handleOpenLanding = useCallback(() => {
    setAuth((prev) => ({
      demo_documents: prev?.demo_documents,
      base_currency: prev?.base_currency,
      authenticated: false,
      auto_demo: false,
      user: null,
    }));
  }, []);

  if (auth === null) {
    return (
      <div className="auth-gate-loader" role="status" aria-label="Loading Budget Ledger">
        <div className="auth-gate-loader-card">
          <img
            src="/brand-logo.png"
            alt="Budget Ledger"
            width={40}
            height={40}
            className="auth-gate-loader-logo"
          />
          <span className="auth-gate-loader-title">Budget Ledger</span>
          <span className="skeleton auth-gate-loader-bar" aria-hidden="true" />
        </div>
      </div>
    );
  }

  const showWorkspace = Boolean(auth.authenticated || auth.auto_demo);

  return (
    <>
      {showWorkspace ? (
        <>
          <a className="skip-link" href="#main">
            Skip to content
          </a>
          <Dashboard
            authUser={auth.user}
            onAuthChange={handleAuthChange}
            onOpenAuth={handleOpenAuth}
            onOpenLanding={handleOpenLanding}
          />
        </>
      ) : (
        <LandingPage
          onTryDemo={handleTryDemo}
          onOpenAuth={handleOpenAuth}
          demoDocumentsCount={auth.demo_documents}
          demoBusy={demoBusy}
          baseCurrency={auth.base_currency}
          rates={fxRates}
        />
      )}

      <AuthModal
        open={authModalOpen}
        mode={authModalMode}
        notice={authModalNotice}
        onModeChange={(nextMode) => {
          setAuthModalNotice(null);
          setAuthModalMode(nextMode);
        }}
        onClose={() => {
          setAuthModalNotice(null);
          setAuthModalOpen(false);
        }}
        onAuthSuccess={handleAuthSuccess}
        onTryDemo={handleTryDemo}
        demoBusy={demoBusy}
        demoDocumentsCount={auth.demo_documents}
      />
    </>
  );
}

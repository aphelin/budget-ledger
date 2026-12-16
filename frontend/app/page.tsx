"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { AuthModal } from "@/components/auth-modal";
import { Dashboard } from "@/components/dashboard";
import { LandingPage } from "@/components/landing-page";
import { authApi, errorMessage, subscribeUnauthorized, type AuthStatus } from "@/lib/ledger";
import { useToast } from "@/components/toast";
import { useFxRates } from "@/components/use-fx-rates";
import { useGuestDemo } from "@/components/use-guest-demo";

export default function Page() {
  const { toast } = useToast();
  const [auth, setAuth] = useState<AuthStatus | null>(null);
  const [authError, setAuthError] = useState("");
  const [authAttempt, setAuthAttempt] = useState(0);
  const [authModalOpen, setAuthModalOpen] = useState(false);
  const [authModalMode, setAuthModalMode] = useState<"login" | "signup">("signup");
  const [authModalNotice, setAuthModalNotice] = useState<string | null>(null);
  const lastUnauthorizedAtRef = useRef(0);

  useEffect(() => {
    const controller = new AbortController();
    authApi
      .me(controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) setAuth(data);
      })
      .catch((error) => {
        if (!controller.signal.aborted) setAuthError(errorMessage(error));
      });
    return () => controller.abort();
  }, [authAttempt]);

  const showWorkspace = Boolean(auth && (auth.authenticated || auth.auto_demo));
  const fxRates = useFxRates(auth !== null && !showWorkspace);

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

  const guestDemo = useGuestDemo((nextStatus) => {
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
  });

  const handleOpenLanding = useCallback(() => {
    setAuth((prev) => ({
      demo_documents: prev?.demo_documents,
      base_currency: prev?.base_currency,
      authenticated: false,
      auto_demo: false,
      user: null,
    }));
  }, []);

  if (auth === null && authError) {
    return (
      <div className="auth-gate-loader" role="alert">
        <div className="auth-gate-loader-card">
          <img
            src="/brand-logo.png"
            alt="Budget Ledger"
            width={40}
            height={40}
            className="auth-gate-loader-logo"
          />
          <span className="auth-gate-loader-title">Can&apos;t reach Budget Ledger</span>
          <p className="msg-error">{authError}</p>
          <button
            className="btn btn-dark"
            type="button"
            onClick={() => {
              setAuthError("");
              setAuthAttempt((attempt) => attempt + 1);
            }}
          >
            Retry
          </button>
        </div>
      </div>
    );
  }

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
          onTryDemo={guestDemo.start}
          onOpenAuth={handleOpenAuth}
          demoDocumentsCount={auth.demo_documents}
          demoBusy={guestDemo.busy}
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
        onTryDemo={guestDemo.start}
        demoBusy={guestDemo.busy}
        demoDocumentsCount={auth.demo_documents}
      />
    </>
  );
}

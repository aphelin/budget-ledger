"use client";

import { usePathname, useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";

import { AuthModal } from "./auth-modal";
import { Dashboard } from "./dashboard";
import { LandingPage } from "./landing-page";
import { useToast } from "./toast";
import { useFxRates } from "./use-fx-rates";
import { useGuestDemo } from "./use-guest-demo";
import { subscribeUnauthorized, type AuthStatus, type AuthUser } from "@/lib/ledger";

export type WorkspaceGateProps = {
  /** What the server learned from the session cookie, so the first paint is already right. */
  initialAuth: AuthStatus;
  initialMonth: string;
  children: ReactNode;
};

function signedOut(prev: AuthStatus): AuthStatus {
  return {
    demo_documents: prev.demo_documents,
    base_currency: prev.base_currency,
    authenticated: false,
    auto_demo: false,
    user: null,
  };
}

/** Shows the dashboard to a signed-in visitor and the landing page to everyone else. */
export function WorkspaceGate({ initialAuth, initialMonth, children }: WorkspaceGateProps) {
  const { toast } = useToast();
  const router = useRouter();
  const pathname = usePathname();
  const [auth, setAuth] = useState<AuthStatus>(initialAuth);
  const [authModalOpen, setAuthModalOpen] = useState(false);
  const [authModalMode, setAuthModalMode] = useState<"login" | "signup">("signup");
  const [authModalNotice, setAuthModalNotice] = useState<string | null>(null);
  const lastUnauthorizedAtRef = useRef(0);

  const showWorkspace = Boolean(auth.authenticated || auth.auto_demo);
  const fxRates = useFxRates(!showWorkspace);

  // The landing page lives at the root; a view URL without a session goes back there.
  useEffect(() => {
    if (!showWorkspace && pathname !== "/") router.replace("/");
  }, [showWorkspace, pathname, router]);

  useEffect(() => {
    return subscribeUnauthorized(({ message }) => {
      const now = Date.now();
      if (now - lastUnauthorizedAtRef.current < 3000) return;
      lastUnauthorizedAtRef.current = now;
      const friendly =
        message && !/^\d+$/.test(message)
          ? message
          : "Your session expired — please sign in again.";
      setAuth(signedOut);
      setAuthModalMode("login");
      setAuthModalNotice("Your session expired — please sign in again.");
      setAuthModalOpen(true);
      toast({ tone: "warning", title: "Session expired", description: friendly });
    });
  }, [toast]);

  const handleOpenAuth = useCallback((mode: "login" | "signup") => {
    setAuthModalNotice(null);
    setAuthModalMode(mode);
    setAuthModalOpen(true);
  }, []);

  const handleAuthChange = useCallback((next: AuthStatus) => {
    setAuth((prev) => ({
      demo_documents: prev.demo_documents,
      base_currency: prev.base_currency,
      ...next,
    }));
  }, []);

  const handleAuthSuccess = useCallback(
    (status: { authenticated: boolean; user: AuthUser | null }) => {
      setAuth((prev) => ({
        demo_documents: prev.demo_documents,
        base_currency: prev.base_currency,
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
      demo_documents: prev.demo_documents,
      base_currency: prev.base_currency,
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

  const handleOpenLanding = useCallback(() => setAuth(signedOut), []);

  return (
    <>
      {showWorkspace ? (
        <>
          <a className="skip-link" href="#main">
            Skip to content
          </a>
          <Dashboard
            authUser={auth.user}
            initialMonth={initialMonth}
            onAuthChange={handleAuthChange}
            onOpenAuth={handleOpenAuth}
            onOpenLanding={handleOpenLanding}
          >
            {children}
          </Dashboard>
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

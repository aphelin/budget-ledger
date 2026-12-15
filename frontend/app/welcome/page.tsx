"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { AuthModal } from "@/components/auth-modal";
import { LandingPage } from "@/components/landing-page";
import {
  errorMessage,
  parseFxRates,
  type AuthStatus,
  type AuthUser,
  type FxRatesResponse,
} from "@/lib/ledger";
import { useToast } from "@/components/toast";

export default function WelcomePage() {
  const router = useRouter();
  const { toast } = useToast();
  const [activeUser, setActiveUser] = useState<AuthUser | null>(null);
  const [demoDocumentsCount, setDemoDocumentsCount] = useState<number | undefined>(undefined);
  const [baseCurrency, setBaseCurrency] = useState<string>("USD");
  const [fxRates, setFxRates] = useState<Record<string, number> | undefined>(undefined);
  const [authModalOpen, setAuthModalOpen] = useState(false);
  const [authModalMode, setAuthModalMode] = useState<"login" | "signup">("signup");
  const [demoBusy, setDemoBusy] = useState(false);

  useEffect(() => {
    const controller = new AbortController();

    fetch("/api/auth/me", { credentials: "same-origin", signal: controller.signal })
      .then((res) => (res.ok ? (res.json() as Promise<AuthStatus>) : null))
      .then((data) => {
        if (!controller.signal.aborted && data) {
          if (data.authenticated === true && data.user) {
            setActiveUser(data.user);
          } else {
            setActiveUser(null);
          }
          if (typeof data.demo_documents === "number") {
            setDemoDocumentsCount(data.demo_documents);
          }
          if (data.base_currency) {
            setBaseCurrency(data.base_currency);
          }
        }
      })
      .catch(() => {});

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

  const handleOpenAuth = useCallback((mode: "login" | "signup") => {
    setAuthModalMode(mode);
    setAuthModalOpen(true);
  }, []);

  const handleOpenDashboard = useCallback(() => {
    router.push("/");
  }, [router]);

  const handleAuthSuccess = useCallback(() => {
    setAuthModalOpen(false);
    router.push("/");
  }, [router]);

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
        const detail =
          typeof body?.detail === "string"
            ? body.detail
            : `Could not open Guest Demo (${response.status}).`;
        toast({
          tone: "warning",
          title: "Guest Demo unavailable",
          description: detail,
        });
        return;
      }
      setAuthModalOpen(false);
      router.push("/");
    } catch (error) {
      toast({
        tone: "warning",
        title: "Guest Demo unavailable",
        description: errorMessage(error),
      });
    } finally {
      setDemoBusy(false);
    }
  }, [demoBusy, router, toast]);

  return (
    <>
      <LandingPage
        onTryDemo={handleTryDemo}
        onOpenAuth={handleOpenAuth}
        activeUser={activeUser}
        onOpenDashboard={handleOpenDashboard}
        demoDocumentsCount={demoDocumentsCount}
        demoBusy={demoBusy}
        baseCurrency={baseCurrency}
        rates={fxRates}
      />

      <AuthModal
        open={authModalOpen}
        mode={authModalMode}
        onModeChange={setAuthModalMode}
        onClose={() => setAuthModalOpen(false)}
        onAuthSuccess={handleAuthSuccess}
        onTryDemo={handleTryDemo}
        demoBusy={demoBusy}
        demoDocumentsCount={demoDocumentsCount}
      />
    </>
  );
}

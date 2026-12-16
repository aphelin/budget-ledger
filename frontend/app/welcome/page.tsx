"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { AuthModal } from "@/components/auth-modal";
import { LandingPage } from "@/components/landing-page";
import { authApi, errorMessage, type AuthUser } from "@/lib/ledger";
import { useToast } from "@/components/toast";
import { useFxRates } from "@/components/use-fx-rates";
import { useGuestDemo } from "@/components/use-guest-demo";

export default function WelcomePage() {
  const router = useRouter();
  const { toast } = useToast();
  const [activeUser, setActiveUser] = useState<AuthUser | null>(null);
  const [demoDocumentsCount, setDemoDocumentsCount] = useState<number | undefined>(undefined);
  const [baseCurrency, setBaseCurrency] = useState<string>("USD");
  const [authChecked, setAuthChecked] = useState(false);
  const [authModalOpen, setAuthModalOpen] = useState(false);
  const [authModalMode, setAuthModalMode] = useState<"login" | "signup">("signup");
  const fxRates = useFxRates(authChecked);

  useEffect(() => {
    const controller = new AbortController();
    authApi
      .me(controller.signal)
      .then((data) => {
        if (controller.signal.aborted) return;
        setActiveUser(data.authenticated === true && data.user ? data.user : null);
        if (typeof data.demo_documents === "number") {
          setDemoDocumentsCount(data.demo_documents);
        }
        if (data.base_currency) {
          setBaseCurrency(data.base_currency);
        }
        setAuthChecked(true);
      })
      .catch((error) => {
        if (controller.signal.aborted) return;
        toast({
          tone: "warning",
          title: "Can't reach Budget Ledger",
          description: errorMessage(error),
        });
      });
    return () => controller.abort();
  }, [toast]);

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

  const guestDemo = useGuestDemo(() => {
    setAuthModalOpen(false);
    router.push("/");
  });

  return (
    <>
      <LandingPage
        onTryDemo={guestDemo.start}
        onOpenAuth={handleOpenAuth}
        activeUser={activeUser}
        onOpenDashboard={handleOpenDashboard}
        demoDocumentsCount={demoDocumentsCount}
        demoBusy={guestDemo.busy}
        baseCurrency={baseCurrency}
        rates={fxRates}
      />

      <AuthModal
        open={authModalOpen}
        mode={authModalMode}
        onModeChange={setAuthModalMode}
        onClose={() => setAuthModalOpen(false)}
        onAuthSuccess={handleAuthSuccess}
        onTryDemo={guestDemo.start}
        demoBusy={guestDemo.busy}
        demoDocumentsCount={demoDocumentsCount}
      />
    </>
  );
}

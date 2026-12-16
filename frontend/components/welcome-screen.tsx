"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { AuthModal } from "./auth-modal";
import { LandingPage } from "./landing-page";
import { useToast } from "./toast";
import { useFxRates } from "./use-fx-rates";
import { useGuestDemo } from "./use-guest-demo";
import type { AuthUser } from "@/lib/ledger";

export type WelcomeScreenProps = {
  activeUser: AuthUser | null;
  demoDocumentsCount?: number;
  baseCurrency: string;
  /** Set when the server could not ask the API about the session. */
  unavailableMessage: string | null;
};

/** The landing page for visitors who may already have a session. */
export function WelcomeScreen({
  activeUser,
  demoDocumentsCount,
  baseCurrency,
  unavailableMessage,
}: WelcomeScreenProps) {
  const router = useRouter();
  const { toast } = useToast();
  const [authModalOpen, setAuthModalOpen] = useState(false);
  const [authModalMode, setAuthModalMode] = useState<"login" | "signup">("signup");
  const fxRates = useFxRates(unavailableMessage === null);

  useEffect(() => {
    if (unavailableMessage) {
      toast({
        tone: "warning",
        title: "Can't reach Budget Ledger",
        description: unavailableMessage,
      });
    }
  }, [unavailableMessage, toast]);

  const handleOpenAuth = useCallback((mode: "login" | "signup") => {
    setAuthModalMode(mode);
    setAuthModalOpen(true);
  }, []);

  const openDashboard = useCallback(() => {
    setAuthModalOpen(false);
    router.push("/");
  }, [router]);

  const guestDemo = useGuestDemo(openDashboard);

  return (
    <>
      <LandingPage
        onTryDemo={guestDemo.start}
        onOpenAuth={handleOpenAuth}
        activeUser={activeUser}
        onOpenDashboard={openDashboard}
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
        onAuthSuccess={openDashboard}
        onTryDemo={guestDemo.start}
        demoBusy={guestDemo.busy}
        demoDocumentsCount={demoDocumentsCount}
      />
    </>
  );
}

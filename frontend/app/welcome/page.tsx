import type { Metadata } from "next";

import { WelcomeScreen } from "@/components/welcome-screen";
import { getSession } from "@/lib/session";

export const metadata: Metadata = {
  alternates: { canonical: "/" },
};

export default async function WelcomePage() {
  const { status, error } = await getSession();
  return (
    <WelcomeScreen
      activeUser={status?.authenticated && status.user ? status.user : null}
      demoDocumentsCount={status?.demo_documents}
      baseCurrency={status?.base_currency ?? "USD"}
      unavailableMessage={error}
    />
  );
}

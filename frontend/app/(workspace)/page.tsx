import type { Metadata } from "next";

import { OverviewScreen } from "@/components/dashboard/screens";
import { getSession, viewMetadata, workspaceOpen } from "@/lib/session";

// The root is the landing page for visitors and the overview for signed-in users.
export async function generateMetadata(): Promise<Metadata> {
  const { status } = await getSession();
  return workspaceOpen(status) ? viewMetadata("Monthly overview") : {};
}

export default function OverviewPage() {
  return <OverviewScreen />;
}

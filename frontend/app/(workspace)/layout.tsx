import type { ReactNode } from "react";

import { BackendUnavailable } from "@/components/backend-unavailable";
import { WorkspaceGate } from "@/components/workspace-gate";
import { getSession, serverMonth } from "@/lib/session";

export default async function WorkspaceLayout({ children }: { children: ReactNode }) {
  const { status, error } = await getSession();
  if (status === null) return <BackendUnavailable message={error} />;
  return (
    <WorkspaceGate initialAuth={status} initialMonth={serverMonth()}>
      {children}
    </WorkspaceGate>
  );
}

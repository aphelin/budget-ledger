import { CopilotScreen } from "@/components/dashboard/screens";
import { requireWorkspace, viewMetadata } from "@/lib/session";

export const metadata = viewMetadata("AI Copilot");

export default async function CopilotPage() {
  await requireWorkspace();
  return <CopilotScreen />;
}

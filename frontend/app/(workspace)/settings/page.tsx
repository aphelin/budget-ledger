import { SettingsScreen } from "@/components/dashboard/screens";
import { requireWorkspace, viewMetadata } from "@/lib/session";

export const metadata = viewMetadata("Settings");

export default async function SettingsPage() {
  await requireWorkspace();
  return <SettingsScreen />;
}

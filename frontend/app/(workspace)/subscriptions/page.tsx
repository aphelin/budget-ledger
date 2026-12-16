import { SubscriptionsScreen } from "@/components/dashboard/screens";
import { requireWorkspace, viewMetadata } from "@/lib/session";

export const metadata = viewMetadata("Subscriptions");

export default async function SubscriptionsPage() {
  await requireWorkspace();
  return <SubscriptionsScreen />;
}

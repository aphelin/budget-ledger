import { TransactionsScreen } from "@/components/dashboard/screens";
import { requireWorkspace, viewMetadata } from "@/lib/session";

export const metadata = viewMetadata("Transactions");

export default async function TransactionsPage() {
  await requireWorkspace();
  return <TransactionsScreen />;
}

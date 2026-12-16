import { BudgetsScreen } from "@/components/dashboard/screens";
import { requireWorkspace, viewMetadata } from "@/lib/session";

export const metadata = viewMetadata("Category budgets");

export default async function BudgetsPage() {
  await requireWorkspace();
  return <BudgetsScreen />;
}

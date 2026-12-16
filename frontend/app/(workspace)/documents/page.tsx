import { DocumentsScreen } from "@/components/dashboard/screens";
import { requireWorkspace, viewMetadata } from "@/lib/session";

export const metadata = viewMetadata("Document vault");

export default async function DocumentsPage() {
  await requireWorkspace();
  return <DocumentsScreen />;
}

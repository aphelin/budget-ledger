import Link from "next/link";

import { StatusCard } from "@/components/status-card";

export default function NotFound() {
  return (
    <StatusCard title="Page not found" heading>
      <p className="status-card-copy">There is no Budget Ledger page at this address.</p>
      <Link className="btn btn-dark" href="/">
        Open Budget Ledger
      </Link>
    </StatusCard>
  );
}

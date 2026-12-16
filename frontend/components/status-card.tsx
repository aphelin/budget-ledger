import type { ReactNode } from "react";

export type StatusCardProps = {
  title: string;
  role?: "status" | "alert";
  label?: string;
  /** Error and not-found pages name the page; the loading card does not. */
  heading?: boolean;
  children?: ReactNode;
};

/** The full-page card for loading, error and not-found states. */
export function StatusCard({ title, role, label, heading = false, children }: StatusCardProps) {
  const Title = heading ? "h1" : "span";
  return (
    <div className="auth-gate-loader" role={role} aria-label={label}>
      <div className="auth-gate-loader-card">
        <img
          src="/brand-logo.png"
          alt="Budget Ledger"
          width={40}
          height={40}
          className="auth-gate-loader-logo"
        />
        <Title className="auth-gate-loader-title">{title}</Title>
        {children}
      </div>
    </div>
  );
}

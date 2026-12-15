"use client";

export type LandingFooterProps = {
  normalizedBase: string;
  hasActiveSession: boolean;
  demoBusy: boolean;
  onTryDemo: () => Promise<void> | void;
  onOpenAuth: (mode: "login" | "signup") => void;
  onOpenDashboard?: () => void;
};

export function LandingFooter({
  normalizedBase,
  hasActiveSession,
  demoBusy,
  onTryDemo,
  onOpenAuth,
  onOpenDashboard,
}: LandingFooterProps) {
  return (
    <footer className="lp-footer">
      <div className="lp-container lp-footer-grid">
        <div className="lp-footer-brand-col">
          <a href="#top" className="lp-brand">
            <img
              src="/brand-logo.png"
              alt="Budget Ledger"
              width={30}
              height={30}
              className="lp-brand-logo"
            />
            <span className="lp-brand-name">Budget Ledger</span>
          </a>
          <p className="lp-footer-note">
            Track receipts across 34 currencies and check every monthly total
            against the original file.
          </p>
        </div>

        <div className="lp-footer-col">
          <h3 className="lp-footer-heading">Product</h3>
          <ul className="lp-footer-links">
            <li>
              <a href="#pipeline">How it works</a>
            </li>
            <li>
              <a href="#multi-currency">Currency converter</a>
            </li>
            <li>
              <a href="#copilot">AI Copilot</a>
            </li>
            <li>
              <a href="#workspaces">Workspaces</a>
            </li>
          </ul>
        </div>

        <div className="lp-footer-col">
          <h3 className="lp-footer-heading">Built on</h3>
          <ul className="lp-footer-meta-list lp-mono">
            <li>PostgreSQL 17 + pgvector</li>
            <li>Local Ollama or Cloud AI</li>
            <li>S3 file storage</li>
            <li>34 currencies</li>
          </ul>
        </div>

        <div className="lp-footer-col">
          <h3 className="lp-footer-heading">Start</h3>
          <ul className="lp-footer-links">
            {hasActiveSession && (
              <li>
                <button
                  type="button"
                  className="lp-footer-btn"
                  onClick={() => onOpenDashboard?.()}
                >
                  Open Dashboard
                </button>
              </li>
            )}
            <li>
              <button
                type="button"
                className="lp-footer-btn"
                onClick={() => void onTryDemo()}
                disabled={demoBusy}
              >
                {demoBusy ? "Opening demo..." : "Launch Guest Demo"}
              </button>
            </li>
            <li>
              <button
                type="button"
                className="lp-footer-btn"
                onClick={() => onOpenAuth("signup")}
              >
                Create workspace
              </button>
            </li>
            <li>
              <button
                type="button"
                className="lp-footer-btn"
                onClick={() => onOpenAuth("login")}
              >
                Sign in
              </button>
            </li>
          </ul>
        </div>
      </div>

      <div className="lp-container lp-footer-bottom">
        <span>Budget Ledger · Base currency: {normalizedBase}</span>
        <span className="lp-mono">You confirm every entry before it saves</span>
      </div>
    </footer>
  );
}

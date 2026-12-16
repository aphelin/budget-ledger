"use client";

import { useEffect } from "react";

import "./globals.css";
import "./styles/app-states.css";
import { StatusCard } from "@/components/status-card";
import { LIGHT_SCHEME_QUERY, THEME_STORAGE_KEY, resolveTheme } from "@/lib/theme";

// Replaces the root layout when it fails, so it brings its own document and theme.
export default function GlobalError({ retry }: { error: unknown; retry: () => void }) {
  useEffect(() => {
    let stored: string | null = null;
    try {
      stored = window.localStorage.getItem(THEME_STORAGE_KEY);
    } catch {
      // Storage can be blocked; the system setting decides then.
    }
    document.documentElement.dataset.theme = resolveTheme(
      stored,
      window.matchMedia(LIGHT_SCHEME_QUERY).matches,
    );
  }, []);

  return (
    <html lang="en">
      <body>
        <title>Budget Ledger</title>
        <StatusCard title="Something went wrong" role="alert" heading>
          <p className="status-card-copy">Budget Ledger could not load. Try again in a moment.</p>
          <button className="btn btn-dark" type="button" onClick={retry}>
            Try again
          </button>
        </StatusCard>
      </body>
    </html>
  );
}

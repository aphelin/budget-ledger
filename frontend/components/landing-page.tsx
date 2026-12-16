"use client";

import { useMemo, useState } from "react";
import { convertAmountClient, getUnitRateClient } from "./fx-converter";
import "@/app/landing.css";
import { LandingChapters } from "./landing/chapters";
import {
  REFERENCE_CORRIDORS,
  SAMPLE_RECEIPTS,
  type LandingArtworks,
} from "./landing/data";
import { LandingFooter } from "./landing/footer";
import { LandingHeader, LandingHeroSection } from "./landing/hero-section";

export type LandingPageProps = {
  onTryDemo: () => Promise<void> | void;
  onOpenAuth: (mode: "login" | "signup") => void;
  activeUser?: { id: string; email: string; name: string; is_guest: boolean } | null;
  onOpenDashboard?: () => void;
  demoDocumentsCount?: number;
  demoBusy?: boolean;
  baseCurrency?: string;
  rates?: Record<string, number>;
};

const LANDING_ARTWORKS: LandingArtworks = {
  currencyGlobeDark: "/landing-currency-globe.webp",
  currencyGlobeLight: "/landing-currency-globe-light.webp",
  receiptAuditDark: "/landing-receipt-audit-dark.webp",
  receiptAuditLight: "/landing-receipt-audit-light.webp",
};

export function LandingPage({
  onTryDemo,
  onOpenAuth,
  activeUser = null,
  onOpenDashboard,
  demoDocumentsCount,
  demoBusy = false,
  baseCurrency = "USD",
  rates,
}: LandingPageProps) {
  const normalizedBase = baseCurrency.trim().toUpperCase() || "USD";
  const hasActiveSession = Boolean(activeUser && onOpenDashboard);

  const [selectedReceiptId, setSelectedReceiptId] = useState<string>(
    SAMPLE_RECEIPTS[0].id,
  );

  const referenceCorridors = useMemo(
    () =>
      REFERENCE_CORRIDORS.filter((item) => item.code !== normalizedBase).map(
        (item) => ({
          ...item,
          unitRate: getUnitRateClient(item.code, normalizedBase, rates),
        }),
      ),
    [normalizedBase, rates],
  );

  const activeReceipt = useMemo(
    () =>
      SAMPLE_RECEIPTS.find((item) => item.id === selectedReceiptId) ??
      SAMPLE_RECEIPTS[0],
    [selectedReceiptId],
  );

  const convertedReceiptValue = useMemo(
    () =>
      convertAmountClient(
        activeReceipt.amount,
        activeReceipt.currency,
        normalizedBase,
        rates,
      ),
    [activeReceipt, normalizedBase, rates],
  );

  const receiptUnitRate = useMemo(
    () => getUnitRateClient(activeReceipt.currency, normalizedBase, rates),
    [activeReceipt.currency, normalizedBase, rates],
  );

  const receiptRowsConverted = useMemo(
    () =>
      SAMPLE_RECEIPTS.map((item) => ({
        ...item,
        converted: convertAmountClient(
          item.amount,
          item.currency,
          normalizedBase,
          rates,
        ),
      })),
    [normalizedBase, rates],
  );

  const demoFilesLabel =
    typeof demoDocumentsCount === "number" && demoDocumentsCount > 0
      ? `${demoDocumentsCount} multi-currency files`
      : "Sample multi-currency files";

  const demoFilesShortLabel =
    typeof demoDocumentsCount === "number" && demoDocumentsCount > 0
      ? `${demoDocumentsCount} files`
      : "Sample ledger";

  return (
    <div id="top" className="lp-shell">
      <a href="#lp-main" className="skip-link">
        Skip to content
      </a>

      <LandingHeader
        hasActiveSession={hasActiveSession}
        demoBusy={demoBusy}
        onTryDemo={onTryDemo}
        onOpenAuth={onOpenAuth}
        onOpenDashboard={onOpenDashboard}
      />

      <main id="lp-main" className="lp-main">
        <LandingHeroSection
          normalizedBase={normalizedBase}
          hasActiveSession={hasActiveSession}
          demoBusy={demoBusy}
          onTryDemo={onTryDemo}
          onOpenAuth={onOpenAuth}
          onOpenDashboard={onOpenDashboard}
          activeReceipt={activeReceipt}
          receiptRowsConverted={receiptRowsConverted}
          receiptUnitRate={receiptUnitRate}
          onSelectReceipt={setSelectedReceiptId}
        />

        <LandingChapters
          artworks={LANDING_ARTWORKS}
          normalizedBase={normalizedBase}
          rates={rates}
          hasActiveSession={hasActiveSession}
          activeUser={activeUser}
          demoBusy={demoBusy}
          demoFilesLabel={demoFilesLabel}
          demoFilesShortLabel={demoFilesShortLabel}
          activeReceipt={activeReceipt}
          convertedReceiptValue={convertedReceiptValue}
          receiptUnitRate={receiptUnitRate}
          referenceCorridors={referenceCorridors}
          onSelectReceipt={setSelectedReceiptId}
          onTryDemo={onTryDemo}
          onOpenAuth={onOpenAuth}
          onOpenDashboard={onOpenDashboard}
        />
      </main>

      <LandingFooter
        normalizedBase={normalizedBase}
        hasActiveSession={hasActiveSession}
        demoBusy={demoBusy}
        onTryDemo={onTryDemo}
        onOpenAuth={onOpenAuth}
        onOpenDashboard={onOpenDashboard}
      />
    </div>
  );
}

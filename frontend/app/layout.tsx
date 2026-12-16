import type { Metadata, Viewport } from "next";
import { Chivo_Mono, Schibsted_Grotesk } from "next/font/google";
import { headers } from "next/headers";
import type { ReactNode } from "react";

import "./globals.css";
import "./components-wow.css";
import "./subscriptions.css";
import "./landing.css";
import "./styles/app-states.css";
import { ToastProvider } from "@/components/toast";
import { THEME_INIT_SCRIPT } from "@/lib/theme";

// Downloaded at build time and served from this origin. Glyphs these fonts lack fall through
// to the same system stack as before; with an explicit fallback list Next.js generates no
// metric-adjusted Arial face that would draw them differently.
const sans = Schibsted_Grotesk({
  subsets: ["latin"],
  weight: ["400", "500", "600", "700"],
  display: "swap",
  adjustFontFallback: false,
  fallback: ["-apple-system", "BlinkMacSystemFont", "Segoe UI", "sans-serif"],
  variable: "--font-schibsted-grotesk",
});
const mono = Chivo_Mono({
  subsets: ["latin"],
  weight: ["400", "500", "600", "700"],
  display: "swap",
  adjustFontFallback: false,
  fallback: ["ui-monospace", "SFMono-Regular", "Menlo", "monospace"],
  variable: "--font-chivo-mono",
});

const TITLE = "Budget Ledger";
const DESCRIPTION =
  "Track multi-currency cash flow in USD, review receipts and invoices, and ask questions with document citations.";

async function siteOrigin(): Promise<URL> {
  const configured = process.env.PUBLIC_ORIGIN?.trim();
  if (configured) return new URL(configured);
  const requestHeaders = await headers();
  const host = requestHeaders.get("host") ?? "localhost:3030";
  const proto = requestHeaders.get("x-forwarded-proto")?.split(",")[0]?.trim() || "http";
  return new URL(`${proto}://${host}`);
}

export async function generateMetadata(): Promise<Metadata> {
  return {
    metadataBase: await siteOrigin(),
    title: { default: TITLE, template: `%s · ${TITLE}` },
    description: DESCRIPTION,
    applicationName: TITLE,
    icons: { icon: "/brand-logo.png" },
    openGraph: {
      type: "website",
      siteName: TITLE,
      title: TITLE,
      description: DESCRIPTION,
      url: "/",
    },
    twitter: { card: "summary_large_image", title: TITLE, description: DESCRIPTION },
  };
}

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#f6f7f3" },
    { media: "(prefers-color-scheme: dark)", color: "#050605" },
  ],
};

export default async function RootLayout({ children }: { children: ReactNode }) {
  const nonce = (await headers()).get("x-nonce") ?? undefined;
  return (
    <html lang="en" className={`${sans.variable} ${mono.variable}`} suppressHydrationWarning>
      <head>
        <script nonce={nonce} dangerouslySetInnerHTML={{ __html: THEME_INIT_SCRIPT }} />
      </head>
      <body>
        <ToastProvider>{children}</ToastProvider>
      </body>
    </html>
  );
}

import { readFile } from "node:fs/promises";
import { join } from "node:path";
import { ImageResponse } from "next/og";

export const alt = "Budget Ledger: receipts and currencies in one ledger";
export const size = { width: 1200, height: 630 };
export const contentType = "image/png";

// Rendered once at build time from the brand mark and the landing page's own copy.
export default async function OpenGraphImage() {
  const logo = await readFile(join(process.cwd(), "public", "brand-logo.png"));
  return new ImageResponse(
    (
      <div
        style={{
          width: "100%",
          height: "100%",
          display: "flex",
          flexDirection: "column",
          justifyContent: "space-between",
          padding: "72px 80px",
          background: "linear-gradient(135deg, #050605 0%, #0f1a0c 62%, #1c2e12 100%)",
          color: "#f4f5f0",
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 24 }}>
          <img
            src={`data:image/png;base64,${logo.toString("base64")}`}
            width={84}
            height={84}
            alt=""
            style={{ borderRadius: 20 }}
          />
          <div style={{ fontSize: 40, fontWeight: 700, letterSpacing: -1 }}>Budget Ledger</div>
        </div>
        <div style={{ display: "flex", flexDirection: "column", gap: 24 }}>
          <div style={{ fontSize: 68, fontWeight: 700, lineHeight: 1.06, letterSpacing: -2 }}>
            All your receipts and currencies in one ledger.
          </div>
          <div style={{ fontSize: 30, lineHeight: 1.35, color: "#c7cdbf", maxWidth: 940 }}>
            Track multi-currency cash flow, review receipts and invoices, and ask questions with
            document citations.
          </div>
        </div>
        <div style={{ display: "flex", width: 160, height: 8, borderRadius: 8, background: "#a3e635" }} />
      </div>
    ),
    size,
  );
}

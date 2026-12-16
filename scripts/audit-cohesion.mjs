#!/usr/bin/env node
import { existsSync, readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative, resolve } from "node:path";

const ROOT = resolve(import.meta.dirname, "..");
const FRONTEND = join(ROOT, "frontend");
const SOURCE_DIRS = [
  join(FRONTEND, "app"),
  join(FRONTEND, "components"),
  join(FRONTEND, "lib"),
];
const PUB = join(FRONTEND, "public");

const legacyColorRe =
  /(#(?:0f766e|0d9488|14b8a6|115e59|047857|059669|10b981|34d399|5eead4|99f6e4|ccfbf1|0891b2|0e7490|1d4ed8|3b82f6|64748b|475569|334155|f1f5f9|e2e8f0)\b|rgba\(\s*15\s*,\s*23\s*,\s*42\b|rgba\(\s*15\s*,\s*118\s*,\s*110\b|rgba\(\s*13\s*,\s*148\s*,\s*136\b|rgba\(\s*20\s*,\s*184\s*,\s*166\b|rgba\(\s*59\s*,\s*130\s*,\s*246\b|rgba\(\s*14\s*,\s*165\s*,\s*233\b)/gi;

function walkAppSources(dir) {
  const results = [];
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const full = join(dir, entry.name);
    if (entry.isDirectory()) results.push(...walkAppSources(full));
    else if (/\.(css|ts|tsx)$/.test(entry.name)) results.push(full);
  }
  return results.sort();
}

const mode = process.argv[2] || "all";
const failures = [];

if (mode === "tokens" || mode === "all") {
  for (const dir of SOURCE_DIRS) {
    if (!existsSync(dir)) continue;
    for (const file of walkAppSources(dir)) {
      const name = relative(FRONTEND, file);
      const lines = readFileSync(file, "utf8").split(/\r?\n/);
      lines.forEach((line, idx) => {
        const hits = line.match(legacyColorRe);
        if (hits) {
          failures.push(`${name}:${idx + 1}: legacy color token ${[...new Set(hits)].join(", ")}`);
        }
      });
    }
  }
  if (failures.length) {
    console.error("LEGACY_TOKENS_FOUND:\n" + failures.slice(0, 30).join("\n"));
    process.exit(1);
  }
  console.log("COHESION_TOKENS_CLEAN");
}

if (mode === "assets" || mode === "all") {
  const required = [
    "brand-logo.png",
    "ai-copilot-icon.png",
    "auth-visual-dark.webp",
    "auth-visual-light.webp",
    "landing-moss-hero.webp",
    "landing-moss-light.webp",
    "landing-receipt-audit-dark.webp",
    "landing-receipt-audit-light.webp",
    "landing-currency-globe.webp",
    "landing-currency-globe-light.webp",
  ];
  for (const name of required) {
    const full = join(PUB, name);
    if (!existsSync(full) || statSync(full).size < 2000) {
      failures.push(`Missing or tiny required asset: frontend/public/${name}`);
    }
  }
  const dead = [
    "landing-fx-art.png",
    "landing-hero-art.png",
    "landing-pattern.png",
    "landing-vault-art.png",
    "landing-titanium-card.png",
  ];
  for (const name of dead) {
    if (existsSync(join(PUB, name))) {
      failures.push(`Dead unreferenced legacy asset still present: frontend/public/${name}`);
    }
  }
  const landingSrc = readFileSync(join(FRONTEND, "components", "landing-page.tsx"), "utf8");
  if (!landingSrc.includes("landing-currency-globe-light.webp")) {
    failures.push("landing-page.tsx does not reference /landing-currency-globe-light.webp");
  }
  if (!landingSrc.includes("landing-receipt-audit-dark.webp")) {
    failures.push("landing-page.tsx does not reference /landing-receipt-audit-dark.webp");
  }
  if (!landingSrc.includes("landing-receipt-audit-light.webp")) {
    failures.push("landing-page.tsx does not reference /landing-receipt-audit-light.webp");
  }
  if (failures.length) {
    console.error("ASSET_COHESION_FAILED:\n" + failures.join("\n"));
    process.exit(1);
  }
  console.log("COHESION_ASSETS_CLEAN");
}

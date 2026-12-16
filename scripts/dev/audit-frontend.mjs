#!/usr/bin/env node
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { existsSync, mkdirSync, readdirSync, readFileSync } from "node:fs";
import { join, resolve } from "node:path";

const ROOT = resolve(import.meta.dirname, "..", "..");
const FRONTEND_DIR = join(ROOT, "frontend");
const APP_DIR = join(FRONTEND_DIR, "app");
const SOURCE_DIRS = [
  APP_DIR,
  join(FRONTEND_DIR, "components"),
  join(FRONTEND_DIR, "lib"),
];

function hexToHsl(hex) {
  let clean = hex.slice(1);
  if (clean.length === 3 || clean.length === 4) {
    clean = clean
      .slice(0, 3)
      .split("")
      .map((c) => c + c)
      .join("");
  } else if (clean.length === 8) {
    clean = clean.slice(0, 6);
  }
  if (clean.length !== 6) return null;
  const r = parseInt(clean.slice(0, 2), 16) / 255;
  const g = parseInt(clean.slice(2, 4), 16) / 255;
  const b = parseInt(clean.slice(4, 6), 16) / 255;
  const max = Math.max(r, g, b);
  const min = Math.min(r, g, b);
  const d = max - min;
  if (d === 0) return { h: 0, s: 0 };
  const l = (max + min) / 2;
  const s = d / (1 - Math.abs(2 * l - 1));
  let h = 0;
  if (max === r) h = ((g - b) / d) % 6;
  else if (max === g) h = (b - r) / d + 2;
  else h = (r - g) / d + 4;
  h = Math.round(h * 60);
  if (h < 0) h += 360;
  return { h, s };
}

function walkFiles(dir) {
  const results = [];
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const full = join(dir, entry.name);
    if (entry.isDirectory()) results.push(...walkFiles(full));
    else if (/\.(css|ts|tsx)$/.test(entry.name)) results.push(full);
  }
  return results;
}

function runStaticAudit() {
  const stylesDir = join(APP_DIR, "styles");
  const globalCssFiles = [
    join(APP_DIR, "globals.css"),
    ...(existsSync(stylesDir)
      ? readdirSync(stylesDir, { withFileTypes: true })
          .filter((e) => e.isFile() && e.name.endsWith(".css"))
          .map((e) => join(stylesDir, e.name))
          .sort()
      : []),
  ];
  const css = globalCssFiles.map((f) => readFileSync(f, "utf8")).join("\n");
  assert.match(css, /Schibsted Grotesk/, "globals.css/styles must declare Schibsted Grotesk");
  assert.match(css, /Chivo Mono/, "globals.css/styles must declare Chivo Mono");
  assert.match(css, /min-height:\s*2\.75rem/, "controls must enforce 44px (2.75rem) min-height");
  assert.match(
    css,
    /@media\s*\(\s*prefers-reduced-motion:\s*reduce\s*\)/,
    "globals.css/styles must honor prefers-reduced-motion",
  );
  assert.doesNotMatch(
    css,
    /text-transform\s*:\s*uppercase/i,
    "avoid all-caps text-transform in CSS",
  );

  for (const match of css.matchAll(/#[0-9a-fA-F]{3,8}\b/g)) {
    const hsl = hexToHsl(match[0]);
    if (hsl && hsl.s > 0.12 && hsl.h >= 265 && hsl.h <= 330) {
      throw new Error(`Disallowed violet/lavender color token found: ${match[0]}`);
    }
  }
  assert.doesNotMatch(
    css,
    /oklch\([^)]*\b(?:27\d|28\d|29\d|30\d|31\d|32\d|330)(?:\.\d+)?\s*\)/i,
    "Disallowed violet oklch hue in CSS",
  );

  let articleTags = 0;
  const forbiddenCopy = /\b(lorem ipsum|your name here|Learn more|Click here)\b|\[NEED\]|\bTODO\b/;
  const appSources = [];

  for (const dir of SOURCE_DIRS) {
    if (!existsSync(dir)) continue;
    for (const file of walkFiles(dir)) {
      const text = readFileSync(file, "utf8");
      appSources.push(text);
      const strippedComments = text.replace(/\/\*[\s\S]*?\*\//g, "");
      const bad = strippedComments.match(forbiddenCopy);
      if (bad) {
        throw new Error(`Forbidden placeholder copy "${bad[0]}" found in ${file}`);
      }
      const articles = text.match(/<article\b/g);
      if (articles) articleTags += articles.length;
    }
  }

  assert.equal(
    articleTags,
    1,
    `Expected exactly 1 <article> landmark for Q&A reply, found ${articleTags}`,
  );

  const combined = appSources.join("\n");
  for (const required of [
    "Monthly overview",
    "Invoice or receipt",
    "Upload file",
    "Save to ledger",
    "Default month:",
    "No approved entries matched this question.",
  ]) {
    assert.ok(combined.includes(required), `Missing required UI string: ${required}`);
  }

  console.log("FRONTEND_AUDIT_OK");
}

function runLiveAudit(liveUrl, shotsDir) {
  const python = join(ROOT, "backend", ".venv", "bin", "python");
  assert.ok(existsSync(python), `Missing backend virtualenv python at ${python}`);
  if (shotsDir) mkdirSync(shotsDir, { recursive: true });

  const pyScript = `
import json, shutil, sys, time, urllib.error, urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright

base = sys.argv[1].rstrip("/")
shots = Path(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[2] else None

deadline = time.monotonic() + 30
while True:
    try:
        with urllib.request.urlopen(base + "/api/health", timeout=10) as resp:
            assert resp.status == 200, f"health status {resp.status}"
            payload = json.loads(resp.read().decode("utf-8"))
            assert payload.get("status") == "ok", payload
            break
    except (urllib.error.URLError, TimeoutError, ConnectionError, AssertionError) as exc:
        if time.monotonic() >= deadline:
            raise AssertionError(f"Timed out waiting for {base}/api/health: {exc}") from exc
        time.sleep(0.5)

with sync_playwright() as p:
    chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
    launch_opts = {"args": ["--no-sandbox"]}
    if chrome:
        launch_opts["executable_path"] = chrome
    browser = p.chromium.launch(**launch_opts)
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    errors = []
    page.on("pageerror", lambda err: errors.append(f"pageerror: {err}"))
    page.on("console", lambda msg: errors.append(f"console.{msg.type}: {msg.text}") if msg.type == "error" else None)

    resp = page.goto(base, wait_until="networkidle", timeout=30000)
    assert resp and resp.status == 200, f"page status {resp.status if resp else None}"
    demo_btn = page.get_by_role("button", name="Try live demo").first
    if demo_btn.is_visible():
        demo_btn.click()
    page.get_by_role("heading", name="Monthly overview", exact=True).wait_for(state="visible", timeout=15000)

    for label, w, h in [("desktop-1440", 1440, 900), ("tablet-1024", 1024, 768), ("tablet-768", 768, 1024), ("mobile-390", 390, 844), ("mobile-320", 320, 680)]:
        page.set_viewport_size({"width": w, "height": h})
        page.wait_for_timeout(150)
        dims = page.evaluate("() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth })")
        assert dims["sw"] == dims["iw"], f"Horizontal overflow at {w}x{h}: scrollWidth={dims['sw']} != innerWidth={dims['iw']}"
        for btn_name in ("Upload file", "Ask"):
            height = page.get_by_role("button", name=btn_name, exact=True).evaluate("el => el.getBoundingClientRect().height")
            assert height >= 44, f"Button {btn_name!r} too small at {w}x{h}: {height}px"
        if shots and label in ("desktop-1440", "tablet-768", "mobile-390"):
            page.screenshot(path=str(shots / f"{label}.png"), full_page=True)

    assert not errors, f"Browser runtime errors: {errors}"
    browser.close()
print("LIVE_DEMO_STACK_HEALTHY")
`;

  const result = spawnSync(python, ["-c", pyScript, liveUrl, shotsDir || ""], {
    cwd: ROOT,
    encoding: "utf8",
    timeout: 120000,
  });
  if (result.stdout) process.stdout.write(result.stdout);
  if (result.stderr) process.stderr.write(result.stderr);
  if (result.status !== 0) {
    throw new Error(`Live browser audit failed with status ${result.status}`);
  }
}

runStaticAudit();
const args = process.argv.slice(2);
const liveIdx = args.indexOf("--live");
if (liveIdx !== -1) {
  const url = args[liveIdx + 1];
  assert.ok(url, "--live requires a URL");
  const shotsIdx = args.indexOf("--shots");
  const shotsDir = shotsIdx !== -1 ? args[shotsIdx + 1] : process.env.AUDIT_SHOTS_DIR || "";
  runLiveAudit(url, shotsDir);
}

#!/usr/bin/env python3
"""Check for overlapping sibling elements, horizontal overflow and native <select>
elements at six viewports in both themes, on the landing page and the guest demo workspace.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE_URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:3030"
SHOTS_DIR = Path(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[2] else None
if SHOTS_DIR:
    SHOTS_DIR.mkdir(parents=True, exist_ok=True)

VIEWPORTS = [
    ("desktop-1440", 1440, 900),
    ("laptop-1280", 1280, 800),
    ("tablet-1024", 1024, 768),
    ("tablet-768", 768, 1024),
    ("mobile-390", 390, 844),
    ("mobile-320", 320, 680),
]

OVERLAP_JS = """(contextLabel) => {
  const issues = [];
  const vw = window.innerWidth;
  if (document.documentElement.scrollWidth > vw + 1) {
    issues.push(`[${contextLabel}] horizontal-overflow: scrollWidth=${document.documentElement.scrollWidth} > innerWidth=${vw}`);
  }
  const rawSelects = document.querySelectorAll('select');
  if (rawSelects.length > 0) {
    issues.push(`[${contextLabel}] raw-select-found: ${rawSelects.length} native <select> element(s)`);
  }
  const selectors = [
    // Landing Page 6-chapter containers
    '.lp-header-inner', '.lp-nav', '.lp-header-actions',
    '.lp-hero-cta-row', '.lp-stage-frame', '.lp-stage-top', '.lp-balance-row',
    '.lp-tf-pills', '.lp-stage-table-head', '.lp-stage-row',
    '.lp-radial-head', '.lp-radial-row', '.lp-engine-strip',
    '.lp-pipeline-grid', '.lp-pipeline-stats', '.lp-pipeline-steps', '.lp-step-head',
    '.lp-bento-grid', '.lp-access-row', '.lp-access-btns',
    '.lp-copilot-grid', '.lp-switchboard-head', '.lp-copilot-id',
    '.lp-switchboard-summary', '.lp-switch-actions', '.lp-artifact-head',
    '.lp-fx-grid', '.lp-receipt-tabs', '.lp-receipt-top', '.lp-receipt-meta',
    '.lp-receipt-conversion', '.lp-receipt-cashflow',
    '.lp-workspace-split', '.lp-pane-head', '.lp-pane-actions',
    '.lp-footer-grid', '.lp-footer-bottom',
    '.fx-converter-head', '.fx-quick-row', '.fx-pair-grid',
    '.fx-result-top', '.fx-result-main', '.fx-rate-footer',
    // Workspace containers
    '.app-frame', '.cmdbar-inner', '.cmdbar-left', '.cmdbar-right',
    '.cmdbar-title-row', '.cmdbar-desktop-controls', '.mobile-period-strip',
    '.mobile-account-strip', '.mobile-account-actions',
    '.mobile-strip', '.kpi-deck', '.overview-bottom-row', '.card-head',
    '.analytics-card-head', '.analytics-head-controls', '.analytics-insights-strip',
    '.analytics-categories-panel', '.analytics-split-grid', '.analytics-legend',
    '.toolbar', '.toolbar-right', '.entries-table tr', '.recent-row', '.doc-row',
    '.budget-row-top', '.copilot-head', '.chat-studio-grid', '.chat-composer'
  ];
  const vh = window.innerHeight;

  // Compact sticky mobile topbar check (<= 1024px)
  const cmdbarHeader = document.querySelector('.cmdbar');
  if (cmdbarHeader && vw <= 1024) {
    const chst = getComputedStyle(cmdbarHeader);
    const chr = cmdbarHeader.getBoundingClientRect();
    if (chst.display !== 'none' && chst.visibility !== 'hidden' && chr.height > 76) {
      issues.push(`[${contextLabel}] mobile-cmdbar-too-tall: height=${Math.round(chr.height)}px > 76px`);
    }
  }

  // Mobile floating 5-icon pill dock bounds, tab containment & non-clipping check
  const dock = document.querySelector('.mobile-strip');
  if (dock) {
    const dst = getComputedStyle(dock);
    const dr = dock.getBoundingClientRect();
    if (dst.display !== 'none' && dst.visibility !== 'hidden' && dr.width > 1 && dr.height > 1) {
      if (dr.left < -1 || dr.right > vw + 1 || dr.bottom > vh + 1 || dr.top < 0) {
        issues.push(`[${contextLabel}] mobile-dock-clipped: rect=(${Math.round(dr.left)},${Math.round(dr.top)},${Math.round(dr.right)},${Math.round(dr.bottom)}) vw=${vw} vh=${vh}`);
      }
      const tabs = [...dock.querySelectorAll('button.mobile-tab')].filter((b) => {
        const bst = getComputedStyle(b);
        const br = b.getBoundingClientRect();
        return bst.display !== 'none' && bst.visibility !== 'hidden' && br.width > 1 && br.height > 1;
      });
      if (tabs.length !== 5) {
        issues.push(`[${contextLabel}] mobile-dock-tab-count: expected 5, got ${tabs.length}`);
      }
      tabs.forEach((btn, idx) => {
        const br = btn.getBoundingClientRect();
        if (br.left < dr.left - 1 || br.right > dr.right + 1 || br.top < dr.top - 1 || br.bottom > dr.bottom + 1) {
          issues.push(`[${contextLabel}] mobile-dock-tab-outside-dock: tab[${idx}]="${btn.getAttribute('aria-label')}" rect=(${Math.round(br.left)}..${Math.round(br.right)}) dock=(${Math.round(dr.left)}..${Math.round(dr.right)})`);
        }
        if (br.left < -1 || br.right > vw + 1 || br.bottom > vh + 1) {
          issues.push(`[${contextLabel}] mobile-dock-tab-outside-vw: tab[${idx}]="${btn.getAttribute('aria-label')}" right=${Math.round(br.right)} vw=${vw}`);
        }
        const lbl = btn.querySelector('.mobile-tab-label');
        if (lbl) {
          const lst = getComputedStyle(lbl);
          if (lst.display !== 'none' && lst.visibility !== 'hidden') {
            const lr = lbl.getBoundingClientRect();
            if (lbl.scrollWidth > lbl.clientWidth + 1 || lr.right > br.right + 1 || lr.left < br.left - 1) {
              issues.push(`[${contextLabel}] mobile-dock-label-clipped: tab[${idx}]="${lbl.innerText.trim()}" scroll=${lbl.scrollWidth}/${lbl.clientWidth}`);
            }
          }
        }
        if (btn.scrollWidth > btn.clientWidth + 1) {
          issues.push(`[${contextLabel}] mobile-dock-btn-overflow: tab[${idx}]="${btn.getAttribute('aria-label')}" scroll=${btn.scrollWidth}/${btn.clientWidth}`);
        }
      });
      // Ensure dock does not overlap top command bar
      const cmdbar = document.querySelector('.cmdbar-inner');
      if (cmdbar) {
        const cr = cmdbar.getBoundingClientRect();
        const ox = Math.min(dr.right, cr.right) - Math.max(dr.left, cr.left);
        const oy = Math.min(dr.bottom, cr.bottom) - Math.max(dr.top, cr.top);
        if (ox > 2 && oy > 2) {
          issues.push(`[${contextLabel}] mobile-dock-overlaps-cmdbar(${Math.round(ox)}x${Math.round(oy)})`);
        }
      }
    }
  }

  // 3D Hero Stage perspective & floating depth badges check (desktop >= 1120px)
  const scene3d = document.querySelector('.lp-hero-3d-scene');
  if (scene3d && vw >= 1120) {
    const sst = getComputedStyle(scene3d);
    if (!sst.perspective || sst.perspective === 'none') {
      issues.push(`[${contextLabel}] hero-3d-missing-perspective: perspective=${sst.perspective}`);
    }
    const badges = [...scene3d.querySelectorAll('.lp-float-badge')];
    for (const bEl of badges) {
      const bst = getComputedStyle(bEl);
      const br = bEl.getBoundingClientRect();
      if (bst.display === 'none' || bst.visibility === 'hidden' || br.width <= 1) {
        issues.push(`[${contextLabel}] hero-3d-badge-hidden: ${bEl.className}`);
        continue;
      }
      if (br.left < -1 || br.right > vw + 1) {
        issues.push(`[${contextLabel}] hero-3d-badge-clipped-x: ${bEl.className} left=${Math.round(br.left)} right=${Math.round(br.right)} vw=${vw}`);
      }
      for (const guardSel of ['.lp-hero-cta-row', '.lp-tf-pills', '.lp-radial-head', '.lp-stage-row', '.lp-balance-row']) {
        for (const target of document.querySelectorAll(guardSel)) {
          const tr = target.getBoundingClientRect();
          if (tr.width <= 1 || tr.height <= 1) continue;
          const ox = Math.min(br.right, tr.right) - Math.max(br.left, tr.left);
          const oy = Math.min(br.bottom, tr.bottom) - Math.max(br.top, tr.top);
          if (ox > 2 && oy > 2) {
            issues.push(`[${contextLabel}] hero-3d-badge-overlaps-${guardSel}(${Math.round(ox)}x${Math.round(oy)})`);
          }
        }
      }
    }
  }

  // FX Swap button alignment check (horizontal 3-col layout at >= 380px)
  if (vw >= 380) {
    for (const grid of document.querySelectorAll('.fx-pair-grid')) {
      const gst = getComputedStyle(grid);
      if (gst.display === 'none' || gst.visibility === 'hidden') continue;
      const gr = grid.getBoundingClientRect();
      if (gr.width <= 1 || gr.height <= 1) continue;
      const swap = grid.querySelector('.fx-swap-btn');
      const triggers = [...grid.querySelectorAll('.glass-select-trigger')];
      if (swap && triggers.length >= 2) {
        const sr = swap.getBoundingClientRect();
        const fr = triggers[0].getBoundingClientRect();
        const tr = triggers[1].getBoundingClientRect();
        if (Math.abs(sr.height - fr.height) > 2 || Math.abs(sr.bottom - fr.bottom) > 2) {
          issues.push(`[${contextLabel}] fx-swap-misaligned-from: swap(h=${sr.height.toFixed(1)},b=${sr.bottom.toFixed(1)}) vs from(h=${fr.height.toFixed(1)},b=${fr.bottom.toFixed(1)})`);
        }
        if (Math.abs(sr.height - tr.height) > 2 || Math.abs(sr.bottom - tr.bottom) > 2) {
          issues.push(`[${contextLabel}] fx-swap-misaligned-to: swap(h=${sr.height.toFixed(1)},b=${sr.bottom.toFixed(1)}) vs to(h=${tr.height.toFixed(1)},b=${tr.bottom.toFixed(1)})`);
        }
      }
    }
  }
  for (const sel of selectors) {
    for (const c of document.querySelectorAll(sel)) {
      const cst = getComputedStyle(c);
      if (cst.display === 'none' || cst.visibility === 'hidden' || parseFloat(cst.opacity) <= 0.01) continue;
      const cr = c.getBoundingClientRect();
      if (cr.width <= 0 || cr.height <= 0) continue;
      if (cr.right > vw + 2) {
        issues.push(`[${contextLabel}] container-past-vw: ${sel} right=${Math.round(cr.right)} > vw=${vw}`);
      }
      const kids = [...c.children].filter(el => {
        const st = getComputedStyle(el);
        const r = el.getBoundingClientRect();
        return st.display !== 'none' && st.visibility !== 'hidden'
          && st.position !== 'absolute' && st.position !== 'fixed'
          && parseFloat(st.opacity) > 0.01
          && r.width > 1 && r.height > 1;
      });
      for (let i = 0; i < kids.length; i++) {
        for (let j = i + 1; j < kids.length; j++) {
          const a = kids[i].getBoundingClientRect();
          const b = kids[j].getBoundingClientRect();
          const ox = Math.min(a.right, b.right) - Math.max(a.left, b.left);
          const oy = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
          if (ox > 2 && oy > 2) {
            issues.push(
              `[${contextLabel}] overlap(${Math.round(ox)}x${Math.round(oy)}) in ${sel}: ` +
              `[${kids[i].className || kids[i].tagName}] vs [${kids[j].className || kids[j].tagName}]`
            );
          }
        }
      }
    }
  }
  return issues;
}"""


def run() -> int:
    failures: list[tuple[str, list[str]]] = []
    with sync_playwright() as p:
        chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        opts = {"args": ["--no-sandbox"]}
        if chrome:
            opts["executable_path"] = chrome
        browser = p.chromium.launch(**opts)

        for surface in ("landing", "workspace"):
            for theme in ("light", "dark"):
                for label, w, h in VIEWPORTS:
                    ctx = browser.new_context(viewport={"width": w, "height": h})
                    page = ctx.new_page()
                    page.add_init_script(f'window.localStorage.setItem("bl-theme", "{theme}");')
                    page.goto(BASE_URL, wait_until="networkidle", timeout=30000)
                    page.wait_for_timeout(300)

                    if surface == "workspace":
                        # Enter Guest Demo via API or button
                        demo_btn = page.get_by_role("button", name="Try live demo").first
                        if demo_btn.count() > 0 and demo_btn.is_visible():
                            demo_btn.click()
                        page.get_by_role("heading", name="Monthly overview", exact=True).wait_for(
                            state="visible", timeout=20000
                        )
                        page.locator(".kpi-card.is-hero").wait_for(state="visible", timeout=20000)
                        page.wait_for_timeout(350)
                    else:
                        page.locator("#lp-hero-title").wait_for(state="visible", timeout=20000)
                        page.wait_for_timeout(250)

                    tag = f"{surface}-{theme}-{label}({w}x{h})"
                    issues = page.evaluate(OVERLAP_JS, tag)
                    if issues:
                        failures.append((tag, issues))
                        print(f"FAIL {tag}:")
                        for item in issues:
                            print("  -", item)
                    else:
                        print(f"OK {tag}")

                    if SHOTS_DIR and label in ("desktop-1440", "mobile-390"):
                        page.screenshot(path=str(SHOTS_DIR / f"{surface}-{theme}-{label}.png"), full_page=False)
                    ctx.close()

        browser.close()

    if failures:
        print(f"\nOVERLAP CHECK FAILED: {len(failures)} failing viewport/theme combos")
        return 1
    print("\nZERO_OVERLAPS_ALL_VIEWPORTS_LIGHT_AND_DARK")
    return 0


if __name__ == "__main__":
    raise SystemExit(run())

#!/usr/bin/env python3
"""Playwright checks for Budget Ledger: user flows, layout overlap at several viewports, both themes, screenshots.

Covers:
  A. Landing Page (`/` unauthenticated) in the light and dark themes:
     - Renders Landing Page (not dashboard)
     - All landing page artwork images load (`complete && naturalWidth > 0`)
     - 3 Hero multi-currency sample receipts (`EUR`, `GBP`, `GEL`) update live USD preview
     - Embedded `<FxConverter />` interactive test (0 raw `<select>`)
     - Theme toggle (`data-theme="dark"`), reload persistence in `localStorage("bl-theme")`, toggle back to light
     - No horizontal overflow and no sibling DOM overlaps across 6 viewports in both themes
  B. Guest Demo Flow:
     - Click "Try live demo" -> enters Demo Workspace (`Monthly overview`, `Demo Workspace` + `Guest` badge,
       `total_documents >= 100`, base currency `USD ($)`, multi-currency rows showing original + `≈ $...`,
       AnalyticsChart & Budgets in USD)
     - Topbar `USD · FX` popover opens cleanly without clipping in both themes
     - One live Copilot question (all-time fuel spend), the only model call this suite makes
     - Pinned `.chat-composer` when scrolled up in AI Copilot in Dark Mode (mocked `/api/ask`, no model calls)
  C. Sign Up (Empty Data) -> Multi-Currency Entries -> Log Out -> Log In -> Switch Back to Demo:
     - Sign up unique test account (`qa-user-<ts>@example.com`, `TestPass123!`)
     - Assert an empty workspace: 0 docs, 0 entries, `$0.00` totals, empty-account onboarding strip, zero demo leakage
     - Create 3 manual entries (`€100.00 EUR` expense, `£50.00 GBP` expense, `$200.00 USD` income) via UI drawer
       checking the `<GlassSelect />` currency picker and live USD preview
     - Assert exact converted USD totals in Overview: income `$200.00`, expenses `$171.50`, net cash flow `$28.50`
     - Log out -> return to Landing Page -> Sign in with same credentials -> assert persistence of all 3 entries & totals
     - Click "Try Demo" switcher -> assert 100+ populated Demo documents are back and untouched
  D. Full-window screenshots in SHOTS_DIR
  E. Cerebras token usage reported by /api/meta stays below 1,500,000
"""

from __future__ import annotations

import json
import re
import shutil
import sys
import tempfile
import time
from datetime import date
from pathlib import Path

import httpx
from playwright.sync_api import Browser, Page, Route, expect, sync_playwright

BASE_URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:3030"
DEFAULT_SHOTS_DIR = Path(tempfile.gettempdir()) / "budget-ledger-playwright-shots"
SHOTS_DIR = Path(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[2] else DEFAULT_SHOTS_DIR
TOKEN_BUDGET_CAP = 1_500_000

VIEWPORTS: list[tuple[str, int, int]] = [
    ("desktop-1440", 1440, 900),
    ("laptop-1280", 1280, 800),
    ("tablet-1024", 1024, 768),
    ("tablet-768", 768, 1024),
    ("mobile-390", 390, 844),
    ("mobile-320", 320, 680),
]

LANDING_IMAGES = [
    "/brand-logo.png",
    "/ai-copilot-icon.png",
    "/landing-moss-hero.png",
    "/landing-moss-light.png",
    "/landing-receipt-audit-dark.png",
    "/landing-receipt-audit-light.png",
    "/landing-currency-globe.png",
    "/landing-currency-globe-light.png",
]

BENTO_GLOBE_AUDIT_JS = """(expectedTheme) => {
  const frame = document.querySelector('.lp-bento-globe-frame');
  if (!frame) return { ok: false, reason: 'missing .lp-bento-globe-frame' };
  const imgs = [...frame.querySelectorAll('img')].map((img) => {
    const st = getComputedStyle(img);
    return {
      src: img.getAttribute('src') || '',
      className: img.className,
      display: st.display,
      visibility: st.visibility,
      opacity: parseFloat(st.opacity),
      complete: img.complete,
      naturalWidth: img.naturalWidth,
      naturalHeight: img.naturalHeight,
    };
  });
  const expectedSrc = expectedTheme === 'light'
    ? '/landing-currency-globe-light.png'
    : '/landing-currency-globe.png';
  const hiddenSrc = expectedTheme === 'light'
    ? '/landing-currency-globe.png'
    : '/landing-currency-globe-light.png';
  const visible = imgs.filter((i) => i.display !== 'none' && i.visibility !== 'hidden' && i.opacity > 0);
  const target = visible.find((i) => i.src === expectedSrc);
  const hidden = imgs.find((i) => i.src === hiddenSrc);
  const ok = Boolean(
    target && target.complete && target.naturalWidth > 0
    && hidden && hidden.display === 'none'
  );
  return { ok, expectedSrc, target, hidden, imgs };
}"""

DATEPICKER_CONTRAST_JS = """() => {
  const parseRgba = (raw) => {
    if (!raw) return null;
    const m = raw.match(/rgba?\\(\\s*([\\d.]+)[,\\s]+([\\d.]+)[,\\s]+([\\d.]+)(?:[,/\\s]+([\\d.]+))?\\s*\\)/i);
    if (m) {
      return [parseFloat(m[1]), parseFloat(m[2]), parseFloat(m[3]), m[4] === undefined ? 1 : parseFloat(m[4])];
    }
    const srgb = raw.match(/color\\(srgb\\s+([\\d.]+)\\s+([\\d.]+)\\s+([\\d.]+)(?:\\s*\\/\\s*([\\d.]+))?\\s*\\)/i);
    if (srgb) {
      return [
        parseFloat(srgb[1]) * 255,
        parseFloat(srgb[2]) * 255,
        parseFloat(srgb[3]) * 255,
        srgb[4] === undefined ? 1 : parseFloat(srgb[4]),
      ];
    }
    return null;
  };
  const composite = (fg, bg) => {
    const a = fg[3];
    return [
      fg[0] * a + bg[0] * (1 - a),
      fg[1] * a + bg[1] * (1 - a),
      fg[2] * a + bg[2] * (1 - a),
      1,
    ];
  };
  const effectiveBg = (el) => {
    const stack = [];
    let cur = el;
    while (cur && cur.nodeType === 1) {
      const c = parseRgba(getComputedStyle(cur).backgroundColor);
      if (c && c[3] > 0) stack.push(c);
      if (c && c[3] >= 0.999) break;
      cur = cur.parentElement;
    }
    let acc = [5, 6, 5, 1];
    for (let i = stack.length - 1; i >= 0; i--) {
      acc = composite(stack[i], acc);
    }
    return acc;
  };
  const relLum = ([r, g, b]) => {
    const lin = [r, g, b].map((v) => {
      const s = v / 255;
      return s <= 0.04045 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
    });
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2];
  };
  const cells = [...document.querySelectorAll(
    '.date-popover .date-month-cell.is-range-start, .date-popover .date-month-cell.is-range-end'
  )].filter((el) => {
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0 && getComputedStyle(el).display !== 'none';
  });
  return cells.map((cell) => {
    const st = getComputedStyle(cell);
    const bg = effectiveBg(cell);
    const fgRaw = parseRgba(st.color) || [0, 0, 0, 1];
    const fg = composite(fgRaw, bg);
    const l1 = relLum(fg);
    const l2 = relLum(bg);
    const ratio = (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
    return {
      text: (cell.innerText || '').trim(),
      className: cell.className,
      color: st.color,
      backgroundColor: st.backgroundColor,
      contrast: Math.round(ratio * 100) / 100,
    };
  });
}"""

AUTH_VISUAL_AUDIT_JS = """(expectedTheme) => {
  const panel = document.querySelector('.auth-visual-panel');
  if (!panel) return { ok: false, reason: 'missing .auth-visual-panel' };
  const imgs = [...panel.querySelectorAll('img.auth-visual-bg')].map((img) => {
    const st = getComputedStyle(img);
    return {
      src: img.getAttribute('src') || '',
      className: img.className,
      display: st.display,
      complete: img.complete,
      naturalWidth: img.naturalWidth,
      naturalHeight: img.naturalHeight,
    };
  });
  const expectedSrc = expectedTheme === 'dark' ? '/auth-visual-dark.png' : '/auth-visual-light.png';
  const hiddenSrc = expectedTheme === 'dark' ? '/auth-visual-light.png' : '/auth-visual-dark.png';
  const active = imgs.find((i) => i.src === expectedSrc);
  const hidden = imgs.find((i) => i.src === hiddenSrc);
  const ok = Boolean(
    active && active.display !== 'none' && active.complete && active.naturalWidth > 0 && active.naturalHeight > 0
    && hidden && hidden.display === 'none'
  );
  return { ok, expectedSrc, active, hidden, imgs };
}"""

HERO_3D_STAGE_AUDIT_JS = """() => {
  const vw = window.innerWidth;
  const scene = document.querySelector('.lp-hero-3d-scene');
  if (!scene) return { ok: false, issues: ['missing .lp-hero-3d-scene'] };
  const sceneSt = getComputedStyle(scene);
  const rig = scene.querySelector('.lp-hero-3d-rig');
  const rigSt = rig ? getComputedStyle(rig) : null;
  const issues = [];
  if (!sceneSt.perspective || sceneSt.perspective === 'none') {
    issues.push(`hero-3d-no-perspective: perspective=${sceneSt.perspective}`);
  }
  if (!rig || rigSt.transformStyle !== 'preserve-3d') {
    issues.push(`hero-3d-no-preserve-3d: transformStyle=${rigSt ? rigSt.transformStyle : 'missing'}`);
  }
  const badgeEls = [...scene.querySelectorAll('.lp-float-badge')];
  const badges = badgeEls.map((el) => {
    const st = getComputedStyle(el);
    const r = el.getBoundingClientRect();
    return {
      className: el.className,
      text: (el.innerText || '').trim(),
      visible: st.display !== 'none' && st.visibility !== 'hidden' && r.width > 1 && r.height > 1,
      rect: {
        left: Math.round(r.left * 10) / 10,
        top: Math.round(r.top * 10) / 10,
        right: Math.round(r.right * 10) / 10,
        bottom: Math.round(r.bottom * 10) / 10,
      },
      inViewportX: r.left >= -1 && r.right <= vw + 1,
    };
  });
  if (badges.length < 2) {
    issues.push(`hero-3d-badges-count: expected >=2, got ${badges.length}`);
  }
  for (const b of badges) {
    if (!b.visible) issues.push(`hero-3d-badge-hidden: ${b.className}`);
    if (!b.inViewportX) issues.push(`hero-3d-badge-outside-vw: ${b.className} rect=${JSON.stringify(b.rect)} vw=${vw}`);
  }
  for (let i = 0; i < badgeEls.length; i++) {
    for (let j = i + 1; j < badgeEls.length; j++) {
      const a = badgeEls[i].getBoundingClientRect();
      const b = badgeEls[j].getBoundingClientRect();
      const ox = Math.min(a.right, b.right) - Math.max(a.left, b.left);
      const oy = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
      if (ox > 2 && oy > 2) {
        issues.push(`hero-3d-badges-overlap(${Math.round(ox)}x${Math.round(oy)})`);
      }
    }
  }
  for (const bEl of badgeEls) {
    const br = bEl.getBoundingClientRect();
    for (const sel of ['.lp-hero-cta-row', '.lp-tf-pills', '.lp-radial-head', '.lp-stage-row', '.lp-balance-row']) {
      for (const target of document.querySelectorAll(sel)) {
        const tr = target.getBoundingClientRect();
        if (tr.width <= 1 || tr.height <= 1) continue;
        const ox = Math.min(br.right, tr.right) - Math.max(br.left, tr.left);
        const oy = Math.min(br.bottom, tr.bottom) - Math.max(br.top, tr.top);
        if (ox > 2 && oy > 2) {
          issues.push(`hero-3d-badge-overlaps-${sel}(${Math.round(ox)}x${Math.round(oy)})`);
        }
      }
    }
  }
  return {
    ok: issues.length === 0,
    perspective: sceneSt.perspective,
    transformStyle: rigSt ? rigSt.transformStyle : null,
    badges,
    issues,
  };
}"""

FX_SWAP_ALIGN_JS = """(rootSel) => {
  const grids = [...document.querySelectorAll(rootSel || '.fx-pair-grid')].filter((g) => {
    const st = getComputedStyle(g);
    const r = g.getBoundingClientRect();
    return st.display !== 'none' && st.visibility !== 'hidden' && r.width > 1 && r.height > 1;
  });
  return grids.map((grid) => {
    const swap = grid.querySelector('.fx-swap-btn');
    const triggers = [...grid.querySelectorAll('.glass-select-trigger')];
    if (!swap || triggers.length < 2) {
      return { ok: false, reason: 'missing swap or triggers', triggerCount: triggers.length };
    }
    const sr = swap.getBoundingClientRect();
    const fr = triggers[0].getBoundingClientRect();
    const tr = triggers[1].getBoundingClientRect();
    const heightDiff = Math.abs(sr.height - fr.height);
    const bottomDiff = Math.abs(sr.bottom - fr.bottom);
    const toHeightDiff = Math.abs(sr.height - tr.height);
    const toBottomDiff = Math.abs(sr.bottom - tr.bottom);
    return {
      ok: heightDiff <= 2 && bottomDiff <= 2 && toHeightDiff <= 2 && toBottomDiff <= 2,
      swapH: Math.round(sr.height * 10) / 10,
      swapW: Math.round(sr.width * 10) / 10,
      swapBottom: Math.round(sr.bottom * 10) / 10,
      fromH: Math.round(fr.height * 10) / 10,
      fromBottom: Math.round(fr.bottom * 10) / 10,
      toH: Math.round(tr.height * 10) / 10,
      toBottom: Math.round(tr.bottom * 10) / 10,
      heightDiff: Math.round(heightDiff * 100) / 100,
      bottomDiff: Math.round(bottomDiff * 100) / 100,
      toHeightDiff: Math.round(toHeightDiff * 100) / 100,
      toBottomDiff: Math.round(toBottomDiff * 100) / 100,
    };
  });
}"""

CHAT_BUBBLE_RADIUS_JS = """() => {
  const bubbles = [...document.querySelectorAll('.chat-bubble.is-assistant')].filter((el) => {
    const st = getComputedStyle(el);
    const r = el.getBoundingClientRect();
    return st.display !== 'none' && st.visibility !== 'hidden' && r.width > 1 && r.height > 1;
  });
  return bubbles.map((el, idx) => {
    const st = getComputedStyle(el);
    const tl = parseFloat(st.borderTopLeftRadius) || 0;
    const tr = parseFloat(st.borderTopRightRadius) || 0;
    const br = parseFloat(st.borderBottomRightRadius) || 0;
    const bl = parseFloat(st.borderBottomLeftRadius) || 0;
    return {
      idx,
      className: el.className,
      tl, tr, br, bl,
      ok: tl >= 14 && tr >= 14 && br >= 14 && bl >= 14,
    };
  });
}"""

MOBILE_CHROME_AUDIT_JS = """() => {
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const issues = [];
  const cmdbar = document.querySelector('.cmdbar');
  let cmdbarHeight = null;
  if (!cmdbar) {
    issues.push('mobile-cmdbar-missing');
  } else {
    const cr = cmdbar.getBoundingClientRect();
    cmdbarHeight = Math.round(cr.height * 10) / 10;
    if (cr.height > 76) {
      issues.push(`mobile-cmdbar-too-tall: height=${cmdbarHeight}px > 76px`);
    }
    if (cr.right > vw + 1) {
      issues.push(`mobile-cmdbar-overflow-right: right=${Math.round(cr.right)} > vw=${vw}`);
    }
  }
  const dock = document.querySelector('.mobile-strip');
  let dockSummary = null;
  if (!dock) {
    issues.push('mobile-dock-missing');
  } else {
    const dst = getComputedStyle(dock);
    const dr = dock.getBoundingClientRect();
    const visible = dst.display !== 'none' && dst.visibility !== 'hidden' && dr.width > 1 && dr.height > 1;
    const tabs = [...dock.querySelectorAll('button.mobile-tab')].filter((b) => {
      const bst = getComputedStyle(b);
      const br = b.getBoundingClientRect();
      return bst.display !== 'none' && bst.visibility !== 'hidden' && br.width > 1 && br.height > 1;
    });
    dockSummary = {
      visible,
      width: Math.round(dr.width * 10) / 10,
      height: Math.round(dr.height * 10) / 10,
      left: Math.round(dr.left * 10) / 10,
      right: Math.round(dr.right * 10) / 10,
      bottom: Math.round(dr.bottom * 10) / 10,
      tabCount: tabs.length,
    };
    if (!visible) {
      issues.push('mobile-dock-not-visible');
    } else {
      if (dr.left < -1 || dr.right > vw + 1 || dr.top < 0 || dr.bottom > vh + 1) {
        issues.push(`mobile-dock-outside-viewport: rect=(${dockSummary.left},${Math.round(dr.top)},${dockSummary.right},${dockSummary.bottom}) vw=${vw} vh=${vh}`);
      }
      if (tabs.length !== 5) {
        issues.push(`mobile-dock-tab-count: expected 5, got ${tabs.length}`);
      }
      tabs.forEach((btn, idx) => {
        const br = btn.getBoundingClientRect();
        if (br.left < dr.left - 1 || br.right > dr.right + 1 || br.top < dr.top - 1 || br.bottom > dr.bottom + 1) {
          issues.push(`mobile-dock-tab-outside-dock: tab[${idx}]="${btn.getAttribute('aria-label')}"`);
        }
        if (br.left < -1 || br.right > vw + 1 || br.bottom > vh + 1) {
          issues.push(`mobile-dock-tab-outside-vw: tab[${idx}]="${btn.getAttribute('aria-label')}"`);
        }
        const lbl = btn.querySelector('.mobile-tab-label');
        if (lbl) {
          const lst = getComputedStyle(lbl);
          if (lst.display !== 'none' && lst.visibility !== 'hidden') {
            const lr = lbl.getBoundingClientRect();
            if (lbl.scrollWidth > lbl.clientWidth + 1 || lr.right > br.right + 1 || lr.left < br.left - 1) {
              issues.push(`mobile-dock-label-clipped: tab[${idx}]="${lbl.innerText.trim()}" scroll=${lbl.scrollWidth}/${lbl.clientWidth}`);
            }
          }
        }
        if (btn.scrollWidth > btn.clientWidth + 1) {
          issues.push(`mobile-dock-btn-overflow: tab[${idx}]="${btn.getAttribute('aria-label')}" scroll=${btn.scrollWidth}/${btn.clientWidth}`);
        }
      });
      for (let i = 0; i < tabs.length; i++) {
        for (let j = i + 1; j < tabs.length; j++) {
          const a = tabs[i].getBoundingClientRect();
          const b = tabs[j].getBoundingClientRect();
          const ox = Math.min(a.right, b.right) - Math.max(a.left, b.left);
          const oy = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
          if (ox > 1 && oy > 1) {
            issues.push(`mobile-dock-tab-overlap(${Math.round(ox)}x${Math.round(oy)}): tab[${i}] vs tab[${j}]`);
          }
        }
      }
    }
  }
  return { ok: issues.length === 0, cmdbarHeight, dock: dockSummary, issues };
}"""

AUDIT_DOM_JS = """(contextLabel) => {
  const issues = [];
  const vw = window.innerWidth;
  const vh = window.innerHeight;

  // 1. Horizontal overflow
  const sw = document.documentElement.scrollWidth;
  if (sw > vw + 1) {
    issues.push(`[${contextLabel}] horizontal-overflow: scrollWidth=${sw} > innerWidth=${vw}`);
  }

  // 2. No raw <select> elements anywhere in the DOM
  const rawSelects = document.querySelectorAll('select');
  if (rawSelects.length > 0) {
    issues.push(`[${contextLabel}] raw-select-present: found ${rawSelects.length} native <select> element(s)`);
  }

  // 3. Unstyled native button/control detection
  const defaultBgs = new Set(['rgb(239, 239, 239)', 'rgb(240, 240, 240)', 'rgb(221, 221, 221)']);
  const buttons = document.querySelectorAll('button, input[type="button"], input[type="submit"]');
  for (const btn of buttons) {
    const st = getComputedStyle(btn);
    if (st.display === 'none' || st.visibility === 'hidden' || parseFloat(st.opacity) === 0) continue;
    const rect = btn.getBoundingClientRect();
    if (rect.width < 2 || rect.height < 2) continue;
    if (rect.right < 0 || rect.left > vw * 2) continue;

    const label = (btn.innerText || btn.getAttribute('aria-label') || btn.className || 'button').trim().slice(0, 48);
    const cls = btn.className || '(no-class)';
    const borderStyles = [st.borderTopStyle, st.borderRightStyle, st.borderBottomStyle, st.borderLeftStyle];
    const hasOutset = borderStyles.some(s => s === 'outset' || s === 'inset');
    const isDefaultBg = defaultBgs.has(st.backgroundColor);

    if (hasOutset) {
      issues.push(`[${contextLabel}] unstyled-button(outset-border): "${label}" class="${cls}"`);
    } else if (isDefaultBg && st.appearance !== 'none') {
      issues.push(`[${contextLabel}] unstyled-button(default-grey-bg): "${label}" class="${cls}" bg=${st.backgroundColor}`);
    }
  }

  // 4. Popover / GlassSelect menu / Tooltip / Dialog off-screen clipping check
  const popovers = document.querySelectorAll('.date-popover, .fx-popover, .glass-select-menu, .chart-glass-tooltip, .auth-dialog');
  for (const pop of popovers) {
    const st = getComputedStyle(pop);
    if (st.display === 'none' || st.visibility === 'hidden' || parseFloat(st.opacity) === 0) continue;
    const r = pop.getBoundingClientRect();
    if (r.width <= 1 || r.height <= 1) continue;
    if (r.left < -2) {
      issues.push(`[${contextLabel}] popover-clipped-left: ${pop.className} left=${Math.round(r.left)}`);
    }
    if (r.right > vw + 2) {
      issues.push(`[${contextLabel}] popover-clipped-right: ${pop.className} right=${Math.round(r.right)} > vw=${vw}`);
    }
    if (r.top < -2) {
      issues.push(`[${contextLabel}] popover-clipped-top: ${pop.className} top=${Math.round(r.top)}`);
    }
    if ((pop.classList.contains('fx-popover') || pop.classList.contains('glass-select-menu')) && r.bottom > vh + 2) {
      issues.push(`[${contextLabel}] popover-clipped-bottom: ${pop.className} bottom=${Math.round(r.bottom)} > vh=${vh}`);
    }
  }

  // 5. DOM sibling overlap check across Landing + Workspace layout containers
  const containers = [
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
    '.app-frame', '.cmdbar-inner', '.cmdbar-left', '.cmdbar-right',
    '.cmdbar-title-row', '.cmdbar-desktop-controls', '.mobile-period-strip',
    '.mobile-account-strip', '.mobile-account-actions',
    '.mobile-strip', '.kpi-deck', '.overview-bottom-row', '.card-head',
    '.analytics-card-head', '.analytics-head-controls', '.analytics-insights-strip',
    '.analytics-categories-panel', '.analytics-split-grid', '.analytics-legend',
    '.toolbar', '.toolbar-right', '.entries-table tr', '.recent-row', '.doc-row',
    '.budget-row-top', '.copilot-head', '.chat-studio-grid', '.chat-composer',
    '.drawer-head', '.drawer-tabs', '.drawer-foot', '.drawer-quick-bar', '.cat-chip-strip'
  ];
  for (const sel of containers) {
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

  // 6. Check FX converter triggers never overflow into .fx-swap-btn
  for (const grid of document.querySelectorAll('.fx-pair-grid')) {
    const swap = grid.querySelector('.fx-swap-btn');
    if (!swap) continue;
    const sr = swap.getBoundingClientRect();
    if (sr.width <= 1 || sr.height <= 1) continue;
    for (const trig of grid.querySelectorAll('.glass-select-trigger')) {
      const tr = trig.getBoundingClientRect();
      if (tr.width <= 1 || tr.height <= 1) continue;
      const ox = Math.min(tr.right, sr.right) - Math.max(tr.left, sr.left);
      const oy = Math.min(tr.bottom, sr.bottom) - Math.max(tr.top, sr.top);
      if (ox > 2 && oy > 2) {
        issues.push(`[${contextLabel}] fx-select-overlaps-swap(${Math.round(ox)}x${Math.round(oy)}): trigger.right=${Math.round(tr.right)} vs swap.left=${Math.round(sr.left)}`);
      }
    }
  }

  return issues;
}"""

IMG_AUDIT_JS = """() => [...document.querySelectorAll('img')].map(i => ({
  src: i.getAttribute('src'),
  complete: i.complete,
  w: i.naturalWidth,
  h: i.naturalHeight,
}))"""

PIN_AUDIT_JS = """() => {
  const vh = window.innerHeight, vw = window.innerWidth;
  const pick = (sel) => [...document.querySelectorAll(sel)].find((e) => {
    const r = e.getBoundingClientRect();
    return r.width > 0 && r.height > 0 && getComputedStyle(e).visibility !== 'hidden';
  });
  const out = {};
  const feed = pick('.chat-feed');
  out.feed = feed ? { sh: feed.scrollHeight, ch: feed.clientHeight, st: Math.round(feed.scrollTop),
    overflowY: getComputedStyle(feed).overflowY } : null;
  out.scrollY = Math.round(window.scrollY);
  const targets = { composer: '.chat-composer', input: '#question', ask: '.chat-composer button[type=submit]' };
  for (const [k, sel] of Object.entries(targets)) {
    const el = pick(sel);
    if (!el) { out[k] = null; continue; }
    const r = el.getBoundingClientRect();
    const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    out[k] = {
      top: Math.round(r.top), bottom: Math.round(r.bottom), left: Math.round(r.left), right: Math.round(r.right),
      inView: r.top >= 0 && r.bottom <= vh && r.left >= 0 && r.right <= vw,
      unobstructed: !!hit && (el === hit || el.contains(hit)),
    };
  }
  out.vh = vh;
  return out;
}"""

LONG_ANSWER = (
    "Here is a deliberately long mocked reply used to overflow the AI Copilot feed in Dark Mode "
    "so we can verify the pinned composer remains visible and unobstructed while scrolled to the top. "
    "It covers groceries, cloud infrastructure, travel rail passes, and multi-currency USD reconciliation."
)


def launch_browser(p) -> Browser:
    chrome = (
        shutil.which("google-chrome")
        or shutil.which("chromium")
        or shutil.which("chromium-browser")
    )
    opts: dict = {"args": ["--no-sandbox"]}
    if chrome:
        opts["executable_path"] = chrome
    return p.chromium.launch(**opts)


class QAReporter:
    def __init__(self) -> None:
        self.passed: list[str] = []
        self.failed: list[str] = []
        self.screenshots: list[tuple[Path, str]] = []

    def ok(self, msg: str) -> None:
        self.passed.append(msg)
        print(f"  [PASS] {msg}")

    def fail(self, msg: str) -> None:
        self.failed.append(msg)
        print(f"  [FAIL] {msg}")

    def check_dom(self, page: Page, label: str) -> bool:
        issues: list[str] = page.evaluate(AUDIT_DOM_JS, label)
        if issues:
            for item in issues:
                self.fail(item)
            return False
        self.ok(f"DOM audit clean ({label})")
        return True

    def shot(self, page: Page, filename: str, caption: str, full_page: bool = False) -> Path:
        SHOTS_DIR.mkdir(parents=True, exist_ok=True)
        path = SHOTS_DIR / filename
        page.screenshot(path=str(path), full_page=full_page)
        self.screenshots.append((path, caption))
        print(f"  [SHOT] {path} | {caption}")
        return path


def attach_error_listeners(page: Page) -> list[str]:
    errors: list[str] = []
    page.on("console", lambda msg: errors.append(f"console.{msg.type}: {msg.text}") if msg.type == "error" else None)
    page.on("pageerror", lambda exc: errors.append(f"pageerror: {exc}"))
    return errors


def wait_for_dashboard_ready(page: Page) -> None:
    expect(page.get_by_role("heading", name="Monthly overview", exact=True)).to_be_visible(timeout=20_000)
    page.locator(".kpi-card.is-hero").wait_for(state="visible", timeout=20_000)
    page.wait_for_timeout(350)


def go_view(page: Page, label: str, heading: str) -> None:
    page.locator(
        f'.side-nav-item:visible:has-text("{label}"), '
        f'.mobile-tab:visible[aria-label="{label}"], '
        f'.mobile-tab:visible:has-text("{label}")'
    ).first.click()
    expect(page.locator("#overview-heading")).to_have_text(heading, timeout=10_000)
    page.wait_for_timeout(300)


def choose_month(page: Page, month: str) -> None:
    """Select one month (YYYY-MM) through the visible period picker."""
    year, month_number = (int(part) for part in month.split("-"))
    label = date(year, month_number, 1).strftime("%B %Y")
    page.locator(".month-trigger-btn").first.click()
    picker = page.get_by_role("dialog", name="Select date or month range")
    title = picker.locator(".date-months-panel .date-grid-title")
    while (shown := int(title.inner_text())) != year:
        picker.get_by_role("button", name="Previous year" if shown > year else "Next year").click()
    # Scoped to the grid: the recorded-month chips above it share the same names.
    picker.locator(".date-months-grid").get_by_role("button", name=re.compile("^" + re.escape(label))).click()
    picker.get_by_role("button", name="Apply single month", exact=True).click()
    expect(picker).to_be_hidden()


def set_theme_via_toggle(page: Page, target: str) -> None:
    current = page.evaluate("() => document.documentElement.dataset.theme || 'light'")
    if current != target:
        toggle = page.locator("button.bl-theme-toggle:visible").first
        expect(toggle).to_be_visible(timeout=5_000)
        toggle.click()
        page.wait_for_timeout(200)


def check_section_a_landing_page(browser: Browser, rep: QAReporter) -> None:
    print("\n=== A. Landing Page (Unauthenticated) in Dark (Default) & Light Mode ===")
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    page = ctx.new_page()
    errors = attach_error_listeners(page)
    page.goto(BASE_URL, wait_until="networkidle", timeout=30_000)
    expect(page.locator("#lp-hero-title")).to_be_visible(timeout=15_000)
    if page.locator("#overview-heading").count() == 0:
        rep.ok("Unauthenticated `/` renders Landing Page (not dashboard)")
    else:
        rep.fail("Unauthenticated `/` unexpectedly rendered dashboard instead of Landing Page")

    # Verify default theme is "dark" on fresh browser context (localStorage empty)
    default_theme = page.evaluate("() => document.documentElement.dataset.theme || ''")
    if default_theme == "dark":
        rep.ok("Fresh context defaults to the dark theme (data-theme='dark')")
    else:
        rep.fail(f"Expected default theme 'dark' on fresh context, got {default_theme!r}")

    # Verify all landing page images loaded with complete && naturalWidth > 0 in Dark Mode
    imgs_dark = page.evaluate(IMG_AUDIT_JS)
    broken_dark = [i for i in imgs_dark if not (i["complete"] and i["w"] > 0)]
    if broken_dark:
        rep.fail(f"Landing page (Dark) has broken <img> tags: {broken_dark}")
    else:
        rep.ok(f"Landing page (Dark) has 0 broken <img> tags out of {len(imgs_dark)}")

    loaded_srcs = {i["src"]: i["w"] for i in imgs_dark if i["complete"] and i["w"] > 0}
    for required_src in LANDING_IMAGES:
        if required_src in loaded_srcs:
            rep.ok(f"Landing artwork loaded: {required_src} (naturalWidth={loaded_srcs[required_src]})")
        else:
            rep.fail(f"Landing artwork missing or unloaded on Landing Page: {required_src}")

    # Chapter 1: Hero Day/Week/Month/Year pills + clickable 3-currency receipt rows (EUR, GBP, GEL)
    tf_checks = [
        ("Day", "$12,847.42"),
        ("Week", "$14,192.15"),
        ("Year", "$94,610.80"),
        ("Month", "$12,847.42"),
    ]
    for label, expected_bal in tf_checks:
        page.locator(".lp-tf-pill", has_text=label).first.click()
        page.wait_for_timeout(120)
        bal = page.locator(".lp-balance-figure").inner_text().strip()
        if expected_bal in bal:
            rep.ok(f"Hero timeframe pill '{label}' updated balance -> '{bal}'")
        else:
            rep.fail(f"Hero timeframe pill '{label}' expected '{expected_bal}', got '{bal}'")

    for code in ("EUR", "GBP", "GEL"):
        page.locator(".lp-stage-row", has_text=code).first.click()
        page.wait_for_timeout(120)
        focus_txt = page.locator(".lp-radial-focus").inner_text().strip()
        if f"{code} selected" in focus_txt:
            rep.ok(f"Hero receipt row {code} updated radial focus -> '{focus_txt}'")
        else:
            rep.fail(f"Hero receipt row {code} expected '{code} selected', got '{focus_txt}'")
    page.locator(".lp-stage-row", has_text="EUR").first.click()
    page.wait_for_timeout(120)

    # Verify Bento Tile 3 loads dark currency globe in Dark Mode
    page.locator(".lp-bento-globe-frame").scroll_into_view_if_needed()
    page.wait_for_timeout(150)
    globe_dark = page.evaluate(BENTO_GLOBE_AUDIT_JS, "dark")
    if globe_dark.get("ok"):
        tgt = globe_dark["target"]
        rep.ok(
            f"Dark Mode Landing Bento Tile 3 loads {tgt['src']} "
            f"(complete={tgt['complete']}, naturalWidth={tgt['naturalWidth']}, light hidden)"
        )
    else:
        rep.fail(f"Dark Mode Landing Bento Tile 3 globe check failed: {globe_dark}")

    # Verify fresh /ai-copilot-icon.png loads cleanly on Landing Page
    copilot_imgs = [i for i in imgs_dark if i["src"] == "/ai-copilot-icon.png" and i["complete"] and i["w"] > 0]
    if copilot_imgs:
        rep.ok(f"Fresh /ai-copilot-icon.png loaded cleanly on Landing Page (naturalWidth={copilot_imgs[0]['w']})")
    else:
        rep.fail("Fresh /ai-copilot-icon.png failed to load on Landing Page")

    # Verify 3D Layered Hero Stage (perspective + elevated depth badges, 0 overlaps on 1440x900)
    page.evaluate("window.scrollTo(0, 0)")
    page.wait_for_timeout(150)
    hero3d_dark = page.evaluate(HERO_3D_STAGE_AUDIT_JS)
    if hero3d_dark.get("ok"):
        rep.ok(
            f"Dark Mode 3D Layered Hero Stage clean: perspective={hero3d_dark['perspective']}, "
            f"transformStyle={hero3d_dark['transformStyle']}, badges={len(hero3d_dark['badges'])}"
        )
    else:
        rep.fail(f"Dark Mode 3D Layered Hero Stage check failed: {hero3d_dark}")

    rep.check_dom(page, "landing-dark-1440")
    rep.shot(page, "landing-dark-hero-3d-1440.png", "Landing page 3D hero, dark theme (1440x900)", full_page=False)
    rep.shot(page, "landing-dark-full-1440.png", "Landing Page all 6 chapters in the dark theme (1440px full-page)", full_page=True)

    # Chapter 2: #pipeline 4 step plates
    pipeline_steps = page.locator("#pipeline .lp-pipeline-step")
    if pipeline_steps.count() == 4:
        rep.ok("Chapter 2 #pipeline renders all 4 step plates (Ingest, Extract, Convert, Reconcile)")
    else:
        rep.fail(f"Chapter 2 #pipeline expected 4 step plates, found {pipeline_steps.count()}")

    # Chapter 3: 4-column architectural bento
    bento_cells = page.locator(".lp-bento-grid .lp-bento-cell")
    if bento_cells.count() == 4:
        rep.ok("Chapter 3 4-column architectural bento renders 4 cells")
    else:
        rep.fail(f"Chapter 3 bento expected 4 cells, found {bento_cells.count()}")

    # Chapter 4: #copilot Switchboard confirmation + titanium card verification stages
    copilot_sec = page.locator("#copilot")
    copilot_sec.scroll_into_view_if_needed()
    page.wait_for_timeout(150)
    copilot_sec.get_by_role("button", name="Confirm & Save").click()
    page.wait_for_timeout(120)
    sw_status = copilot_sec.locator(".lp-switch-status").inner_text().strip()
    if "Saved to ledger" in sw_status:
        rep.ok("Chapter 4 #copilot Switchboard Confirm & Save -> 'Saved to ledger'")
    else:
        rep.fail(f"Chapter 4 Switchboard expected 'Saved to ledger', got '{sw_status}'")
    copilot_sec.get_by_role("button", name="Reset preview").click()
    page.wait_for_timeout(120)

    stages = copilot_sec.locator(".lp-check-item")
    if stages.count() == 4:
        stages.nth(0).click()
        page.wait_for_timeout(100)
        detail0 = copilot_sec.locator(".lp-artifact-detail").inner_text().strip()
        if "SHA-256" in detail0:
            rep.ok("Chapter 4 #copilot titanium card 4 verification stages interactive")
        else:
            rep.fail(f"Chapter 4 verification stage 0 detail unexpected: '{detail0}'")
    else:
        rep.fail(f"Chapter 4 expected 4 verification stages, found {stages.count()}")

    # Chapter 5: #multi-currency receipt tabs + interactive <FxConverter /> (0 raw <select>)
    fx_section = page.locator("#multi-currency .fx-converter")
    fx_section.scroll_into_view_if_needed()
    page.wait_for_timeout(200)
    expected_samples = [
        ("EUR", "$453.60 USD"),
        ("GBP", "$234.95 USD"),
        ("GEL", "$114.70 USD"),
    ]
    for code, expected_usd in expected_samples:
        page.locator("#multi-currency .lp-receipt-tab", has_text=code).first.click()
        page.wait_for_timeout(120)
        conv_text = page.locator("#multi-currency .lp-conv-val.is-accent").inner_text().strip()
        if expected_usd in conv_text:
            rep.ok(f"Chapter 5 sample receipt {code} updated USD total -> '{conv_text}'")
        else:
            rep.fail(f"Chapter 5 sample receipt {code} expected '{expected_usd}', got '{conv_text}'")

    if page.locator("select").count() == 0:
        rep.ok("Landing Page embedded <FxConverter /> has 0 raw <select> elements")
    else:
        rep.fail(f"Found {page.locator('select').count()} raw <select> elements on Landing Page")

    # Assert Landing FX swap button alignment (heightDiff <= 2, bottomDiff <= 2)
    landing_fx_align_dark = page.evaluate(FX_SWAP_ALIGN_JS, "#multi-currency .fx-pair-grid")
    if landing_fx_align_dark and all(r.get("ok") for r in landing_fx_align_dark):
        r0 = landing_fx_align_dark[0]
        rep.ok(
            f"Landing FX swap button aligned (Dark): swap={r0['swapW']}x{r0['swapH']}px, "
            f"fromH={r0['fromH']}px, heightDiff={r0['heightDiff']}px, bottomDiff={r0['bottomDiff']}px"
        )
    else:
        rep.fail(f"Landing FX swap button alignment failed (Dark): {landing_fx_align_dark}")

    fx_section.locator(".fx-quick-chip", has_text="GBP").click()
    fx_section.locator(".fx-amount-input").fill("100")
    page.wait_for_timeout(150)
    fig_gbp = fx_section.locator(".fx-result-figure").inner_text().strip()
    if "$127.00" in fig_gbp:
        rep.ok(f"Landing <FxConverter /> GBP 100 -> '{fig_gbp}'")
    else:
        rep.fail(f"Landing <FxConverter /> GBP 100 expected '$127.00', got '{fig_gbp}'")

    fx_section.get_by_role("combobox", name="From currency").click()
    fx_menu = fx_section.locator(".glass-select-menu").first
    expect(fx_menu).to_be_visible(timeout=5_000)
    rep.check_dom(page, "landing-fx-glass-select-open")
    fx_menu.locator(".glass-select-option", has_text="GEL").first.click()
    page.wait_for_timeout(150)
    fig_gel = fx_section.locator(".fx-result-figure").inner_text().strip()
    if "$37.00" in fig_gel:
        rep.ok(f"Landing <FxConverter /> GlassSelect GEL 100 -> '{fig_gel}'")
    else:
        rep.fail(f"Landing <FxConverter /> GEL 100 expected '$37.00', got '{fig_gel}'")

    # Chapter 6: #workspaces Guest Demo vs Personal Account
    ws_sec = page.locator("#workspaces")
    ws_text = ws_sec.inner_text()
    if "Guest Demo Workspace" in ws_text and "Personal Account" in ws_text:
        rep.ok("Chapter 6 #workspaces renders Guest Demo Workspace vs Personal Account")
    else:
        rep.fail("Chapter 6 #workspaces missing expected workspace comparison panes")

    # Scroll back to top, open Sign Up frosted modal in Dark Mode, verify /auth-visual-dark.png & capture auth-dark-1440.png
    page.evaluate("window.scrollTo(0, 0)")
    page.wait_for_timeout(150)
    page.locator(".lp-hero-cta-row .lp-btn-secondary").click()
    auth_dialog = page.locator(".auth-dialog")
    expect(auth_dialog).to_be_visible(timeout=5_000)
    page.wait_for_timeout(300)
    auth_vis_dark = page.evaluate(AUTH_VISUAL_AUDIT_JS, "dark")
    if auth_vis_dark.get("ok"):
        act = auth_vis_dark["active"]
        rep.ok(
            f"Auth Modal Dark artwork loaded: {act['src']} "
            f"(complete={act['complete']}, {act['naturalWidth']}x{act['naturalHeight']}, light hidden)"
        )
    else:
        rep.fail(f"Auth Modal Dark artwork check failed: {auth_vis_dark}")
    rep.check_dom(page, "auth-signup-modal-dark-1440")
    rep.shot(page, "auth-dark-1440.png", "Sign Up vertical artwork modal in the dark theme (1440px)", full_page=False)
    page.keyboard.press("Escape")
    expect(auth_dialog).to_have_count(0, timeout=5_000)

    # Toggle to Light Mode, assert localStorage persistence across reload, check images & capture Light shots
    set_theme_via_toggle(page, "light")
    theme_attr = page.evaluate("() => document.documentElement.dataset.theme")
    stored_theme = page.evaluate("() => window.localStorage.getItem('bl-theme')")
    if theme_attr == "light" and stored_theme == "light":
        rep.ok("Landing theme toggle switched cleanly to Light mode (data-theme='light', localStorage='light')")
    else:
        rep.fail(f"Light toggle mismatch: attr={theme_attr!r}, localStorage={stored_theme!r}")

    page.reload(wait_until="networkidle", timeout=30_000)
    expect(page.locator("#lp-hero-title")).to_be_visible(timeout=15_000)
    page.wait_for_timeout(250)
    theme_after_reload = page.evaluate("() => document.documentElement.dataset.theme")
    stored_after_reload = page.evaluate("() => window.localStorage.getItem('bl-theme')")
    if theme_after_reload == "light" and stored_after_reload == "light":
        rep.ok("Light mode persisted cleanly across full page reload")
    else:
        rep.fail(f"Light mode did not persist across reload: attr={theme_after_reload!r}, stored={stored_after_reload!r}")

    imgs_light = page.evaluate(IMG_AUDIT_JS)
    broken_light = [i for i in imgs_light if not (i["complete"] and i["w"] > 0)]
    if broken_light:
        rep.fail(f"Landing page (Light) has broken <img> tags: {broken_light}")
    else:
        rep.ok(f"Landing page (Light) has 0 broken <img> tags out of {len(imgs_light)}")

    # Verify Bento Tile 3 loads light currency globe in Light Mode
    page.locator(".lp-bento-globe-frame").scroll_into_view_if_needed()
    page.wait_for_timeout(150)
    globe_light = page.evaluate(BENTO_GLOBE_AUDIT_JS, "light")
    if globe_light.get("ok"):
        tgt = globe_light["target"]
        rep.ok(
            f"Light Mode Landing Bento Tile 3 loads {tgt['src']} "
            f"(complete={tgt['complete']}, naturalWidth={tgt['naturalWidth']}, dark hidden)"
        )
    else:
        rep.fail(f"Light Mode Landing Bento Tile 3 globe check failed: {globe_light}")

    # Check Landing FX swap button alignment in Light Mode too
    page.locator("#multi-currency .fx-converter").scroll_into_view_if_needed()
    page.wait_for_timeout(150)
    landing_fx_align_light = page.evaluate(FX_SWAP_ALIGN_JS, "#multi-currency .fx-pair-grid")
    if landing_fx_align_light and all(r.get("ok") for r in landing_fx_align_light):
        r0 = landing_fx_align_light[0]
        rep.ok(
            f"Landing FX swap button aligned (Light): swap={r0['swapW']}x{r0['swapH']}px, "
            f"fromH={r0['fromH']}px, heightDiff={r0['heightDiff']}px, bottomDiff={r0['bottomDiff']}px"
        )
    else:
        rep.fail(f"Landing FX swap button alignment failed (Light): {landing_fx_align_light}")

    page.evaluate("window.scrollTo(0, 0)")
    page.wait_for_timeout(150)
    hero3d_light = page.evaluate(HERO_3D_STAGE_AUDIT_JS)
    if hero3d_light.get("ok"):
        rep.ok(
            f"Light Mode 3D Layered Hero Stage clean: perspective={hero3d_light['perspective']}, "
            f"transformStyle={hero3d_light['transformStyle']}, badges={len(hero3d_light['badges'])}"
        )
    else:
        rep.fail(f"Light Mode 3D Layered Hero Stage check failed: {hero3d_light}")

    rep.check_dom(page, "landing-light-1440")
    rep.shot(page, "landing-light-hero-3d-1440.png", "Landing page 3D hero, light theme (1440x900)", full_page=False)
    rep.shot(page, "landing-light-full-1440.png", "Landing Page all 6 chapters in the light theme (1440px full-page)", full_page=True)

    # Open Sign Up frosted modal in Light Mode, verify /auth-visual-light.png & capture auth-light-1440.png
    page.locator(".lp-hero-cta-row .lp-btn-secondary").click()
    expect(auth_dialog).to_be_visible(timeout=5_000)
    page.wait_for_timeout(300)
    auth_vis_light = page.evaluate(AUTH_VISUAL_AUDIT_JS, "light")
    if auth_vis_light.get("ok"):
        act = auth_vis_light["active"]
        rep.ok(
            f"Auth Modal Light artwork loaded: {act['src']} "
            f"(complete={act['complete']}, {act['naturalWidth']}x{act['naturalHeight']}, dark hidden)"
        )
    else:
        rep.fail(f"Auth Modal Light artwork check failed: {auth_vis_light}")
    rep.check_dom(page, "auth-signup-modal-light-1440")
    rep.shot(page, "auth-light-1440.png", "Sign Up vertical artwork modal in the light theme (1440px)", full_page=False)
    page.keyboard.press("Escape")
    expect(auth_dialog).to_have_count(0, timeout=5_000)

    # Toggle back to Dark Mode
    set_theme_via_toggle(page, "dark")
    if page.evaluate("() => document.documentElement.dataset.theme") == "dark":
        rep.ok("Theme toggle switched back to Dark Mode cleanly")
    else:
        rep.fail("Theme toggle did not return to Dark Mode")

    if errors:
        rep.fail(f"Console/page errors on Landing Page desktop: {errors[:4]}")
    else:
        rep.ok("Zero console/page errors on Landing Page desktop")
    ctx.close()

    # Multi-viewport Light & Dark overlap & overflow check on Landing Page
    print("  -- Checking Landing Page across 6 viewports in Dark & Light Mode --")
    for theme in ("dark", "light"):
        for label, w, h in VIEWPORTS:
            vctx = browser.new_context(viewport={"width": w, "height": h})
            vpage = vctx.new_page()
            verrs = attach_error_listeners(vpage)
            vpage.add_init_script(f'window.localStorage.setItem("bl-theme", "{theme}");')
            vpage.goto(BASE_URL, wait_until="networkidle", timeout=30_000)
            expect(vpage.locator("#lp-hero-title")).to_be_visible(timeout=15_000)
            vpage.wait_for_timeout(200)
            rep.check_dom(vpage, f"landing-{theme}-{label}-{w}x{h}")
            if theme == "dark" and label == "mobile-390":
                rep.shot(vpage, "landing-dark-mobile-390.png", "Landing page hero, mobile 390x844, dark theme", full_page=False)
            if verrs:
                rep.fail(f"Console/page errors on landing-{theme}-{label}: {verrs[:3]}")
            vctx.close()


def check_section_b_guest_demo(browser: Browser, rep: QAReporter) -> None:
    print("\n=== B. Guest Demo Flow (USD Multi-Currency, FX Popover, Dark Mode, Pinned Composer) ===")
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    page = ctx.new_page()
    errors = attach_error_listeners(page)
    page.goto(BASE_URL, wait_until="networkidle", timeout=30_000)
    expect(page.locator("#lp-hero-title")).to_be_visible(timeout=15_000)

    # Click "Try live demo"
    page.locator(".lp-header-demo").click()
    wait_for_dashboard_ready(page)
    rep.ok("Clicked 'Try live demo' -> entered Guest Demo Workspace ('Monthly overview' visible)")

    # Verify Demo Workspace / Guest badge visible
    sidebar_account = page.locator(".sidebar-account")
    expect(sidebar_account).to_be_visible(timeout=5_000)
    acct_text = sidebar_account.inner_text()
    if "Demo Workspace" in acct_text and "Guest" in acct_text:
        rep.ok("Sidebar displays 'Demo Workspace' + 'Guest' badge")
    else:
        rep.fail(f"Sidebar account badge mismatch: {acct_text!r}")

    # Verify /api/meta inside guest session reports total_documents >= 100 and currency USD
    meta = page.evaluate("""async () => {
      const r = await fetch('/api/meta', { credentials: 'same-origin' });
      return r.json();
    }""")
    if meta.get("currency") == "USD" and meta.get("total_documents", 0) >= 100:
        rep.ok(f"Guest Demo /api/meta: currency={meta['currency']}, total_documents={meta['total_documents']} (>=100)")
    else:
        rep.fail(f"Guest Demo /api/meta unexpected: {meta}")

    # December 2026 has multi-currency CAD/EUR/GBP/GEL/USD entries
    choose_month(page, "2026-12")
    month_trigger = page.locator(".month-trigger-btn").first
    expect(month_trigger).to_be_visible(timeout=5_000)
    selected_period_txt = month_trigger.inner_text().strip()
    if "Dec" in selected_period_txt and "2026" in selected_period_txt:
        rep.ok(f"Guest Demo active UI month confirmed as '{selected_period_txt}' (December 2026)")
    else:
        rep.fail(f"Expected active UI month December 2026, got '{selected_period_txt}'")

    # Verify KPI hero card uses USD ($)
    kpi_text = page.locator(".kpi-deck").inner_text()
    if "$" in kpi_text:
        rep.ok("Guest Demo Overview KPI deck displays USD ($)")
    else:
        rep.fail(f"Guest Demo KPI deck missing '$': {kpi_text[:180]!r}")

    # Verify topbar USD · FX trigger + popover renders cleanly without clipping in DARK mode (default)
    fx_btn = page.locator(".fx-trigger-btn")
    expect(fx_btn).to_be_visible(timeout=5_000)
    fx_label = fx_btn.inner_text().strip()
    if "USD" in fx_label and "FX" in fx_label:
        rep.ok(f"Topbar FX trigger shows '{fx_label}'")
    else:
        rep.fail(f"Topbar FX trigger unexpected text: '{fx_label}'")

    page.evaluate("window.scrollTo(0, 0)")
    page.wait_for_timeout(150)
    rep.check_dom(page, "demo-overview-dark-1440")
    rep.shot(
        page,
        "dashboard-dark-1440.png",
        "Guest Demo Overview in the dark theme (1440px)",
        full_page=False,
    )

    # Dark Mode DateRangePicker selected month WCAG contrast >= 4.5 + screenshot
    month_trigger.click()
    date_pop = page.locator(".date-popover")
    expect(date_pop).to_be_visible(timeout=5_000)
    page.wait_for_timeout(220)
    rep.check_dom(page, "demo-datepicker-dark-1440")
    dark_cells = page.evaluate(DATEPICKER_CONTRAST_JS)
    if dark_cells and all(c["contrast"] >= 4.5 for c in dark_cells):
        summary = ", ".join(
            f"{c['text']}={c['contrast']}:1 ({c['color']} on {c['backgroundColor']})"
            for c in dark_cells
        )
        rep.ok(f"Dark Mode DateRangePicker selected month contrast >= 4.5: {summary}")
    else:
        rep.fail(f"Dark Mode DateRangePicker selected month contrast check failed: {dark_cells}")
    rep.shot(
        page,
        "datepicker-dark.png",
        "Dark Mode DateRangePicker open showing high-contrast selected month cell (1440px)",
        full_page=False,
    )
    page.keyboard.press("Escape")
    expect(date_pop).to_have_count(0, timeout=5_000)

    fx_btn.click()
    fx_pop = page.locator(".fx-popover")
    expect(fx_pop).to_be_visible(timeout=5_000)
    page.wait_for_timeout(220)
    fx_align_dark = page.evaluate(FX_SWAP_ALIGN_JS, ".fx-popover .fx-pair-grid")
    if fx_align_dark and all(r.get("ok") for r in fx_align_dark):
        r0 = fx_align_dark[0]
        rep.ok(
            f"FX popover swap button aligned (Dark): swap={r0['swapW']}x{r0['swapH']}px, "
            f"fromH={r0['fromH']}px, heightDiff={r0['heightDiff']}px, bottomDiff={r0['bottomDiff']}px"
        )
    else:
        rep.fail(f"FX popover swap button alignment failed (Dark): {fx_align_dark}")
    rep.check_dom(page, "demo-fx-popover-dark-1440")
    fx_pop.locator(".fx-popover-close").click()
    expect(fx_pop).to_have_count(0, timeout=5_000)

    # Check AnalyticsChart in USD & Categories view in Dark Mode
    chart_text = page.locator(".analytics-card").inner_text()
    if "$" in chart_text:
        rep.ok("AnalyticsChart displays USD ($) figures")
    else:
        rep.fail(f"AnalyticsChart missing USD '$': {chart_text[:180]!r}")

    page.locator(".analytics-card").get_by_role("tab", name="Categories").click()
    page.mouse.move(0, 0)
    page.wait_for_timeout(350)
    page.locator(".analytics-card").scroll_into_view_if_needed()
    page.mouse.move(0, 0)
    page.wait_for_timeout(200)
    rep.check_dom(page, "demo-analytics-categories-dark-1440")
    rep.shot(
        page,
        "analytics-categories-dark.png",
        "Categories view inside the Analytics card, dark theme (1440px)",
        full_page=False,
    )

    # Open Manual Entry Drawer in Dark Mode and capture manual-drawer-dark.png
    page.evaluate("window.scrollTo(0, 0)")
    page.wait_for_timeout(150)
    page.get_by_role("button", name=re.compile(r"Add manual entry")).first.click()
    manual_dialog = page.get_by_role("dialog", name="Add manual ledger entry")
    expect(manual_dialog).to_be_visible(timeout=5_000)
    page.wait_for_timeout(220)
    rep.check_dom(page, "demo-manual-drawer-dark-1440")
    rep.shot(
        page,
        "manual-drawer-dark.png",
        "Manual entry drawer open in the dark theme (1440px)",
        full_page=False,
    )
    manual_dialog.get_by_role("button", name="Close", exact=True).click()
    expect(manual_dialog).to_have_count(0, timeout=5_000)

    # Budgets in Dark Mode
    go_view(page, "Budgets", "Category budgets")
    budgets_text = page.locator("#budgets").inner_text()
    if "$" in budgets_text:
        rep.ok("Category Budgets view displays USD ($) limits & spend")
    else:
        rep.fail(f"Category Budgets view missing USD '$': {budgets_text[:180]!r}")
    rep.check_dom(page, "demo-budgets-usd-dark")
    rep.shot(
        page,
        "budgets-dark.png",
        "Category Budgets view in the dark theme (1440px)",
        full_page=False,
    )

    # Documents in Dark Mode
    go_view(page, "Documents", "Document vault")
    page.wait_for_timeout(450)
    rep.check_dom(page, "demo-documents-dark-1440")
    rep.shot(
        page,
        "documents-dark.png",
        "Document Vault view in the dark theme (1440px)",
        full_page=False,
    )

    # Navigate to Transactions in Dark Mode & verify multi-currency rows (original + ≈ $...)
    go_view(page, "Transactions", "Transactions")
    page.wait_for_timeout(350)
    tx_text = page.locator("#entries").inner_text()
    has_approx_usd = "≈ $" in tx_text or "≈$" in tx_text
    found_foreign = [sym for sym in ("€", "£", "₾", "CA$") if sym in tx_text]
    if has_approx_usd and len(found_foreign) >= 2:
        rep.ok(f"Transactions table shows multi-currency rows ({found_foreign}) + '≈ $...' USD conversion")
    else:
        rep.fail(f"Transactions multi-currency display incomplete: has_approx_usd={has_approx_usd}, foreign={found_foreign}")
    rep.check_dom(page, "demo-transactions-multicurrency-dark-1440")
    rep.shot(
        page,
        "transactions-dark-1440.png",
        "Multi-currency Transactions in the dark theme (1440px)",
        full_page=False,
    )

    # AI Copilot full view in Dark & Light Mode + /ai-copilot-icon.png verification + pinned composer check
    go_view(page, "AI Copilot", "AI Copilot")
    page.wait_for_timeout(300)
    ws_copilot_imgs = page.evaluate("""() => [...document.querySelectorAll('img[src="/ai-copilot-icon.png"]')]
      .map(i => ({ src: i.getAttribute('src'), complete: i.complete, w: i.naturalWidth, h: i.naturalHeight }))""")
    if ws_copilot_imgs and all(i["complete"] and i["w"] > 0 for i in ws_copilot_imgs):
        rep.ok(
            f"Fresh /ai-copilot-icon.png loaded cleanly in Workspace AI Copilot "
            f"(count={len(ws_copilot_imgs)}, naturalWidth={ws_copilot_imgs[0]['w']})"
        )
    else:
        rep.fail(f"Fresh /ai-copilot-icon.png check failed in Workspace AI Copilot: {ws_copilot_imgs}")
    rep.check_dom(page, "demo-copilot-full-dark-1440")
    rep.shot(
        page,
        "copilot-full-dark.png",
        "Full-page AI Copilot workspace in the dark theme (1440px)",
        full_page=False,
    )

    # Capture the light-theme AI Copilot before any messages are sent
    set_theme_via_toggle(page, "light")
    page.wait_for_timeout(300)
    rep.check_dom(page, "demo-copilot-full-light-1440")
    rep.shot(
        page,
        "copilot-full-light.png",
        "Full-page AI Copilot workspace in the light theme (1440px)",
        full_page=False,
    )

    # Back to the dark theme for the live all-time fuel question, the suite's one model call
    set_theme_via_toggle(page, "dark")
    page.wait_for_timeout(250)

    # Verify UI month is still December 2026 before asking all-time fuel question
    copilot_month_txt = page.locator(".month-trigger-btn").first.inner_text().strip()
    if "Dec" in copilot_month_txt and "2026" in copilot_month_txt:
        rep.ok(f"AI Copilot active UI month confirmed as '{copilot_month_txt}' prior to live all-time fuel query")
    else:
        rep.fail(f"AI Copilot active UI month expected December 2026, got '{copilot_month_txt}'")

    live_fuel_question = "How much money did I spend total on fuel?"
    expect(page.locator("#question")).to_be_enabled(timeout=10_000)
    page.locator("#question").fill(live_fuel_question)
    with page.expect_response(
        lambda r: "/api/ask" in r.url and r.request.method == "POST",
        timeout=60_000,
    ) as ask_resp_info:
        page.locator(".chat-composer button[type=submit]").click()
    ask_resp = ask_resp_info.value
    ask_status = ask_resp.status
    ask_payload = ask_resp.json() if ask_status == 200 else {}
    expect(page.locator(".chat-row.is-assistant .chat-bubble.is-assistant").first).to_be_visible(timeout=20_000)
    expect(page.locator(".chat-typing")).to_have_count(0, timeout=20_000)
    page.wait_for_timeout(350)

    live_bubble_text = page.locator(".chat-bubble.is-assistant").first.inner_text().strip()
    api_answer_text = str(ask_payload.get("answer") or "")
    combined_rag_text = f"{api_answer_text}\n{live_bubble_text}"

    # Verify multi-month fuel breakdown / dates spanning months BEFORE December 2026
    iso_pre_dec = set(re.findall(r"2026-(?:0[1-9]|1[01])(?:-\d{2})?", combined_rag_text))
    iso_pre_dec_months = {m[:7] for m in iso_pre_dec}
    named_pre_dec_months = {
        m.lower()[:3]
        for m in re.findall(
            r"\b(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?)\b",
            combined_rag_text,
            re.IGNORECASE,
        )
    }
    pre_dec_evidence_count = max(len(iso_pre_dec_months), len(named_pre_dec_months))

    # Extract USD totals from API summary & rendered answer text
    usd_amounts: list[float] = []
    for raw_amt in re.findall(r"(?:\$|USD\s*)\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)", combined_rag_text):
        try:
            usd_amounts.append(float(raw_amt.replace(",", "")))
        except ValueError:
            pass
    summary_obj = ask_payload.get("summary") or {}
    summary_expenses = None
    if isinstance(summary_obj, dict) and summary_obj.get("expenses") is not None:
        try:
            summary_expenses = float(str(summary_obj["expenses"]).replace(",", ""))
            usd_amounts.append(summary_expenses)
        except ValueError:
            pass
    max_usd = max(usd_amounts) if usd_amounts else 0.0
    has_exact_alltime = any(abs(v - 532.94) <= 0.05 for v in usd_amounts)

    if (
        ask_status == 200
        and pre_dec_evidence_count >= 3
        and max_usd > 87.50
    ):
        proof_snippet = " ".join(api_answer_text.split())[:260]
        rep.ok(
            f"Live all-time fuel question verified (1 model call, UI month={copilot_month_txt}): "
            f"status={ask_status}, max_usd=${max_usd:.2f} (> $87.50 Dec-only; exact_532_94={has_exact_alltime}), "
            f"pre_dec_months={sorted(iso_pre_dec_months or named_pre_dec_months)} | "
            f"summary.all_time={summary_obj.get('all_time') if isinstance(summary_obj, dict) else None}, "
            f"summary.expenses={summary_expenses} | excerpt='{proof_snippet}'"
        )
    else:
        rep.fail(
            f"Live all-time fuel question failed: status={ask_status}, pre_dec_count={pre_dec_evidence_count}, "
            f"max_usd={max_usd}, summary={summary_obj}, answer='{api_answer_text[:280]}'"
        )

    # Assert .chat-bubble.is-assistant has all 4 border-radius corners >= 14px (no 0px/4px bottom-left corner)
    live_radii = page.evaluate(CHAT_BUBBLE_RADIUS_JS)
    if live_radii and all(b["ok"] for b in live_radii):
        b0 = live_radii[0]
        rep.ok(
            f"RAG assistant bubble border-radius uniform >= 14px (live): "
            f"TL={b0['tl']}px TR={b0['tr']}px BR={b0['br']}px BL={b0['bl']}px"
        )
    else:
        rep.fail(f"RAG assistant bubble border-radius check failed (live): {live_radii}")

    # Frame the live all-time fuel answer cleanly and capture rag-alltime-fuel-dark-1440.png
    page.evaluate("() => { const f = [...document.querySelectorAll('.chat-feed')].find(e => e.offsetParent !== null); if (f) f.scrollTo({ top: 0, behavior: 'instant' }); }")
    page.wait_for_timeout(250)
    rep.check_dom(page, "demo-copilot-live-alltime-fuel-dark-1440")
    rep.shot(
        page,
        "rag-alltime-fuel-dark-1440.png",
        "Live all-time fuel RAG answer in the dark theme showing multi-month breakdown, dates, and uniform rounded bubble (1440px)",
        full_page=False,
    )

    # Reset chat before mocked overflow check so mocked test starts clean
    new_chat_btn = page.get_by_role("button", name="New chat").first
    if new_chat_btn.count() > 0 and new_chat_btn.is_visible():
        new_chat_btn.click()
        page.wait_for_timeout(200)

    # Pinned .chat-composer overflow check with a mocked /api/ask, so no further model calls
    def mock_ask(route: Route) -> None:
        route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({"answer": LONG_ANSWER, "citations": [], "summary": None}),
        )
    page.route("**/api/ask*", mock_ask)
    try:
        for i in range(6):
            expect(page.locator("#question")).to_be_enabled(timeout=10_000)
            page.locator("#question").fill(f"Dark mode pinned composer test {i + 1}")
            page.locator(".chat-composer button[type=submit]").click()
            expect(page.locator(".chat-row.is-assistant")).to_have_count(i + 1, timeout=10_000)
    finally:
        page.unroute("**/api/ask*", mock_ask)
    page.wait_for_timeout(250)

    # Verify all 6 assistant bubbles (latest + .is-history) keep all 4 border-radius corners >= 14px
    mocked_radii = page.evaluate(CHAT_BUBBLE_RADIUS_JS)
    if len(mocked_radii) == 6 and all(b["ok"] for b in mocked_radii):
        rep.ok(
            f"All 6 RAG assistant bubbles (latest + history) keep uniform border-radius >= 14px "
            f"(min corner={min(min(b['tl'], b['tr'], b['br'], b['bl']) for b in mocked_radii)}px)"
        )
    else:
        rep.fail(f"RAG assistant bubble border-radius check failed (overflow history): {mocked_radii}")

    page.evaluate("() => { const f = [...document.querySelectorAll('.chat-feed')].find(e => e.offsetParent !== null); f.scrollTo({ top: f.scrollHeight, behavior: 'instant' }); }")
    page.wait_for_timeout(300)
    page.evaluate("() => { const f = [...document.querySelectorAll('.chat-feed')].find(e => e.offsetParent !== null); f.scrollTo({ top: 0, behavior: 'instant' }); }")
    page.wait_for_timeout(500)
    pin = page.evaluate(PIN_AUDIT_JS)
    feed = pin.get("feed")
    if (
        feed
        and feed["sh"] > feed["ch"] + 4
        and feed["st"] == 0
        and pin.get("composer")
        and pin["composer"]["inView"]
        and pin["composer"]["unobstructed"]
        and pin.get("input")
        and pin["input"]["inView"]
        and pin["input"]["unobstructed"]
    ):
        rep.ok(
            f"Dark Mode AI Copilot .chat-composer pinned & unobstructed with feed scrollTop=0 "
            f"(scrollH={feed['sh']} > clientH={feed['ch']}, composer bottom={pin['composer']['bottom']}/{pin['vh']})"
        )
    else:
        rep.fail(f"Dark Mode AI Copilot .chat-composer pin check failed: {pin}")
    rep.check_dom(page, "demo-copilot-dark-scrolled-top")

    # Reset mocked chat via "New chat" so subsequent Light Mode screenshots show the clean Copilot dock
    new_chat_btn = page.get_by_role("button", name="New chat").first
    if new_chat_btn.count() > 0 and new_chat_btn.is_visible():
        new_chat_btn.click()
        page.wait_for_timeout(200)

    # Switch to Light Mode in Guest Demo Workspace and capture all Light Mode views
    go_view(page, "Overview", "Monthly overview")
    set_theme_via_toggle(page, "light")
    page.evaluate("window.scrollTo(0, 0)")
    page.wait_for_timeout(350)
    rep.check_dom(page, "demo-overview-light-1440")
    rep.shot(
        page,
        "dashboard-light-1440.png",
        "Guest Demo Overview in the light theme (1440px)",
        full_page=False,
    )

    # Light Mode DateRangePicker contrast + screenshot
    month_trigger.click()
    expect(date_pop).to_be_visible(timeout=5_000)
    page.wait_for_timeout(220)
    rep.check_dom(page, "demo-datepicker-light-1440")
    light_cells = page.evaluate(DATEPICKER_CONTRAST_JS)
    if light_cells and all(c["contrast"] >= 4.5 for c in light_cells):
        summary = ", ".join(
            f"{c['text']}={c['contrast']}:1 ({c['color']} on {c['backgroundColor']})"
            for c in light_cells
        )
        rep.ok(f"Light Mode DateRangePicker selected month contrast >= 4.5: {summary}")
    else:
        rep.fail(f"Light Mode DateRangePicker selected month contrast check failed: {light_cells}")
    rep.shot(
        page,
        "datepicker-light.png",
        "Light Mode DateRangePicker open showing stone and near-black styling (1440px)",
        full_page=False,
    )
    page.keyboard.press("Escape")
    expect(date_pop).to_have_count(0, timeout=5_000)

    # Open FX popover in Light Mode, verify aligned 42px circular swap button & capture fx-popover-light-1440.png
    fx_btn.click()
    expect(fx_pop).to_be_visible(timeout=5_000)
    page.wait_for_timeout(220)
    fx_align_light = page.evaluate(FX_SWAP_ALIGN_JS, ".fx-popover .fx-pair-grid")
    if fx_align_light and all(r.get("ok") for r in fx_align_light):
        r0 = fx_align_light[0]
        rep.ok(
            f"FX popover swap button aligned (Light): swap={r0['swapW']}x{r0['swapH']}px, "
            f"fromH={r0['fromH']}px, heightDiff={r0['heightDiff']}px, bottomDiff={r0['bottomDiff']}px"
        )
    else:
        rep.fail(f"FX popover swap button alignment failed (Light): {fx_align_light}")
    rep.check_dom(page, "demo-fx-popover-light-1440")
    rep.shot(
        page,
        "fx-popover-light-1440.png",
        "Light Mode FX Popover showing aligned 42px circular middle swap button (1440px)",
        full_page=False,
    )
    fx_pop.locator(".fx-popover-close").click()
    expect(fx_pop).to_have_count(0, timeout=5_000)

    # Switch AnalyticsChart to Categories view in Light Mode (Warm Apricot-Sand card)
    cat_tab = page.locator(".analytics-card").get_by_role("tab", name="Categories")
    cat_tab.click()
    page.mouse.move(0, 0)
    page.wait_for_timeout(350)
    page.locator(".analytics-card").scroll_into_view_if_needed()
    page.mouse.move(0, 0)
    page.wait_for_timeout(200)
    rep.check_dom(page, "demo-analytics-categories-light-1440")
    rep.shot(
        page,
        "analytics-categories-light.png",
        "Light Mode Categories view inside Warm Apricot-Sand Analytics card (1440px)",
        full_page=False,
    )

    # Switch AnalyticsChart to Flow Split view in Light Mode (move mouse to (0, 0) for clean unhovered state)
    split_tab = page.locator(".analytics-card").get_by_role("tab", name="Flow Split")
    split_tab.click()
    page.mouse.move(0, 0)
    page.wait_for_timeout(350)
    page.locator(".analytics-card").scroll_into_view_if_needed()
    page.mouse.move(0, 0)
    page.wait_for_timeout(250)
    rep.check_dom(page, "demo-analytics-split-light-1440")
    rep.shot(
        page,
        "analytics-split-light.png",
        "Light Mode Flow Split view inside Warm Apricot-Sand Analytics card (1440px)",
        full_page=False,
    )

    # Open Manual Entry Drawer in Light Mode and capture manual-drawer-light.png
    page.evaluate("window.scrollTo(0, 0)")
    page.wait_for_timeout(150)
    page.get_by_role("button", name=re.compile(r"Add manual entry")).first.click()
    expect(manual_dialog).to_be_visible(timeout=5_000)
    page.wait_for_timeout(220)
    rep.check_dom(page, "demo-manual-drawer-light-1440")
    rep.shot(
        page,
        "manual-drawer-light.png",
        "Manual entry drawer open in the light theme (1440px)",
        full_page=False,
    )
    manual_dialog.get_by_role("button", name="Close", exact=True).click()
    expect(manual_dialog).to_have_count(0, timeout=5_000)

    # Budgets in Light Mode
    go_view(page, "Budgets", "Category budgets")
    page.wait_for_timeout(300)
    rep.check_dom(page, "demo-budgets-light-1440")
    rep.shot(
        page,
        "budgets-light.png",
        "Category Budgets view in the light theme (1440px)",
        full_page=False,
    )

    # Documents in Light Mode
    go_view(page, "Documents", "Document vault")
    page.wait_for_timeout(450)
    rep.check_dom(page, "demo-documents-light-1440")
    rep.shot(
        page,
        "documents-light.png",
        "Document Vault view in the light theme (1440px)",
        full_page=False,
    )

    # Transactions in Light Mode
    go_view(page, "Transactions", "Transactions")
    page.wait_for_timeout(300)
    rep.check_dom(page, "demo-transactions-light-1440")
    rep.shot(
        page,
        "transactions-light-1440.png",
        "Multi-currency Transactions in the light theme (1440px)",
        full_page=False,
    )

    if errors:
        rep.fail(f"Console/page errors during Guest Demo desktop suite: {errors[:4]}")
    else:
        rep.ok("Zero console/page errors during Guest Demo desktop suite")
    ctx.close()

    # Mobile 390x844 & 320x680 Dark & Light Mode checks:
    # - Compact sticky .cmdbar height <= 76px
    # - Sculpted 5-icon floating bottom pill dock strictly within dock & viewport (zero clipping/overflow)
    # - Captures mobile-overview-dark-390.png and mobile-transactions-light-390.png
    for mlabel, mw, mh in (("mobile-390", 390, 844), ("mobile-320", 320, 680)):
        for mtheme in ("dark", "light"):
            mctx = browser.new_context(viewport={"width": mw, "height": mh})
            mpage = mctx.new_page()
            merrs = attach_error_listeners(mpage)
            mpage.add_init_script(f'window.localStorage.setItem("bl-theme", "{mtheme}");')
            mpage.goto(BASE_URL, wait_until="networkidle", timeout=30_000)
            mpage.locator(".lp-hero-cta-row .lp-btn-primary").first.click()
            wait_for_dashboard_ready(mpage)
            expect(mpage.locator(".mobile-strip")).to_be_visible(timeout=5_000)
            mpage.wait_for_timeout(250)

            chrome_overview = mpage.evaluate(MOBILE_CHROME_AUDIT_JS)
            if chrome_overview.get("ok"):
                d = chrome_overview["dock"]
                rep.ok(
                    f"Mobile {mw}x{mh} {mtheme.title()} Overview chrome clean: "
                    f"cmdbarHeight={chrome_overview['cmdbarHeight']}px (<=76px), "
                    f"dock={d['width']}x{d['height']}px ({d['tabCount']} tabs, 0 clipping/overflow)"
                )
            else:
                rep.fail(f"Mobile {mw}x{mh} {mtheme.title()} Overview chrome failed: {chrome_overview}")

            rep.check_dom(mpage, f"demo-overview-{mtheme}-{mlabel}")
            if mlabel == "mobile-390" and mtheme == "dark":
                rep.shot(
                    mpage,
                    "mobile-overview-dark-390.png",
                    "Mobile 390x844 Dark Overview showing compact 56px sticky header + 5-icon floating bottom pill dock",
                    full_page=False,
                )

            if mlabel == "mobile-390" and mtheme == "light":
                go_view(mpage, "Transactions", "Transactions")
                mpage.wait_for_timeout(350)
                chrome_tx = mpage.evaluate(MOBILE_CHROME_AUDIT_JS)
                if chrome_tx.get("ok"):
                    d = chrome_tx["dock"]
                    rep.ok(
                        f"Mobile 390x844 Light Transactions chrome clean: "
                        f"cmdbarHeight={chrome_tx['cmdbarHeight']}px (<=76px), "
                        f"dock={d['width']}x{d['height']}px ({d['tabCount']} tabs, 0 clipping/overflow)"
                    )
                else:
                    rep.fail(f"Mobile 390x844 Light Transactions chrome failed: {chrome_tx}")
                rep.check_dom(mpage, "demo-transactions-light-mobile-390")
                rep.shot(
                    mpage,
                    "mobile-transactions-light-390.png",
                    "Mobile 390x844 Light Transactions showing compact 56px sticky header + 5-icon floating bottom pill dock",
                    full_page=False,
                )

            if merrs:
                rep.fail(f"Console/page errors on {mlabel} {mtheme} workspace: {merrs[:3]}")
            else:
                rep.ok(f"Zero console/page errors on {mlabel} {mtheme} workspace")
            mctx.close()


def create_manual_entry_via_drawer(
    page: Page,
    rep: QAReporter,
    *,
    direction_label: str,
    amount: str,
    currency_code: str,
    counterparty: str,
    category: str,
    description: str,
    expected_fx_preview_sub: str | None = None,
) -> None:
    add_btn = page.get_by_role("button", name=re.compile(r"Add manual entry")).first
    add_btn.click()
    dialog = page.get_by_role("dialog", name="Add manual ledger entry")
    expect(dialog).to_be_visible(timeout=5_000)
    page.wait_for_timeout(150)

    # Direction GlassSelect
    dialog.get_by_role("combobox", name="Direction").click()
    menu = dialog.locator(".glass-select-menu").first
    expect(menu).to_be_visible(timeout=5_000)
    menu.locator(".glass-select-option", has_text=direction_label).first.click()
    expect(menu).to_have_count(0, timeout=5_000)

    # Payment status = Paid
    dialog.get_by_role("combobox", name="Payment status").click()
    menu = dialog.locator(".glass-select-menu").first
    expect(menu).to_be_visible(timeout=5_000)
    menu.locator(".glass-select-option", has_text="Paid").first.click()
    expect(menu).to_have_count(0, timeout=5_000)

    # Currency GlassSelect
    dialog.get_by_role("combobox", name="Currency").click()
    menu = dialog.locator(".glass-select-menu").first
    expect(menu).to_be_visible(timeout=5_000)
    menu.locator(".glass-select-option", has_text=currency_code).first.click()
    expect(menu).to_have_count(0, timeout=5_000)

    dialog.locator('input[name="amount"]').fill(amount)
    page.wait_for_timeout(150)

    if expected_fx_preview_sub:
        preview = dialog.locator(".fx-preview-pill")
        expect(preview).to_be_visible(timeout=5_000)
        ptext = preview.inner_text().strip()
        if expected_fx_preview_sub in ptext:
            rep.ok(f"Manual drawer live FX preview for {currency_code} {amount}: '{ptext}'")
        else:
            rep.fail(f"Manual drawer FX preview expected '{expected_fx_preview_sub}', got '{ptext}'")

    dialog.locator('input[name="counterparty"]').fill(counterparty)
    dialog.locator('input[name="category"]').fill(category)
    dialog.locator('input[name="description"]').fill(description)
    dialog.get_by_role("button", name="Add entry", exact=True).click()
    expect(dialog).to_have_count(0, timeout=12_000)
    page.wait_for_timeout(450)


def check_section_c_auth_and_isolation(browser: Browser, rep: QAReporter) -> None:
    print("\n=== C. Sign Up (Empty Workspace) -> 3 Multi-Currency Entries -> Log Out -> Log In -> Try Demo ===")
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    page = ctx.new_page()
    errors = attach_error_listeners(page)
    page.add_init_script('window.localStorage.setItem("bl-theme", "light");')
    page.goto(BASE_URL, wait_until="networkidle", timeout=30_000)
    expect(page.locator("#lp-hero-title")).to_be_visible(timeout=15_000)

    email = f"qa-user-{int(time.time())}@example.com"
    password = "TestPass123!"

    # Click Create workspace -> submit Sign Up form
    page.locator(".lp-hero-cta-row .lp-btn-secondary").click()
    auth_dialog = page.locator(".auth-dialog")
    expect(auth_dialog).to_be_visible(timeout=5_000)
    auth_dialog.locator('input[name="name"]').fill("QA Tester")
    auth_dialog.locator('input[name="email"]').fill(email)
    auth_dialog.locator('input[name="password"]').fill(password)
    auth_dialog.locator(".auth-submit-btn").click()

    wait_for_dashboard_ready(page)
    rep.ok(f"Signed up fresh personal account: {email}")

    # Assert an empty workspace: 0 docs, 0 entries, $0.00 totals, onboarding strip visible, no demo data
    user_meta = page.evaluate("""async () => {
      const r = await fetch('/api/meta', { credentials: 'same-origin' });
      return r.json();
    }""")
    if user_meta.get("total_documents") == 0 and user_meta.get("total_entries") == 0:
        rep.ok(f"New personal account /api/meta strictly empty: docs={user_meta['total_documents']}, entries={user_meta['total_entries']}")
    else:
        rep.fail(f"New account /api/meta is not empty (data isolation): {user_meta}")

    onboarding = page.locator(".empty-onboarding-strip")
    expect(onboarding).to_be_visible(timeout=5_000)
    rep.ok("Empty-account onboarding strip visible for fresh personal account")

    kpi_empty_text = page.locator(".kpi-deck").inner_text()
    if "$0.00" in kpi_empty_text:
        rep.ok("Empty personal account KPI deck shows $0.00 totals")
    else:
        rep.fail(f"Empty personal account KPI deck missing '$0.00': {kpi_empty_text[:180]!r}")

    rep.check_dom(page, "empty-account-light-1440")
    rep.shot(
        page,
        "empty-account-light-1440.png",
        "Newly signed-up personal account showing clean empty USD workspace",
        full_page=False,
    )

    # Create 3 manual entries in EUR, GBP, USD via UI drawer
    create_manual_entry_via_drawer(
        page,
        rep,
        direction_label="Expense",
        amount="100.00",
        currency_code="EUR",
        counterparty="Berlin Cloud QA",
        category="software",
        description="QA EUR expense",
        expected_fx_preview_sub="$108.00 USD",
    )
    create_manual_entry_via_drawer(
        page,
        rep,
        direction_label="Expense",
        amount="50.00",
        currency_code="GBP",
        counterparty="London Rail QA",
        category="transport",
        description="QA GBP expense",
        expected_fx_preview_sub="$63.50 USD",
    )
    create_manual_entry_via_drawer(
        page,
        rep,
        direction_label="Income",
        amount="200.00",
        currency_code="USD",
        counterparty="Acme Retainer QA",
        category="income",
        description="QA USD income",
        expected_fx_preview_sub=None,
    )

    # Assert exact converted USD totals in Overview: income $200.00, expenses $171.50, net $28.50
    page.wait_for_timeout(450)
    kpi_after = page.locator(".kpi-deck").inner_text()
    if "$200.00" in kpi_after and "$171.50" in kpi_after and "$28.50" in kpi_after:
        rep.ok("Overview exact converted USD totals verified: income $200.00, expenses $171.50, net +$28.50")
    else:
        rep.fail(f"Overview converted USD totals mismatch: expected $200.00 / $171.50 / $28.50, got: {kpi_after!r}")

    # Log out -> assert return to Landing Page
    page.locator(".sidebar-account").get_by_role("button", name="Log out", exact=True).click()
    expect(page.locator("#lp-hero-title")).to_be_visible(timeout=15_000)
    me_after_logout = page.evaluate("""async () => {
      const r = await fetch('/api/auth/me', { credentials: 'same-origin' });
      return r.json();
    }""")
    if me_after_logout.get("authenticated") is False:
        rep.ok("Logged out -> returned to Landing Page (authenticated=false)")
    else:
        rep.fail(f"Expected authenticated=false after logout, got: {me_after_logout}")

    # Click Sign in -> log back in with exact same credentials -> verify persistence
    page.locator(".lp-header-signin").click()
    auth_dialog = page.locator(".auth-dialog")
    expect(auth_dialog).to_be_visible(timeout=5_000)
    auth_dialog.locator('input[name="email"]').fill(email)
    auth_dialog.locator('input[name="password"]').fill(password)
    auth_dialog.locator(".auth-submit-btn").click()
    wait_for_dashboard_ready(page)

    kpi_persisted = page.locator(".kpi-deck").inner_text()
    if "$200.00" in kpi_persisted and "$171.50" in kpi_persisted and "$28.50" in kpi_persisted:
        rep.ok("Logged back in -> all 3 multi-currency entries & USD totals ($200.00 / $171.50 / $28.50) persisted")
    else:
        rep.fail(f"Persisted USD totals mismatch after re-login: {kpi_persisted!r}")

    go_view(page, "Transactions", "Transactions")
    tx_rows = page.locator("#entries tbody tr")
    if tx_rows.count() == 3:
        rep.ok("Transactions table shows all 3 persisted multi-currency entries")
    else:
        rep.fail(f"Expected 3 persisted entries in Transactions, found {tx_rows.count()}")

    # Click "Try Demo" switcher -> assert 100+ populated Demo documents are back and untouched
    page.locator(".sidebar-account").get_by_role("button", name="Try Demo", exact=True).click()
    page.wait_for_timeout(800)
    expect(page.locator(".sidebar-account")).to_contain_text("Demo Workspace", timeout=15_000)
    demo_meta = page.evaluate("""async () => {
      const r = await fetch('/api/meta', { credentials: 'same-origin' });
      return r.json();
    }""")
    if demo_meta.get("total_documents", 0) >= 100 and demo_meta.get("currency") == "USD":
        rep.ok(f"'Try Demo' switcher restored 100+ Demo documents cleanly (total_documents={demo_meta['total_documents']})")
    else:
        rep.fail(f"'Try Demo' switcher did not restore 100+ demo docs: {demo_meta}")

    if errors:
        rep.fail(f"Console/page errors during Auth & Multi-Currency Isolation suite: {errors[:4]}")
    else:
        rep.ok("Zero console/page errors during Auth & Multi-Currency Isolation suite")
    ctx.close()


def check_token_budget(rep: QAReporter) -> None:
    print("\n=== E. Cerebras Token Budget Check ===")
    meta = httpx.get(f"{BASE_URL}/api/meta", timeout=10).json()
    # Null without a session when REQUIRE_AUTH is on, and for providers other than Cerebras.
    used = meta.get("cerebras_tokens_used")
    if used is None:
        print("  Token usage not reported; skipped")
        return
    limit = meta.get("cerebras_token_limit") or TOKEN_BUDGET_CAP
    if used < TOKEN_BUDGET_CAP:
        rep.ok(f"Cerebras token budget healthy: {used:,} / {limit:,} tokens")
    else:
        rep.fail(f"Cerebras token budget exceeded cap: {used:,} >= {TOKEN_BUDGET_CAP:,}")


def main() -> int:
    print(f"Budget Ledger Playwright checks against {BASE_URL}")
    print(f"Screenshots directory: {SHOTS_DIR}")
    rep = QAReporter()

    health = httpx.get(f"{BASE_URL}/api/health", timeout=10)
    if health.status_code != 200:
        print(f"ERROR: {BASE_URL}/api/health returned {health.status_code}")
        return 1

    with sync_playwright() as p:
        browser = launch_browser(p)
        try:
            check_section_a_landing_page(browser, rep)
            check_section_b_guest_demo(browser, rep)
            check_section_c_auth_and_isolation(browser, rep)
        finally:
            browser.close()

    check_token_budget(rep)

    print("\n" + "=" * 72)
    print(f"PLAYWRIGHT SUMMARY: {len(rep.passed)} passed, {len(rep.failed)} failed")
    if rep.screenshots:
        print("Screenshots captured:")
        for path, caption in rep.screenshots:
            print(f"  Screenshot: {path} | {caption}")
    if rep.failed:
        print("\nFAILURES:")
        for item in rep.failed:
            print(f"  - {item}")
        return 1

    print("ALL_PLAYWRIGHT_CHECKS_PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

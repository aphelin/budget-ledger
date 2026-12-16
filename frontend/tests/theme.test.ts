import { describe, expect, it } from "vitest";

import { THEME_INIT_SCRIPT, THEME_STORAGE_KEY, resolveTheme } from "@/lib/theme";

type FakePage = { stored?: string | null; storageThrows?: boolean; prefersLight: boolean };

// Runs the inline script the way the browser does, against a stand-in document.
function runInitScript({ stored = null, storageThrows = false, prefersLight }: FakePage): string {
  const documentElement = { dataset: {} as Record<string, string> };
  const localStorage = {
    getItem(key: string) {
      if (storageThrows) throw new Error("blocked");
      return key === THEME_STORAGE_KEY ? stored : null;
    },
  };
  const window = { matchMedia: (q: string) => ({ matches: q.includes("light") && prefersLight }) };
  new Function("document", "localStorage", "window", THEME_INIT_SCRIPT)(
    { documentElement },
    localStorage,
    window,
  );
  return documentElement.dataset.theme;
}

describe("theme before first paint", () => {
  it("follows the system setting when nothing is stored", () => {
    expect(runInitScript({ prefersLight: true })).toBe("light");
    expect(runInitScript({ prefersLight: false })).toBe("dark");
  });

  it("lets a stored choice win over the system setting", () => {
    expect(runInitScript({ stored: "dark", prefersLight: true })).toBe("dark");
    expect(runInitScript({ stored: "light", prefersLight: false })).toBe("light");
  });

  it("ignores an unknown stored value and blocked storage", () => {
    expect(runInitScript({ stored: "sepia", prefersLight: true })).toBe("light");
    expect(runInitScript({ storageThrows: true, prefersLight: true })).toBe("light");
  });

  it("matches resolveTheme, which the toggle uses after hydration", () => {
    for (const stored of [null, "light", "dark", "sepia"]) {
      for (const prefersLight of [true, false]) {
        expect(runInitScript({ stored, prefersLight })).toBe(resolveTheme(stored, prefersLight));
      }
    }
  });
});

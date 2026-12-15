"use client";

import { useCallback, useEffect, useState } from "react";
import "@/app/landing.css";

export type ThemeMode = "light" | "dark";

const THEME_STORAGE_KEY = "bl-theme";
const THEME_CHANGE_EVENT = "bl-theme-change";

function readActiveTheme(): ThemeMode {
  if (typeof window === "undefined") return "dark";
  try {
    const stored = window.localStorage.getItem(THEME_STORAGE_KEY);
    if (stored === "dark" || stored === "light") return stored;
  } catch {
    // Ignore storage access restrictions
  }
  const attr = document.documentElement.dataset.theme;
  if (attr === "dark" || attr === "light") return attr;
  return "dark";
}

function applyThemeToDocument(next: ThemeMode): void {
  if (typeof document === "undefined") return;
  document.documentElement.dataset.theme = next;
  try {
    window.localStorage.setItem(THEME_STORAGE_KEY, next);
  } catch {
    // Ignore storage access restrictions
  }
  if (typeof window !== "undefined") {
    window.dispatchEvent(new Event(THEME_CHANGE_EVENT));
  }
}

export function useTheme(): {
  theme: ThemeMode;
  setTheme: (next: ThemeMode) => void;
  toggleTheme: () => void;
  mounted: boolean;
} {
  const [theme, setThemeState] = useState<ThemeMode>("dark");
  const [mounted, setMounted] = useState(false);

  useEffect(() => {
    const initial = readActiveTheme();
    document.documentElement.dataset.theme = initial;
    setThemeState(initial);
    setMounted(true);

    function handleThemeSync() {
      const current = readActiveTheme();
      setThemeState(current);
    }

    function handleStorage(event: StorageEvent) {
      if (event.key !== THEME_STORAGE_KEY) return;
      const next: ThemeMode = event.newValue === "light" ? "light" : "dark";
      document.documentElement.dataset.theme = next;
      setThemeState(next);
    }

    window.addEventListener(THEME_CHANGE_EVENT, handleThemeSync);
    window.addEventListener("storage", handleStorage);
    return () => {
      window.removeEventListener(THEME_CHANGE_EVENT, handleThemeSync);
      window.removeEventListener("storage", handleStorage);
    };
  }, []);

  const setTheme = useCallback((next: ThemeMode) => {
    setThemeState(next);
    applyThemeToDocument(next);
  }, []);

  const toggleTheme = useCallback(() => {
    const current = readActiveTheme();
    const next: ThemeMode = current === "dark" ? "light" : "dark";
    setThemeState(next);
    applyThemeToDocument(next);
  }, []);

  return { theme, setTheme, toggleTheme, mounted };
}

export type ThemeToggleProps = {
  compact?: boolean;
  className?: string;
};

export function ThemeToggle({ compact = false, className }: ThemeToggleProps) {
  const { theme, toggleTheme, mounted } = useTheme();
  const isDark = !mounted || theme === "dark";
  const label = isDark ? "Switch to light mode" : "Switch to dark mode";

  return (
    <button
      type="button"
      className={
        "bl-theme-toggle" +
        (compact ? " is-compact" : "") +
        (isDark ? " is-dark" : " is-light") +
        (className ? " " + className : "")
      }
      onClick={toggleTheme}
      aria-label={label}
      title={label}
    >
      <span className="bl-theme-icon" aria-hidden="true">
        <svg
          className={"bl-theme-glyph is-sun" + (isDark ? " is-active" : "")}
          width="17"
          height="17"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.8"
          strokeLinecap="round"
          strokeLinejoin="round"
        >
          <circle cx="12" cy="12" r="4.25" />
          <path d="M12 2.75v2" />
          <path d="M12 19.25v2" />
          <path d="m5.46 5.46 1.42 1.42" />
          <path d="m17.12 17.12 1.42 1.42" />
          <path d="M2.75 12h2" />
          <path d="M19.25 12h2" />
          <path d="m5.46 18.54 1.42-1.42" />
          <path d="m17.12 6.88 1.42-1.42" />
        </svg>
        <svg
          className={"bl-theme-glyph is-moon" + (!isDark ? " is-active" : "")}
          width="17"
          height="17"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.8"
          strokeLinecap="round"
          strokeLinejoin="round"
        >
          <path d="M20.25 14.5A8.25 8.25 0 0 1 9.5 3.75a8.25 8.25 0 1 0 10.75 10.75Z" />
        </svg>
      </span>
      {!compact && (
        <span className="bl-theme-text">{isDark ? "Light" : "Dark"}</span>
      )}
    </button>
  );
}

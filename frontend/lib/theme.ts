export type ThemeMode = "light" | "dark";

export const THEME_STORAGE_KEY = "bl-theme";
export const LIGHT_SCHEME_QUERY = "(prefers-color-scheme: light)";

export function storedTheme(value: string | null | undefined): ThemeMode | null {
  return value === "light" || value === "dark" ? value : null;
}

/** A theme the user picked wins; otherwise the system setting decides, dark when it has none. */
export function resolveTheme(stored: string | null | undefined, prefersLight: boolean): ThemeMode {
  return storedTheme(stored) ?? (prefersLight ? "light" : "dark");
}

// Runs before first paint (inline in <head>), so it repeats resolveTheme in plain ES5.
export const THEME_INIT_SCRIPT = `(function(){var d=document.documentElement,t=null;try{t=localStorage.getItem(${JSON.stringify(
  THEME_STORAGE_KEY,
)})}catch(e){}if(t!=="light"&&t!=="dark"){t=window.matchMedia&&window.matchMedia(${JSON.stringify(
  LIGHT_SCHEME_QUERY,
)}).matches?"light":"dark"}d.dataset.theme=t})();`;

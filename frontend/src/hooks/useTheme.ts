import { useCallback, useEffect, useState } from "react";

export type Theme = "light" | "dark";

export const THEME_STORAGE_KEY = "demiurgos-theme";

export const FAVICON_LIGHT = "/favicon-light.svg";
export const FAVICON_DARK = "/favicon-dark.svg";

/**
 * Theme hook for the Demiurgos brand theme (PR-1).
 *
 * - The user-facing choice is binary: "light" | "dark". A manual pick is
 *   persisted in localStorage under `demiurgos-theme` and wins from then on.
 * - The default theme is DARK while the user has not picked yet; the OS
 *   `prefers-color-scheme` is not consulted. Once the user picks manually,
 *   the mode is pinned to that explicit value.
 * - Applies the `.dark` class on <html> and swaps the favicon per resolved
 *   theme (FAVICON-01), mirroring the anti-FOUC inline script in index.html.
 */
export function getInitialTheme(): Theme {
  try {
    const stored = localStorage.getItem(THEME_STORAGE_KEY);
    if (stored === "light" || stored === "dark") return stored;
  } catch {
    // localStorage unavailable (blocked storage / file://) — fall through to
    // the default dark theme.
  }
  return "dark";
}

export function useTheme(): {
  /** Effective theme applied to the DOM ("light" | "dark"). */
  resolvedTheme: Theme;
  /** Sets the theme ("light" | "dark"), persisting it to localStorage. */
  setTheme: (mode: Theme) => void;
  /** Current effective theme ("light" | "dark"). */
  theme: Theme;
} {
  const [mode, setThemeMode] = useState<Theme>(getInitialTheme);
  const [resolvedTheme, setResolvedTheme] = useState<Theme>(getInitialTheme);

  const applyTheme = useCallback((next: Theme) => {
    document.documentElement.classList.toggle("dark", next === "dark");
    const favicon = document.querySelector<HTMLLinkElement>('link[rel="icon"]');
    if (favicon) {
      favicon.href = next === "dark" ? FAVICON_DARK : FAVICON_LIGHT;
    }
    setResolvedTheme(next);
  }, []);

  // Keep the DOM and its favicon in sync with the current theme.
  useEffect(() => {
    applyTheme(mode);
  }, [mode, applyTheme]);

  const setTheme = useCallback((next: Theme) => {
    setThemeMode(next);
    try {
      localStorage.setItem(THEME_STORAGE_KEY, next);
    } catch {
      // localStorage unavailable — the in-memory mode still applies.
    }
  }, []);

  return { resolvedTheme, setTheme, theme: resolvedTheme };
}

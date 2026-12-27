import { beforeEach, describe, expect, it } from "vitest";
import { act, renderHook } from "@testing-library/react";
import { THEME_STORAGE_KEY, getInitialTheme, useTheme } from "@/hooks/useTheme";

describe("useTheme default", () => {
  beforeEach(() => {
    localStorage.clear();
    document.documentElement.classList.remove("dark");
    document.head.innerHTML = '<link rel="icon" href="/favicon-light.svg">';
  });

  it("defaults to dark when no choice is stored", () => {
    expect(getInitialTheme()).toBe("dark");
  });

  it("honors a stored light choice", () => {
    localStorage.setItem(THEME_STORAGE_KEY, "light");
    expect(getInitialTheme()).toBe("light");
  });

  it("applies the dark class and dark favicon by default", () => {
    const { result } = renderHook(() => useTheme());
    expect(result.current.resolvedTheme).toBe("dark");
    expect(document.documentElement.classList.contains("dark")).toBe(true);
    expect(document.querySelector('link[rel="icon"]')?.getAttribute("href")).toBe("/favicon-dark.svg");
  });

  it("persists a manual light pick", () => {
    const { result } = renderHook(() => useTheme());
    act(() => result.current.setTheme("light"));
    expect(localStorage.getItem(THEME_STORAGE_KEY)).toBe("light");
    expect(result.current.resolvedTheme).toBe("light");
    expect(document.documentElement.classList.contains("dark")).toBe(false);
    expect(document.querySelector('link[rel="icon"]')?.getAttribute("href")).toBe("/favicon-light.svg");
  });
});

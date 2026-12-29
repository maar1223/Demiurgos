import { describe, expect, it } from "vitest";
import globalsCss from "@/styles/globals.css?raw";
import tailwindConfigRaw from "../../tailwind.config.js?raw";

/**
 * Design-token guards (frontend-hygiene S1/S2).
 *
 * 1. Source must not use color role names that are not configured tokens
 *    (the `danger` / `accent` / `foreground` / `border-border` family was
 *    silently unstyled because Tailwind ignored those unknown classes).
 * 2. Secondary-text role tokens must stay at WCAG AA (>= 4.5:1) against the
 *    light and dark surface families. The old muted value (~3.5:1 light,
 *    ~4.1:1 dark) failed on every surface.
 */

const APP_SOURCE = import.meta.glob("/src/**/*.{ts,tsx}", {
  eager: true,
  query: "?raw",
  import: "default",
}) as Record<string, string>;

const IGNORED = ["/src/__tests__/"];

function sourceFiles(): [string, string][] {
  return Object.entries(APP_SOURCE).filter(
    ([file]) =>
      !IGNORED.some((segment) => file.includes(segment)) &&
      !file.endsWith(".test.ts") &&
      !file.endsWith(".test.tsx"),
  );
}

describe("design tokens — configured color utilities (S1)", () => {
  it("uses no undefined color role utilities in app source", () => {
    const banned =
      /\b(?:bg|text|border|ring|ring-offset|from|to|via|fill|stroke|outline|divide|placeholder|caret|decoration)-(?:danger|accent(?:-foreground)?|foreground|background|card|popover)(?:\/[0-9]+)?\b/g;

    const offenders: string[] = [];
    for (const [file, content] of sourceFiles()) {
      for (const match of content.matchAll(banned)) {
        offenders.push(`${file}: ${match[0]}`);
      }
    }
    expect(offenders, offenders.join("\n")).toEqual([]);
  });

  it("defines the tokens the app relies on", () => {
    const block = tailwindConfigRaw.match(/colors:\s*\{([\s\S]*?)\n\s*\},/);
    expect(block, "tailwind colors block not found").not.toBeNull();
    const keys = new Set(
      [...block![1].matchAll(/["']?([a-z0-9-]+)["']?\s*:/gi)].map((m) => m[1]),
    );
    for (const token of [
      "surface",
      "surface-raised",
      "surface-hover",
      "primary",
      "detail",
      "muted",
      "edge",
      "action",
      "action-hover",
      "action-text",
      "status-success",
      "status-error",
      "icon-muted",
    ]) {
      expect(keys, `missing color token "${token}"`).toContain(token);
    }
  });
});

/* ---------- WCAG contrast helpers ---------- */

function parseThemeBlock(block: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const match of block.matchAll(/--color-([a-z0-9-]+):\s*(\d+)\s+(\d+)\s+(\d+)\s*;/g)) {
    const [, name, r, g, b] = match;
    const hex = [r, g, b]
      .map((n) => Number(n).toString(16).padStart(2, "0"))
      .join("");
    out[name] = `#${hex}`;
  }
  return out;
}

function relativeLuminance(hex: string): number {
  const clean = hex.replace("#", "");
  const channels = [0, 2, 4].map((i) => parseInt(clean.slice(i, i + 2), 16) / 255);
  const linear = channels.map((c) =>
    c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4,
  );
  return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2];
}

function contrast(a: string, b: string): number {
  const la = relativeLuminance(a);
  const lb = relativeLuminance(b);
  const hi = Math.max(la, lb);
  const lo = Math.min(la, lb);
  return (hi + 0.05) / (lo + 0.05);
}

function themes(): { name: string; tokens: Record<string, string> }[] {
  const lightMatch = globalsCss.match(/:root\s*\{([\s\S]*?)\n\}/);
  const darkMatch = globalsCss.match(/:root\.dark\s*\{([\s\S]*?)\n\}/);
  expect(lightMatch, ":root block not found").not.toBeNull();
  expect(darkMatch, ":root.dark block not found").not.toBeNull();
  return [
    { name: "light", tokens: parseThemeBlock(lightMatch![1]) },
    { name: "dark", tokens: parseThemeBlock(darkMatch![1]) },
  ];
}

describe("design tokens — secondary text contrast (S2)", () => {
  it("keeps muted and icon-muted at AA (>= 4.5:1) on every surface role in both themes", () => {
    for (const { name, tokens } of themes()) {
      const surfaces = ["surface", "surface-raised", "surface-hover"] as const;
      for (const fg of ["muted", "icon-muted"] as const) {
        for (const bg of surfaces) {
          expect(tokens[fg], `${name}: --color-${fg} missing`).toBeTruthy();
          expect(tokens[bg], `${name}: --color-${bg} missing`).toBeTruthy();
          const ratio = contrast(tokens[fg], tokens[bg]);
          expect(
            ratio,
            `${name}: --color-${fg} (${tokens[fg]}) on --color-${bg} (${tokens[bg]}) = ${ratio.toFixed(2)}:1`,
          ).toBeGreaterThanOrEqual(4.5);
        }
      }
    }
  });
});

import { describe, expect, it } from "vitest";
import { normalizeWorldName } from "@/lib/worldName";

describe("normalizeWorldName", () => {
  it("keeps already-safe names verbatim (including existing mixed case)", () => {
    expect(normalizeWorldName("  mi-mundo  ")).toBe("mi-mundo");
    expect(normalizeWorldName("a1_b2")).toBe("a1_b2");
    expect(normalizeWorldName("Vibrantes")).toBe("Vibrantes");
  });

  it("slugifies friendly names with spaces, accents and punctuation", () => {
    expect(normalizeWorldName("Mi Mundo")).toBe("mi-mundo");
    expect(normalizeWorldName("Café del Sur")).toBe("cafe-del-sur");
    expect(normalizeWorldName("¡Mundo, de Prueba!")).toBe("mundo-de-prueba");
  });

  it("rejects path traversal, hidden, reserved and empty slugs", () => {
    for (const raw of ["", " ", "..", ".", "a/b", "a\\b", "../escape", ".hidden", "_privado", "Ideas", "ideas", "***"]) {
      expect(normalizeWorldName(raw), raw).toBeNull();
    }
  });

  it("honors extra reserved names such as trash", () => {
    expect(normalizeWorldName("trash", new Set(["ideas", "trash"]))).toBeNull();
  });
});

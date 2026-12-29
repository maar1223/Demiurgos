import { describe, expect, it } from "vitest";
import type { CardState } from "@/api/types";
import { STATE_META, cardLabel, cardState } from "@/pages/ConfigurationCenter";
import { tEs } from "@/__tests__/i18nTestUtils";

/**
 * ConfigurationCenter is the shared module for honest configuration-state
 * helpers used by Profile and the onboarding summary (the standalone
 * `/centro-configuracion` page is gone). Its UI-only card definitions and
 * essential-badge rows were removed in the frontend-hygiene cleanup; this
 * suite pins the helpers that remain.
 */
describe("ConfigurationCenter shared helpers (OC12, nav-restructure)", () => {
  it("cardState never overstates deferred capabilities (ONB-3.1/ONB-3.5)", () => {
    const stale: Record<string, CardState> = {
      import: "configured",
      backup: "configured",
      identity: "configured",
      telegram: "configured",
      assistant: "configured",
      locale: "configured",
      world: "configured",
    };
    // import lacks a dedicated contract → forced pending.
    expect(cardState(stale, "import")).toBe("pending");
    // SC-CC-2.2 — backup left the forced-pending set; its dedicated contract
    // (backup_state) is the authority.
    expect(cardState(stale, "backup")).toBe("configured");
    // identity (R-ID1), telegram (ONB-3.3), assistant, locale and world may
    // truthfully render configured.
    for (const key of ["identity", "telegram", "assistant", "locale", "world"]) {
      expect(cardState(stale, key)).toBe("configured");
    }
    // Unknown keys default to pending.
    expect(cardState({}, "nope")).toBe("pending");
  });

  it("cardLabel reports the OC19 assistant label instead of bare pending", () => {
    expect(cardLabel("assistant", "pending", tEs)).toBe("Pendiente / no apto");
    expect(cardLabel("assistant", "configured", tEs)).toBe("Configurado");
    expect(cardLabel("telegram", "pending", tEs)).toBe("Pendiente");
    expect(cardLabel("telegram", "requires_connection", tEs)).toBe(
      "Requiere conexión",
    );
    expect(cardLabel("telegram", "error", tEs)).toBe("Error");
  });

  it("STATE_META maps every card state to a label and badge variant", () => {
    expect(tEs(STATE_META.pending.labelKey)).toBe("Pendiente");
    expect(STATE_META.configured.badge).toBe("success");
    expect(tEs(STATE_META.requires_connection.labelKey)).toBe(
      "Requiere conexión",
    );
    expect(STATE_META.error.badge).toBe("error");
  });
});

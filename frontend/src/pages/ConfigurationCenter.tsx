import type { CardState } from "@/api/types";
import type { MessageKey, TFunction } from "@/i18n/messages";

/**
 * Configuration state helpers shared by the Profile sections and the
 * onboarding summary. The standalone `/centro-configuracion` page no longer
 * exists: the configuration surface lives inside Profile, so only the honest
 * state/label helpers (and `STATE_META`) remain here.
 */

export const STATE_META: Record<
  CardState,
  {
    labelKey: MessageKey;
    badge: "default" | "success" | "warning" | "error";
  }
> = {
  pending: { labelKey: "configCenter.state.pending", badge: "default" },
  configured: { labelKey: "configCenter.state.configured", badge: "success" },
  requires_connection: {
    labelKey: "configCenter.state.requiresConnection",
    badge: "warning",
  },
  error: { labelKey: "configCenter.state.error", badge: "error" },
};

/**
 * Capabilities without a dedicated contract (ONB-3.1/ONB-3.5): their state
 * can NEVER render as "Configurado", because only their dedicated contracts
 * may mark them configured. Defense in depth: even if a stale/buggy backend
 * reports "configured" for one of these keys, the UI forces the honest pending
 * state instead of overstating readiness.
 *
 * - import (ONB-3.5): the importer is a separate flow; it exposes entry/pending
 *   only and must never claim an import happened.
 *
 * NOTE (auth-vault-credentials R-ID1): identity is intentionally NOT in this
 * set — its dedicated backend contract proves the "configured" state when a
 * local account exists (or credentials mode is active).
 *
 * NOTE (WU-3b1): telegram is intentionally NOT in this set either — ONB-3.3
 * gave it a dedicated backend contract whose `configured` state is proven by a
 * real server-side getMe check.
 *
 * NOTE (portable-data-root-drive-backup, REQ-CC-2/SC-CC-2.2): `backup` left
 * this set — `backup_state()` derives it from REAL local evidence (a persisted
 * folder AND a recorded successful local write).
 */
const DEFERRED_CARD_KEYS: ReadonlySet<string> = new Set(["import"]);

/**
 * Honest per-card state (ONB-3.1/ONB-3.5). Only the keys still in
 * {@link DEFERRED_CARD_KEYS} are forced to `pending`: their dedicated contracts
 * are the only path to configured, and none exists yet.
 *
 * Exported (pure) so the Profile page reuses the exact same anti-overstatement
 * guard instead of duplicating it.
 */
export function cardState(
  cards: Record<string, CardState>,
  key: string,
): CardState {
  const raw = cards[key] ?? "pending";
  if (DEFERRED_CARD_KEYS.has(key) && raw === "configured") return "pending";
  return raw as CardState;
}

/**
 * Per-card visible label. The assistant badge (OC19) reports
 * "Pendiente / no apto" when no multimodal model has passed the three proofs —
 * it never claims configured in that case.
 */
function cardLabelKey(key: string, state: CardState): MessageKey {
  if (key === "assistant" && state === "pending") {
    return "configCenter.state.pendingNotSuitable";
  }
  return STATE_META[state].labelKey;
}

/** Localized visible label for a card (callers own the `t` function). */
export function cardLabel(
  key: string,
  state: CardState,
  t: TFunction,
): string {
  return t(cardLabelKey(key, state));
}

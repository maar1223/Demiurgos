/**
 * Cross-surface signal for the configuration-status pill.
 *
 * The optional capability cards (assistant, telegram, backup) are saved from
 * Profile → Conexiones / Respaldo while the pill lives in the persistent
 * Navbar (mounted across every route change). Saving one of those sections
 * dispatches this event so the pill re-reads the readiness snapshot at once
 * instead of showing the count from the last full page load.
 */
export const CONFIG_STATUS_CHANGED_EVENT = "demiurgos:config-status-changed";

export function notifyConfigStatusChanged(): void {
  window.dispatchEvent(new Event(CONFIG_STATUS_CHANGED_EVENT));
}

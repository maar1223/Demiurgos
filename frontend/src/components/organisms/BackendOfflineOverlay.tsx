import { useBackendHealth } from "@/hooks/useBackendHealth";
import { useAppLanguage } from "@/hooks/useAppLanguage";

/**
 * Blocking overlay for a dead backend.
 *
 * A suspended machine can leave the API process gone while the tab keeps
 * rendering cached data. Without this, navigating and reading look normal and
 * the first write fails with no context. The overlay covers the viewport so no
 * stale action can be started, says what is happening, and offers a retry.
 */
export function BackendOfflineOverlay() {
  const { t } = useAppLanguage();
  const { online, retry } = useBackendHealth();

  if (online) return null;

  return (
    <div
      role="alertdialog"
      aria-modal="true"
      aria-labelledby="backend-offline-title"
      className="fixed inset-0 z-[1000] flex items-center justify-center bg-surface/95 backdrop-blur-sm"
    >
      <div className="mx-4 w-full max-w-md rounded-lg border border-border bg-surface-raised p-6 text-center shadow-xl">
        <h2
          id="backend-offline-title"
          className="text-lg font-semibold text-foreground"
        >
          {t("app.backendDown.title")}
        </h2>
        <p className="mt-2 text-sm text-muted">{t("app.backendDown.body")}</p>
        <button
          type="button"
          onClick={retry}
          className="mt-5 w-full rounded-md bg-accent px-4 py-2 text-sm font-medium text-accent-foreground hover:opacity-90 focus:outline-none focus:ring-2 focus:ring-accent"
        >
          {t("app.backendDown.retry")}
        </button>
        <p className="mt-3 text-xs text-muted">{t("app.backendDown.hint")}</p>
      </div>
    </div>
  );
}

import { useEffect, useState } from "react";
import { getContentRoot } from "@/api/contentRoot";
import type { ContentRootInfo } from "@/api/contentRoot";
import { ApiError } from "@/api/types";
import { uninstallSystem } from "@/api/wiki";
import { Button } from "@/components/atoms/Button";
import { Icon } from "@/components/atoms/Icon";
import { ConfirmDialog } from "@/components/organisms/ConfirmDialog";
import { useAppLanguage } from "@/hooks/useAppLanguage";

/**
 * Perfil -> Desinstalar: the in-app uninstaller (S6).
 *
 * The footprint list is fixed and mirrors the install contract
 * (docs/architecture/INSTALL_LAYOUT.md). The author content folder (worlds,
 * ideas, .env) is KEPT by default; deleting it requires checking the opt-in
 * box, which is unchecked on every mount. The confirmation dialog repeats the
 * consequence for the current choice before dispatching the detached
 * uninstaller through POST /api/system/uninstall.
 */
export function UninstallSection() {
  const { t } = useAppLanguage();
  const [contentRoot, setContentRoot] = useState<ContentRootInfo | null>(null);
  const [deleteData, setDeleteData] = useState(false);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);

  useEffect(() => {
    let alive = true;
    getContentRoot()
      .then((info) => alive && setContentRoot(info))
      .catch(() => alive && setContentRoot(null));
    return () => {
      alive = false;
    };
  }, []);

  const dataPath = contentRoot?.path ?? t("profile.uninstall.dataFallback");
  const worldsCount = contentRoot?.worlds ?? null;

  const confirm = async () => {
    setBusy(true);
    setError(null);
    try {
      try {
        await uninstallSystem(deleteData);
      } catch (cause: unknown) {
        // The staged uninstaller stops this server; a dropped connection is the
        // expected success shape, exactly like restart/shutdown in the Navbar.
        if (!(cause instanceof ApiError && cause.status === 0)) {
          throw cause;
        }
      }
      setConfirmOpen(false);
      setDone(true);
    } catch (cause: unknown) {
      setError(
        cause instanceof Error ? cause.message : t("profile.uninstall.error"),
      );
    } finally {
      setBusy(false);
    }
  };

  if (done) {
    return (
      <section
        aria-labelledby="uninstall-done-title"
        className="rounded-lg border border-edge bg-surface-raised p-4"
        data-testid="uninstall-done"
      >
        <h3
          id="uninstall-done-title"
          className="font-heading text-body text-primary"
        >
          {t("profile.uninstall.doneTitle")}
        </h3>
        <p className="mt-1 text-small text-secondary">
          {t("profile.uninstall.doneBody")}
        </p>
      </section>
    );
  }

  return (
    <div className="space-y-4">
      <p className="text-small text-secondary">{t("profile.uninstall.intro")}</p>

      <section
        aria-labelledby="uninstall-danger-title"
        className="rounded-lg border border-status-error/30 bg-status-error/10 p-4"
      >
        <h3
          id="uninstall-danger-title"
          className="font-heading text-body text-status-error"
        >
          {t("profile.uninstall.cardTitle")}
        </h3>

        <p className="mt-2 text-small text-primary" data-testid="uninstall-keep-note">
          {worldsCount !== null
            ? t("profile.uninstall.keepNote", {
                path: dataPath,
                count: worldsCount,
              })
            : t("profile.uninstall.keepNoteNoCount", { path: dataPath })}
        </p>

        <p className="mt-3 text-small text-secondary">
          {t("profile.uninstall.removesTitle")}
        </p>
        <ul className="mt-1 list-disc space-y-1 pl-5 text-small text-secondary">
          <li>{t("profile.uninstall.removes.program")}</li>
          <li>{t("profile.uninstall.removes.state")}</li>
          <li>{t("profile.uninstall.removes.integration")}</li>
        </ul>

        <label className="mt-4 flex items-start gap-2 text-small text-primary">
          <input
            type="checkbox"
            className="mt-1"
            checked={deleteData}
            onChange={(event) => setDeleteData(event.target.checked)}
            data-testid="uninstall-delete-data"
          />
          <span>{t("profile.uninstall.deleteDataLabel")}</span>
        </label>
        {deleteData && (
          <p
            role="alert"
            className="mt-2 rounded-lg border border-status-error/30 bg-status-error/10 px-3 py-2 text-small text-status-error"
            data-testid="uninstall-delete-warning"
          >
            {t("profile.uninstall.deleteDataWarning", { path: dataPath })}
          </p>
        )}

        {error && (
          <p
            role="alert"
            className="mt-3 text-small text-status-error"
            data-testid="uninstall-error"
          >
            {error}
          </p>
        )}

        <div className="mt-4">
          <Button
            variant="danger"
            size="sm"
            disabled={busy}
            onClick={() => {
              setError(null);
              setConfirmOpen(true);
            }}
            data-testid="uninstall-open-confirm"
          >
            <Icon name="trash" size={16} />
            {t("profile.uninstall.button")}
          </Button>
        </div>
      </section>

      {confirmOpen && (
        <ConfirmDialog
          title={t("profile.uninstall.confirmTitle")}
          message={
            deleteData
              ? t("profile.uninstall.confirmDelete", { path: dataPath })
              : t("profile.uninstall.confirmKeep", { path: dataPath })
          }
          confirmLabel={t("profile.uninstall.confirmButton")}
          confirmVariant="danger"
          isBusy={busy}
          error={error}
          onConfirm={() => void confirm()}
          onClose={() => setConfirmOpen(false)}
        />
      )}
    </div>
  );
}

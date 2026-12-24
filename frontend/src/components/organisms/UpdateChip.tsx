import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { getAppConfig } from "@/api/config";
import type { UpdateStatus } from "@/api/types";
import { Button } from "@/components/atoms/Button";
import { Icon } from "@/components/atoms/Icon";
import { UpdateApplyLayer } from "@/components/organisms/UpdateApplyLayer";
import { useAppLanguage } from "@/hooks/useAppLanguage";
import { useUpdateApply } from "@/hooks/useUpdateApply";
import { cn } from "@/lib/utils";
import {
  fetchUpdateStatusCached,
  readCachedUpdateStatus,
} from "@/lib/updateStatusCache";

/** Display versions without local build metadata (which is long). */
function shortVersion(version: string): string {
  return version.split("+")[0];
}

/**
 * Global update chip in the Navbar (v1).
 *
 * Cheap ambient check: reads the installed version from app metadata and the
 * advisory channel status once on open and again on focus/visibility after the
 * cache TTL — no timers/polling. Silent when both reads fail. When an update is
 * offered it opens a small popover with the installed/available versions and
 * the same confirmed apply flow as Perfil → Actualizaciones.
 */
export function UpdateChip() {
  const { t } = useAppLanguage();
  const navigate = useNavigate();
  const [installed, setInstalled] = useState<string | null>(null);
  const [status, setStatus] = useState<UpdateStatus | null>(() =>
    readCachedUpdateStatus(),
  );
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  const mountedRef = useRef(true);

  const updateApply = useUpdateApply({
    onServedVersion: (version) => {
      if (mountedRef.current) setInstalled(version);
    },
  });
  const { applyNotice, requestApply } = updateApply;

  const refresh = useCallback(async () => {
    try {
      const config = await getAppConfig();
      if (mountedRef.current) setInstalled(config.app_version);
    } catch {
      // Metadata hiccup: keep the last known installed version.
    }
    const next = await fetchUpdateStatusCached();
    if (mountedRef.current && next) setStatus(next);
  }, []);

  useEffect(() => {
    mountedRef.current = true;
    void refresh();
    const revalidate = () => {
      if (document.visibilityState === "visible") void refresh();
    };
    const onPageShow = (event: PageTransitionEvent) => {
      if (event.persisted) void refresh();
    };
    document.addEventListener("visibilitychange", revalidate);
    window.addEventListener("focus", revalidate);
    window.addEventListener("pageshow", onPageShow);
    return () => {
      mountedRef.current = false;
      document.removeEventListener("visibilitychange", revalidate);
      window.removeEventListener("focus", revalidate);
      window.removeEventListener("pageshow", onPageShow);
    };
  }, [refresh]);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (event: MouseEvent) => {
      if (
        rootRef.current &&
        !rootRef.current.contains(event.target as Node)
      ) {
        setOpen(false);
      }
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  const installedVersion = installed ?? status?.current_version ?? null;
  const installedLabel = installedVersion
    ? `v${shortVersion(installedVersion)}`
    : null;

  if (!installedVersion && !status) return null;

  const updateAvailable = Boolean(
    status?.update_available &&
      status.latest &&
      installedVersion !== status.latest,
  );
  const latestShort = status?.latest ? shortVersion(status.latest) : null;
  const ariaLabel = updateAvailable
    ? t("update.chip.availableAria", {
        installed: installedVersion ?? "",
        latest: status?.latest ?? "",
      })
    : t("update.chip.versionAria", {
        version: installedVersion ?? t("profile.updates.versionUnknown"),
      });

  return (
    <div ref={rootRef} className="relative hidden lg:block">
      <button
        type="button"
        onClick={() => setOpen((current) => !current)}
        aria-label={ariaLabel}
        aria-haspopup="dialog"
        aria-expanded={open}
        title={ariaLabel}
        data-testid="update-chip"
        className={cn(
          "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium transition-colors",
          "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-action/50",
          updateAvailable
            ? "border-action/40 bg-action/10 text-action hover:border-action/70 hover:bg-action/20"
            : "border-edge bg-surface-raised text-muted hover:border-action/50 hover:text-primary",
        )}
      >
        {updateAvailable ? (
          <>
            <Icon name="download" size={12} />
            <span>
              {t("update.chip.available", { version: latestShort ?? "" })}
            </span>
          </>
        ) : (
          <span>{installedLabel ?? t("profile.updates.versionUnknown")}</span>
        )}
      </button>

      {open && (
        <div
          role="dialog"
          aria-label={t("profile.updates.panelTitle")}
          className="absolute right-0 top-full z-50 mt-2 w-72 rounded-lg border border-edge bg-surface-raised p-3 shadow-lg"
        >
          <div className="flex items-start justify-between gap-2">
            <p className="font-heading text-small font-medium text-primary">
              {t("profile.updates.panelTitle")}
            </p>
            <button
              type="button"
              onClick={() => setOpen(false)}
              aria-label={t("common.close")}
              className="flex h-5 w-5 items-center justify-center rounded text-muted transition-colors hover:bg-surface-hover hover:text-primary"
            >
              <Icon name="close" size={12} />
            </button>
          </div>

          <dl className="mt-2 space-y-1.5 text-xs">
            <div className="flex items-start justify-between gap-3">
              <dt className="text-muted">{t("profile.updates.currentVersion")}</dt>
              <dd className="break-all text-right font-medium text-primary">
                {installedVersion ?? t("profile.updates.versionUnknown")}
              </dd>
            </div>
            {updateAvailable && (
              <div className="flex items-start justify-between gap-3 text-action">
                <dt>{t("update.popover.available")}</dt>
                <dd className="text-right font-medium">{status?.latest}</dd>
              </div>
            )}
          </dl>

          {!updateAvailable && status && !status.advisory_unavailable && (
            <p className="mt-2 flex items-center gap-1.5 text-xs text-muted">
              <Icon name="check" size={12} className="text-status-success" />
              {t("profile.updates.upToDate")}
            </p>
          )}

          {updateAvailable && (
            <Button
              size="sm"
              className="mt-3 w-full"
              onClick={requestApply}
            >
              <Icon name="download" size={14} />
              {t("profile.updates.apply")}
            </Button>
          )}

          {applyNotice && (
            <p role="alert" className="mt-2 text-xs text-status-error">
              {applyNotice}
            </p>
          )}

          <button
            type="button"
            onClick={() => {
              setOpen(false);
              navigate("/perfil?tab=actualizaciones");
            }}
            className="mt-3 w-full text-center text-xs text-muted underline underline-offset-2 hover:text-primary"
          >
            {t("update.popover.seeInProfile")}
          </button>
        </div>
      )}

      <UpdateApplyLayer
        flow={updateApply}
        currentVersion={installedVersion}
        targetVersion={status?.latest ?? null}
      />
    </div>
  );
}

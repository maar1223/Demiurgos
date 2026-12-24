import { useCallback, useEffect, useState } from "react";
import { Button } from "@/components/atoms/Button";
import { Icon } from "@/components/atoms/Icon";
import { Spinner } from "@/components/atoms/Spinner";
import { getAppConfig } from "@/api/config";
import { getUpdateStatus, setUpdateChannel } from "@/api/updates";
import { getBugReportReleases } from "@/api/bugReports";
import { UpdateApplyLayer } from "@/components/organisms/UpdateApplyLayer";
import type { UpdateChannel, UpdateStatus } from "@/api/types";
import { useAppLanguage } from "@/hooks/useAppLanguage";
import { useUpdateApply } from "@/hooks/useUpdateApply";
import { describeUpdateError } from "@/lib/updateApply";
import { cn } from "@/lib/utils";
import {
  matchReleasedReports,
  readSubmittedReports,
  type FixedReport,
} from "@/lib/bugReportHistory";

export { shouldReloadAfterApply } from "@/lib/updateApply";

/** Selectable channels in display order. The wire value doubles as the label
 *  key suffix: it is the server-owned contract (`"Estable"` is the fresh-install
 *  default), while the rendered label is plain language ("Recomendado",
 *  "Anticipado"). Never show the wire value to the user. */
const CHANNELS: UpdateChannel[] = ["Estable", "Beta"];

const CHANNEL_LABEL_KEY = {
  Estable: "profile.updates.channel.estable",
  Beta: "profile.updates.channel.beta",
} as const;

/**
 * Perfil → Actualizaciones — update panel (v1).
 *
 * Manual-only by design (spec: "Read-only frontend update panel"): the panel
 * runs NO timer/polling for checks. It reads the app's own metadata once on
 * mount to display the running version. Every check/channel/apply call is
 * driven by an explicit action — the "Buscar actualizaciones"
 * button (GET status), the channel selector (PUT channel), and the
 * "Instalar y reiniciar" apply flow. The status payload is advisory and
 * display-only. The apply flow mirrors the Navbar restart flow: confirmation
 * dialog → logout FIRST → apply dispatch (90s timeout) → full-screen
 * transition overlay polling until the stack is back.
 */
/** The post-apply reload is version-gated: the old backend stays up while the
 *  installer runs, so a 200 from the same version is not success. */
export function UpdateSection() {
  const { t } = useAppLanguage();

  const [status, setStatus] = useState<UpdateStatus | null>(null);
  // Running version for the render-time display, read once from the app's own
  // metadata (`GET /api/config.app_version`). This is NOT the update check:
  // the check stays manual-only (spec: no background/polling request).
  const [appVersion, setAppVersion] = useState<string | null>(null);
  // Reports this install sent that a released version fixed (S12). The list is
  // matched locally, so the relay never learns who reported what.
  const [fixedReports, setFixedReports] = useState<FixedReport[]>([]);
  // The server owns the default channel ("Estable" on a fresh install). The
  // selector starts from that documented default and mirrors whatever the last
  // status read reported.
  const [channel, setChannel] = useState<UpdateChannel>("Estable");
  const [checking, setChecking] = useState(false);
  const [checkError, setCheckError] = useState<string | null>(null);
  const [savingChannel, setSavingChannel] = useState(false);
  const [channelError, setChannelError] = useState<string | null>(null);

  // Apply flow (mirrors Navbar restart): dialog -> logout -> POST -> overlay.
  const updateApply = useUpdateApply({
    onServedVersion: (version) => setAppVersion(version),
  });
  const { applyNotice, requestApply } = updateApply;

  // Released fixes: one read on mount, matching the ids this install kept.
  useEffect(() => {
    let active = true;
    void (async () => {
      try {
        const { releases } = await getBugReportReleases();
        if (active) {
          setFixedReports(matchReleasedReports(readSubmittedReports(), releases));
        }
      } catch {
        // The notice is an extra, never a blocker: a relay hiccup leaves the
        // panel working and simply shows nothing.
        if (active) setFixedReports([]);
      }
    })();
    return () => {
      active = false;
    };
  }, []);

  // Render-time version: the live app metadata. This is the authoritative
  // RUNNING version (the server reads it from the running process), so it is
  // re-read whenever the panel becomes visible again: the updater restarts the
  // stack underneath an open page, and a version captured once at mount would
  // keep showing the previous install after that restart.
  const refreshAppVersion = useCallback(async () => {
    try {
      const config = await getAppConfig();
      setAppVersion(config.app_version);
    } catch {
      // Keep the last known value: a metadata hiccup must never crash the panel
      // nor invent a version.
    }
  }, []);

  useEffect(() => {
    void refreshAppVersion();
  }, [refreshAppVersion]);

  useEffect(() => {
    // Recovering focus/visibility (including a bfcache restore) revalidates the
    // installed version. This is metadata, not the advisory update check: the
    // check stays manual-only.
    const revalidate = () => {
      if (document.visibilityState === "visible") void refreshAppVersion();
    };
    const onPageShow = (event: PageTransitionEvent) => {
      if (event.persisted) void refreshAppVersion();
    };
    document.addEventListener("visibilitychange", revalidate);
    window.addEventListener("focus", revalidate);
    window.addEventListener("pageshow", onPageShow);
    return () => {
      document.removeEventListener("visibilitychange", revalidate);
      window.removeEventListener("focus", revalidate);
      window.removeEventListener("pageshow", onPageShow);
    };
  }, [refreshAppVersion]);

  const check = useCallback(() => {
    setChecking(true);
    setCheckError(null);
    void getUpdateStatus()
      .then((next) => {
        setStatus(next);
        setChannel(next.channel);
      })
      .catch((cause: unknown) => {
        setCheckError(
          describeUpdateError(cause, t("profile.updates.checkError")),
        );
      })
      .finally(() => setChecking(false));
  }, [t]);

  const selectChannel = useCallback(
    (next: UpdateChannel) => {
      if (next === channel || savingChannel) return;
      const previous = channel;
      // Optimistic: reflect the choice immediately, revert on rejection.
      setChannel(next);
      setSavingChannel(true);
      setChannelError(null);
      void setUpdateChannel(next)
        .then((result) => setChannel(result.channel))
        .catch((cause: unknown) => {
          setChannel(previous);
          setChannelError(
            describeUpdateError(cause, t("profile.updates.channelError")),
          );
        })
        .finally(() => setSavingChannel(false));
    },
    [channel, savingChannel, t],
  );

  return (
    <section
      aria-labelledby="profile-updates-panel-title"
      className="rounded-lg border border-edge bg-surface-raised p-4"
    >
      <h3
        id="profile-updates-panel-title"
        className="font-heading text-body text-primary"
      >
        {t("profile.updates.panelTitle")}
      </h3>
      <p className="mt-1 text-small text-muted">{t("profile.updates.manualHint")}</p>

      <dl className="mt-4 grid grid-cols-1 gap-3">
        <div>
          <dt className="text-small text-muted">
            {t("profile.updates.currentVersion")}
          </dt>
          <dd className="font-medium text-primary" data-testid="update-current-version">
            {appVersion ??
              status?.current_version ??
              t("profile.updates.versionUnknown")}
          </dd>
        </div>
      </dl>

      {fixedReports.length > 0 && (
        <div
          className="mt-4 rounded-lg border border-edge bg-surface p-3"
          data-testid="updates-fixed-reports"
        >
          <p className="text-small font-medium text-primary">
            {t("profile.updates.fixedTitle")}
          </p>
          <ul className="mt-1 flex flex-col gap-1 text-small text-muted">
            {fixedReports.map((report) => (
              <li key={report.id} data-testid="updates-fixed-report">
                {t("profile.updates.fixedIn", {
                  id: report.id.slice(0, 8),
                  version: report.version,
                })}
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="mt-4">
        <span className="text-small text-muted" id="profile-updates-channel-label">
          {t("profile.updates.channelLabel")}
        </span>
        <div
          role="radiogroup"
          aria-labelledby="profile-updates-channel-label"
          className="mt-2 flex flex-wrap gap-2"
        >
          {CHANNELS.map((option) => {
            const active = option === channel;
            return (
              <button
                key={option}
                type="button"
                role="radio"
                aria-checked={active}
                disabled={savingChannel}
                onClick={() => selectChannel(option)}
                className={cn(
                  "rounded-lg border px-3 py-1.5 text-small transition-colors",
                  "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-action/50",
                  "disabled:cursor-not-allowed disabled:opacity-50",
                  active
                    ? "border-action bg-action text-action-text"
                    : "border-edge bg-surface text-primary hover:bg-surface-hover",
                )}
              >
                {t(CHANNEL_LABEL_KEY[option])}
              </button>
            );
          })}
        </div>
        {channelError && (
          <p role="alert" className="mt-2 text-small text-status-error">
            {channelError}
          </p>
        )}
      </div>

      <div className="mt-4">
        <Button onClick={check} disabled={checking}>
          {checking ? <Spinner size="sm" /> : <Icon name="download" size={16} />}
          {checking ? t("profile.updates.checking") : t("profile.updates.check")}
        </Button>
      </div>

      {checkError && (
        <p role="alert" className="mt-3 text-small text-status-error">
          {checkError}
        </p>
      )}

      {status && !checkError && (
        <div className="mt-4 rounded-lg border border-edge bg-surface p-3">
          {status.advisory_unavailable ? (
            <p className="text-small text-muted">
              {t("profile.updates.advisoryUnavailable")}
            </p>
          ) : status.update_available ? (
            <>
              <p className="flex items-center gap-2 text-small text-primary">
                <Icon name="download" size={16} className="text-action" />
                {t("profile.updates.available", { version: status.latest ?? "" })}
              </p>
              <Button onClick={requestApply} className="mt-3">
                <Icon name="download" size={16} />
                {t("profile.updates.apply")}
              </Button>
            </>
          ) : (
            <p className="flex items-center gap-2 text-small text-muted">
              <Icon name="check" size={16} className="text-status-success" />
              {t("profile.updates.upToDate")}
            </p>
          )}
        </div>
      )}

      {applyNotice && (
        <p role="alert" className="mt-3 text-small text-status-error">
          {applyNotice}
        </p>
      )}

      {/* Apply confirmation + full-screen transition overlay while the
          installer runs and the backend restarts. */}
      <UpdateApplyLayer
        flow={updateApply}
        currentVersion={appVersion ?? status?.current_version ?? null}
        targetVersion={status?.latest ?? null}
      />
    </section>
  );
}

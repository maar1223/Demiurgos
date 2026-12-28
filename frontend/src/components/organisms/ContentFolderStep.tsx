import { FormEvent, useEffect, useRef, useState } from "react";
import {
  commitContentFolderStep,
  getContentRoot,
  setContentRoot,
} from "@/api/contentRoot";
import type { ContentRootInfo } from "@/api/contentRoot";
import {
  getAuthStatus,
  startLocalDevSession,
  systemControlAction,
} from "@/api/wiki";
import { Button } from "@/components/atoms/Button";
import { Icon } from "@/components/atoms/Icon";
import { Spinner } from "@/components/atoms/Spinner";
import { ErrorBanner } from "@/components/organisms/ErrorBanner";
import { useAppLanguage } from "@/hooks/useAppLanguage";
import { reloadPage } from "@/lib/reloadPage";

/**
 * Onboarding step 3 — where the author's worlds live.
 *
 * Shows the folder the app is USING (not a promise), how many worlds it holds
 * and how much room is left, and lets the author change it. Changing it writes
 * the data-root pointer, which moves no bytes and cannot rebind the running
 * process: the step then asks for a restart instead of continuing, because
 * creating the first world now would land it in the folder the app booted with.
 *
 * The folder is never silent: `env` origin means the environment pins it and the
 * change form is not offered.
 */

/** Bytes as a short human figure; `null` never invents a number. */
export function formatBytes(bytes: number | null | undefined): string {
  if (typeof bytes !== "number" || !Number.isFinite(bytes) || bytes < 0) {
    return "—";
  }
  const units = ["B", "KB", "MB", "GB", "TB"];
  let value = bytes;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  const rounded =
    unit === 0 || value >= 100
      ? String(Math.round(value))
      : value.toFixed(1).replace(/\.0$/, "");
  return `${rounded} ${units[unit]}`;
}

function messageOf(error: unknown): string {
  const detail = (error as { detail?: unknown })?.detail;
  if (typeof detail === "string" && detail) return detail;
  if (error instanceof Error && error.message) return error.message;
  return String(error);
}

/**
 * GET /api/data-root is principal-gated. A direct load or the in-app restart
 * can land on onboarding without the loopback local-dev session (the route no
 * longer depends on visiting a gated page first), so on a 401 bootstrap the
 * local-dev session once and retry before surfacing the error.
 */
async function fetchContentRootWithSession(): Promise<ContentRootInfo> {
  try {
    return await getContentRoot();
  } catch (failure) {
    if ((failure as { status?: number }).status !== 401) throw failure;
    await startLocalDevSession();
    return await getContentRoot();
  }
}

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

export function ContentFolderStep({ onDone }: { onDone: () => void }) {
  const { t } = useAppLanguage();
  const [info, setInfo] = useState<ContentRootInfo | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState("");
  const [restart, setRestart] = useState(false);
  const [restarting, setRestarting] = useState(false);
  const [restartError, setRestartError] = useState<string | null>(null);
  const aliveRef = useRef(true);

  const applyPayload = (payload: ContentRootInfo) => {
    setInfo(payload);
    setRestart(payload.pending_restart);
  };

  useEffect(() => {
    let alive = true;
    void fetchContentRootWithSession()
      .then((payload) => {
        if (alive) applyPayload(payload);
      })
      .catch((failure) => alive && setError(messageOf(failure)))
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
      aliveRef.current = false;
    };
  }, []);

  /** Retry from the error banner: really re-fetches instead of hiding the error. */
  const reloadInfo = async () => {
    setLoading(true);
    setError(null);
    try {
      applyPayload(await fetchContentRootWithSession());
    } catch (failure) {
      setError(messageOf(failure));
    } finally {
      setLoading(false);
    }
  };

  /** Dispatch the restart, wait for the API to come back, then reload onto the new folder. */
  const restartApp = async () => {
    setRestarting(true);
    setRestartError(null);
    try {
      await systemControlAction("restart");
    } catch (failure) {
      setRestarting(false);
      setRestartError(messageOf(failure) || t("onboarding.folder.restartFailed"));
      return;
    }
    // The launcher stops the API and starts it again; wait for the window in
    // which it goes down and poll until it answers, then reload the page so the
    // app boots on the newly recorded folder.
    await sleep(2500);
    for (let attempt = 0; attempt < 30 && aliveRef.current; attempt += 1) {
      try {
        await getAuthStatus();
        if (!aliveRef.current) return;
        reloadPage();
        return;
      } catch {
        await sleep(2000);
      }
    }
    if (!aliveRef.current) return;
    setRestarting(false);
    setRestartError(t("onboarding.folder.restartTimeout"));
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const chosen = draft.trim();
    if (!chosen) return;
    setBusy(true);
    setError(null);
    try {
      const payload = await setContentRoot(chosen);
      setInfo(payload);
      setEditing(false);
      setRestart(Boolean(payload.restart_required) || payload.pending_restart);
    } catch (failure) {
      setError(messageOf(failure));
    } finally {
      setBusy(false);
    }
  };

  const accept = async () => {
    setBusy(true);
    setError(null);
    try {
      await commitContentFolderStep();
      onDone();
    } catch (failure) {
      setError(messageOf(failure));
    } finally {
      setBusy(false);
    }
  };

  if (loading) {
    return (
      <div className="mt-8 flex justify-center" data-testid="content-folder-loading">
        <Spinner />
      </div>
    );
  }

  // `pinned` is the server's verdict: the shipped launchers export
  // DEMIURGOS_DATA_ROOT from the pointer, so origin "env" alone means nothing.
  const pinnedByEnv = info?.pinned === true;
  const unusable = info !== null && !info.usable;

  if (restart) {
    return (
      <div>
        <p className="mb-3 flex items-center gap-2 text-xs font-semibold uppercase tracking-widest text-action">
          <span className="h-1.5 w-1.5 rounded-full bg-action" aria-hidden="true" />
          {t("onboarding.folder.eyebrow")}
        </p>
        <h1 className="font-heading text-h2 text-primary">
          {t("onboarding.folder.restartTitle")}
        </h1>
        <p className="mt-2.5 max-w-[62ch] text-body text-muted">
          {t("onboarding.folder.restartLead")}
        </p>
        <div className="mt-6 rounded-xl border border-edge bg-surface-raised p-5 shadow-sm">
          <div className="mb-3 flex flex-col gap-1 rounded-lg border border-edge bg-surface px-3.5 py-3">
            <span className="text-xs uppercase tracking-wider text-muted">
              {t("onboarding.folder.restartPathLabel")}
            </span>
            <code
              className="break-all bg-transparent p-0 font-mono text-small text-primary"
              data-testid="content-folder-path"
            >
              {info?.recorded_path ?? info?.path ?? t("onboarding.folder.unconfigured")}
            </code>
          </div>
          <p className="text-small text-muted">{t("onboarding.folder.restartHint")}</p>
          <p
            className="mt-4 text-small text-primary"
            role="alert"
            data-testid="content-folder-restart"
          >
            {t("onboarding.folder.restartRequired")}
          </p>
          {restartError && (
            <div className="mt-4">
              <ErrorBanner
                message={restartError}
                onRetry={() => setRestartError(null)}
              />
            </div>
          )}
          {restarting && (
            <p className="mt-3 text-small text-muted">
              {t("onboarding.folder.restartingHint")}
            </p>
          )}
          <div className="mt-5 flex justify-end">
            <Button
              type="button"
              variant="primary"
              disabled={restarting}
              onClick={() => void restartApp()}
            >
              {restarting
                ? t("onboarding.folder.restarting")
                : t("onboarding.folder.restartAction")}
            </Button>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div>
      <p className="mb-3 flex items-center gap-2 text-xs font-semibold uppercase tracking-widest text-action">
        <span className="h-1.5 w-1.5 rounded-full bg-action" aria-hidden="true" />
        {t("onboarding.folder.eyebrow")}
      </p>
      <h1 className="font-heading text-h2 text-primary">
        {t("onboarding.folder.title")}
      </h1>
      <p className="mt-2.5 max-w-[62ch] text-body text-muted">
        {t("onboarding.folder.intro")}
      </p>

      <div className="mt-6 rounded-xl border border-edge bg-surface-raised p-5 shadow-sm">
        <div className="mb-3 flex flex-wrap items-center gap-2.5 rounded-lg border border-edge bg-surface px-3.5 py-3">
          <span className="text-action">
            <Icon name="folder" size={18} />
          </span>
          <code
            className="min-w-0 flex-1 break-all bg-transparent p-0 font-mono text-small text-primary"
            data-testid="content-folder-path"
          >
            {info?.path ?? t("onboarding.folder.unconfigured")}
          </code>
          <span className="shrink-0 rounded-full border border-status-success bg-status-success/10 px-2.5 py-0.5 text-xs font-semibold text-status-success">
            {t("onboarding.folder.recommended")}
          </span>
        </div>

        <div className="mb-3 flex flex-wrap gap-6">
          <div className="flex flex-col">
            <strong
              className="font-heading text-body font-semibold text-primary"
              data-testid="content-folder-worlds"
            >
              {info?.worlds ?? 0}
            </strong>
            <span className="text-xs text-muted">{t("onboarding.folder.worlds")}</span>
          </div>
          <div className="flex flex-col">
            <strong
              className="font-heading text-body font-semibold text-primary"
              data-testid="content-folder-free"
            >
              {formatBytes(info?.disk.free_bytes)}
            </strong>
            <span className="text-xs text-muted">{t("onboarding.folder.free")}</span>
          </div>
          <div className="flex flex-col">
            <strong className="font-heading text-body font-semibold text-primary">
              {t("onboarding.folder.readWrite")}
            </strong>
            <span className="text-xs text-muted">
              {t("onboarding.folder.permissions")}
            </span>
          </div>
        </div>

        <p className="text-small text-muted">{t("onboarding.folder.help")}</p>

        {pinnedByEnv && (
          <p
            className="mt-4 text-small text-muted"
            data-testid="content-folder-env"
          >
            {t("onboarding.folder.pinnedByEnv", {
              env: info?.path ?? "—",
              recorded: info?.recorded_path ?? "—",
            })}
          </p>
        )}
        {unusable && (
          <p
            className="mt-4 text-small text-status-error"
            data-testid="content-folder-unusable"
          >
            {info?.warning ?? info?.reason ?? t("onboarding.folder.unusable")}
          </p>
        )}

        {error && (
          <div className="mt-4">
            <ErrorBanner message={error} onRetry={() => void reloadInfo()} />
          </div>
        )}

        {editing ? (
          <form
            className="mt-4 space-y-2 border-t border-edge pt-4"
            onSubmit={submit}
          >
            <label
              className="block text-small font-semibold text-primary"
              htmlFor="content-folder-input"
            >
              {t("onboarding.folder.newPath")}
            </label>
            <input
              id="content-folder-input"
              className="w-full rounded-lg border border-edge bg-surface px-3 py-2 font-mono text-small text-primary focus:border-icon-muted focus:outline-none"
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              placeholder={t("onboarding.folder.newPathPlaceholder")}
              spellCheck={false}
              autoComplete="off"
            />
            <div className="flex justify-end gap-2">
              <Button
                type="button"
                variant="ghost"
                onClick={() => {
                  setEditing(false);
                  setError(null);
                }}
              >
                {t("common.cancel")}
              </Button>
              <Button type="submit" variant="primary" disabled={busy || !draft.trim()}>
                {t("onboarding.folder.save")}
              </Button>
            </div>
          </form>
        ) : (
          <div className="mt-5 flex items-center justify-between gap-2">
            {!pinnedByEnv ? (
              <Button
                type="button"
                variant="secondary"
                onClick={() => {
                  setDraft(info?.path ?? "");
                  setEditing(true);
                }}
              >
                {t("onboarding.folder.change")}
              </Button>
            ) : (
              <span />
            )}
            <Button type="button" variant="primary" disabled={busy} onClick={() => void accept()}>
              {t("onboarding.folder.accept")}
              <Icon name="chevron-right" size={16} />
            </Button>
          </div>
        )}
      </div>
    </div>
  );
}

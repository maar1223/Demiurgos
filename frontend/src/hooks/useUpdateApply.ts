import { useCallback, useEffect, useRef, useState } from "react";
import { getAppConfig } from "@/api/config";
import { applyUpdate } from "@/api/updates";
import { ApiError } from "@/api/types";
import { useAppLanguage } from "@/hooks/useAppLanguage";
import { reloadPage } from "@/lib/reloadPage";
import {
  clearPendingBaseline,
  describeUpdateError,
  readPendingBaseline,
  shouldReloadAfterApply,
  writePendingBaseline,
} from "@/lib/updateApply";

/**
 * Install flow for the in-app updater (confirmation dialog → apply dispatch →
 * full-screen transition overlay polling until the restarted stack serves the
 * new version). Shared by Perfil → Actualizaciones and the global update chip
 * so both surfaces run the exact same version-gated reload logic.
 */
export interface UpdateApplyFlow {
  applyOpen: boolean;
  applyBusy: boolean;
  applyError: string | null;
  applying: boolean;
  applyNotice: string | null;
  requestApply: () => void;
  closeApply: () => void;
  confirmApply: (currentVersion: string | null) => Promise<void>;
}

export function useUpdateApply(options?: {
  /** Called with the served version observed while polling after an apply. */
  onServedVersion?: (version: string) => void;
}): UpdateApplyFlow {
  const { t } = useAppLanguage();
  const onServedVersionRef = useRef(options?.onServedVersion);
  onServedVersionRef.current = options?.onServedVersion;

  const [applyOpen, setApplyOpen] = useState(false);
  const [applyBusy, setApplyBusy] = useState(false);
  const [applyError, setApplyError] = useState<string | null>(null);
  // Resume the post-apply poll after a reload forced by the session/login
  // reset (the installer clears the session before restarting the stack).
  const [applying, setApplying] = useState<boolean>(
    () => readPendingBaseline().pending,
  );
  const [applyNotice, setApplyNotice] = useState<string | null>(null);
  // Version the stack served when the apply was confirmed. The post-apply
  // poll reloads only when the served version actually changes; the old
  // backend answering with the same version must never look like success.
  const applyBaselineRef = useRef<string | null>(
    readPendingBaseline().baseline,
  );

  /** Open the apply confirmation dialog with a fresh error state. */
  const requestApply = useCallback(() => {
    setApplyError(null);
    setApplyNotice(null);
    setApplyOpen(true);
  }, []);

  /** Cancel/close must stop the busy state — never leave the dialog stuck. */
  const closeApply = useCallback(() => {
    setApplyOpen(false);
    setApplyBusy(false);
    setApplyError(null);
  }, []);

  /** Confirmed apply: dispatch while authenticated, then show the overlay. */
  const confirmApply = useCallback(
    async (currentVersion: string | null) => {
      setApplyBusy(true);
      setApplyError(null);
      applyBaselineRef.current = currentVersion;
      // Persist BEFORE dispatch: the accepted apply clears the session and the
      // page can reload (login) before this task resumes; the poll must still
      // know which served version to wait past.
      writePendingBaseline(currentVersion);
      try {
        // Session safety (spec 'Local session is logged out before apply'): the
        // installer restarts the whole stack, so no session may survive it. The
        // server clears it as part of the accepted apply — the request that
        // authorizes the install must still carry its session, so the client
        // must NOT log out first (that request would fail closed with 401).
        try {
          await applyUpdate();
        } catch (cause: unknown) {
          // A dropped connection (status 0) means the installer killed the
          // backend mid-dispatch — the EXPECTED outcome once the apply starts.
          if (!(cause instanceof ApiError && cause.status === 0)) {
            clearPendingBaseline();
            setApplyError(
              describeUpdateError(cause, t("profile.updates.applyError")),
            );
            return;
          }
        }
        // Accepted (or connection dropped mid-install): close the dialog and
        // show a blocking screen until the stack comes back.
        setApplyOpen(false);
        setApplying(true);
      } catch (cause: unknown) {
        clearPendingBaseline();
        setApplyError(
          describeUpdateError(cause, t("profile.updates.applyError")),
        );
      } finally {
        setApplyBusy(false);
      }
    },
    [t],
  );

  // After an accepted apply the backend goes down (install) and comes back
  // (restart) with the new version. Poll a lightweight endpoint until it
  // responds, then reload the page automatically (mirrors Navbar restart).
  useEffect(() => {
    if (!applying) return;
    let attempts = 0;
    const timer = window.setInterval(async () => {
      attempts += 1;
      try {
        const config = await getAppConfig();
        // Reflect the served version even if this wrapper cannot reload: the
        // panel must never claim the previous install is still running.
        onServedVersionRef.current?.(config.app_version);
        // Reload only when the served version changed. The backend stays up
        // during the install (same version) and restarts at the end; a reload
        // on the old version would report a false success.
        if (
          shouldReloadAfterApply(
            applyBaselineRef.current,
            config.app_version,
          )
        ) {
          window.clearInterval(timer);
          clearPendingBaseline();
          reloadPage();
          return;
        }
      } catch {
        // The backend is down for the restart: keep polling.
      }
      // An install can legitimately take minutes; wait before giving up.
      if (attempts > 150) {
        window.clearInterval(timer);
        clearPendingBaseline();
        setApplying(false);
        setApplyNotice(t("profile.updates.applyServerDown"));
      }
    }, 2000);
    return () => window.clearInterval(timer);
  }, [applying, t]);

  return {
    applyOpen,
    applyBusy,
    applyError,
    applying,
    applyNotice,
    requestApply,
    closeApply,
    confirmApply,
  };
}

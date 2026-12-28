import { useEffect, useRef, useState } from "react";
import { getBackupStatus } from "@/api/backup";
import { getAssistantSettings } from "@/api/assistantSettings";
import { getAuthStatus } from "@/api/wiki";
import { CONFIG_STATUS_CHANGED_EVENT } from "@/lib/configStatusEvents";
import type {
  AssistantSettingsStatus,
  AuthSessionStatus,
  BackupStatus,
} from "@/api/types";

export interface ProfileStatus {
  /** Unified session status — identity (getAuthStatus). */
  auth: AuthSessionStatus | null;
  /** Honest local-write card state (getBackupStatus). */
  backup: BackupStatus | null;
  /** Hermes assistant configuration metadata (getAssistantSettings). */
  assistant: AssistantSettingsStatus | null;
  /** True until all three sources settle. */
  isLoading: boolean;
}

/**
 * Loads the three read-only status sources the Perfil status header
 * summarizes (REQ-PIA-05): identity (`getAuthStatus`), backup
 * (`getBackupStatus`) and assistant (`getAssistantSettings`). All three are
 * existing endpoints — the header introduces no new backend data
 * (CON-PIA-01).
 *
 * Each source fails open: a rejected read leaves that slot `null` and never
 * blocks the other two, so one unavailable endpoint cannot take the header
 * down with it.
 *
 * The assistant runtime transitions asynchronously after a configuration save
 * or gateway restart. The hook re-reads on configuration events, focus and
 * visibility, and polls briefly while the assistant reports a non-active
 * configured state so the header moves to "Asistente activo" without a manual
 * reload (never claiming active before the server proves it).
 */
export function useProfileStatus(): ProfileStatus {
  const [auth, setAuth] = useState<AuthSessionStatus | null>(null);
  const [backup, setBackup] = useState<BackupStatus | null>(null);
  const [assistant, setAssistant] = useState<AssistantSettingsStatus | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const pendingPolls = useRef(0);

  useEffect(() => {
    let active = true;

    const load = async () => {
      const [nextAuth, nextBackup, nextAssistant] = await Promise.all([
        getAuthStatus().catch(() => null),
        getBackupStatus().catch(() => null),
        getAssistantSettings().catch(() => null),
      ]);
      if (!active) return;
      setAuth(nextAuth);
      setBackup(nextBackup);
      setAssistant(nextAssistant);
      setIsLoading(false);
    };

    void load();
    const onChanged = () => {
      pendingPolls.current = 0;
      void load();
    };
    const revalidate = () => {
      if (document.visibilityState === "visible") void load();
    };
    window.addEventListener(CONFIG_STATUS_CHANGED_EVENT, onChanged);
    window.addEventListener("focus", revalidate);
    document.addEventListener("visibilitychange", revalidate);
    return () => {
      active = false;
      window.removeEventListener(CONFIG_STATUS_CHANGED_EVENT, onChanged);
      window.removeEventListener("focus", revalidate);
      document.removeEventListener("visibilitychange", revalidate);
    };
  }, []);

  // While a configured assistant is not active yet (gateway restarting or
  // acceptance convergence pending), poll briefly until it turns active.
  const assistantPending = Boolean(
    assistant &&
      assistant.key_configured &&
      assistant.runtime_state !== "active",
  );
  useEffect(() => {
    if (!assistantPending) {
      pendingPolls.current = 0;
      return;
    }
    let alive = true;
    let timer: ReturnType<typeof setTimeout> | null = null;
    const poll = async () => {
      if (!alive) return;
      pendingPolls.current += 1;
      try {
        const next = await getAssistantSettings();
        if (!alive) return;
        if (next) setAssistant(next);
        if (next?.runtime_state === "active") return;
      } catch {
        // transient read failure: keep retrying within the bound
      }
      if (!alive) return;
      if (pendingPolls.current >= 15) return;
      timer = setTimeout(poll, 2000);
    };
    timer = setTimeout(poll, 2000);
    return () => {
      alive = false;
      if (timer !== null) clearTimeout(timer);
    };
  }, [assistantPending]);

  return { auth, backup, assistant, isLoading };
}

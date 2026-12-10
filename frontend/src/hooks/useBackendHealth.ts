import { useCallback, useEffect, useRef, useState } from "react";

/**
 * Steady-state backend monitor.
 *
 * SWR cannot answer "is the server alive?": its `revalidateOnReconnect` reacts
 * to the browser's online/offline event, and that event never fires when the
 * machine suspends and the API process dies — the network is still up, so the
 * tab keeps rendering cached data and looks healthy while every write fails.
 *
 * This hook polls a cheap endpoint instead, and probes immediately when the tab
 * becomes visible or focused, which is exactly the moment after a suspend.
 * Only consecutive failures flip the state, so one slow response is not an
 * outage.
 */

const POLL_MS = 5_000;
const PROBE_TIMEOUT_MS = 3_000;
const FAILURES_BEFORE_DOWN = 2;

async function probeOnce(): Promise<boolean> {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), PROBE_TIMEOUT_MS);
  try {
    const response = await fetch("/health", {
      method: "GET",
      cache: "no-store",
      credentials: "same-origin",
      signal: controller.signal,
    });
    return response.ok;
  } catch {
    return false;
  } finally {
    window.clearTimeout(timer);
  }
}

export interface BackendHealth {
  /** False only after consecutive failures: the server is not answering. */
  online: boolean;
  /** Probe right now; reloads the page when the server answers again. */
  retry: () => void;
}

export function useBackendHealth(): BackendHealth {
  const [online, setOnline] = useState(true);
  const failures = useRef(0);
  const mounted = useRef(true);

  const check = useCallback(async () => {
    const ok = await probeOnce();
    if (!mounted.current) return;
    if (ok) {
      failures.current = 0;
      setOnline((was) => {
        // Recovery after a real outage: reload so no stale state survives.
        if (!was) window.location.reload();
        return true;
      });
      return;
    }
    failures.current += 1;
    if (failures.current >= FAILURES_BEFORE_DOWN) setOnline(false);
  }, []);

  useEffect(() => {
    mounted.current = true;
    void check();
    const timer = window.setInterval(() => void check(), POLL_MS);

    // After a suspend the tab becomes visible/focused before anything else:
    // probe then instead of waiting for the next tick.
    const onVisible = () => {
      if (document.visibilityState === "visible") void check();
    };
    document.addEventListener("visibilitychange", onVisible);
    window.addEventListener("focus", onVisible);

    return () => {
      mounted.current = false;
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisible);
      window.removeEventListener("focus", onVisible);
    };
  }, [check]);

  return { online, retry: () => void check() };
}

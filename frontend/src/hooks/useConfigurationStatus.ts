import { useEffect, useState } from "react";
import { useLocation } from "react-router-dom";
import { getOnboardingStatus, getReadiness } from "@/api/onboarding";
import { cardState } from "@/pages/ConfigurationCenter";
import { CONFIG_STATUS_CHANGED_EVENT } from "@/lib/configStatusEvents";

export interface ConfigurationStatus {
  /** Optional capabilities still pending (assistant, telegram, backup). */
  pending: number;
  configured: number;
  total: number;
}

const OPTIONAL_CARD_KEYS = ["assistant", "telegram", "backup"] as const;

/**
 * Configuration-status data for the Navbar pill.
 *
 * Only reported once onboarding is completed AND the readiness snapshot is
 * available; any failure or an incomplete onboarding hides the pill (fail
 * open — the pill never invents a state). Card states go through the honest
 * `cardState` helper (ONB-3.1) so deferred cards never claim configured.
 *
 * The Navbar stays mounted across every gated route, so a snapshot fetched
 * once on mount goes stale as soon as the author configures a capability
 * (assistant, telegram, backup). The hook therefore re-reads on route/search
 * change, on tab focus/visibility, and when a configuration section reports a
 * successful save through {@link notifyConfigStatusChanged}.
 */
export function useConfigurationStatus(): ConfigurationStatus | null {
  const [status, setStatus] = useState<ConfigurationStatus | null>(null);
  const location = useLocation();

  useEffect(() => {
    let alive = true;
    let requestId = 0;
    const load = async () => {
      const current = ++requestId;
      try {
        const [onboarding, readiness] = await Promise.all([
          getOnboardingStatus(),
          getReadiness(),
        ]);
        if (!alive || current !== requestId) return;
        if (!onboarding.completed) {
          setStatus(null);
          return;
        }
        const configured = OPTIONAL_CARD_KEYS.filter(
          (key) => cardState(readiness.cards, key) === "configured",
        ).length;
        setStatus({
          configured,
          pending: OPTIONAL_CARD_KEYS.length - configured,
          total: OPTIONAL_CARD_KEYS.length,
        });
      } catch {
        if (alive && current === requestId) setStatus(null);
      }
    };
    void load();
    const onChanged = () => {
      void load();
    };
    const revalidate = () => {
      if (document.visibilityState === "visible") void load();
    };
    window.addEventListener(CONFIG_STATUS_CHANGED_EVENT, onChanged);
    window.addEventListener("focus", revalidate);
    document.addEventListener("visibilitychange", revalidate);
    return () => {
      alive = false;
      window.removeEventListener(CONFIG_STATUS_CHANGED_EVENT, onChanged);
      window.removeEventListener("focus", revalidate);
      document.removeEventListener("visibilitychange", revalidate);
    };
  }, [location.pathname, location.search]);

  return status;
}

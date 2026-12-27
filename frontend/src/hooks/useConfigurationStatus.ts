import { useEffect, useState } from "react";
import { getOnboardingStatus, getReadiness } from "@/api/onboarding";
import { cardState } from "@/pages/ConfigurationCenter";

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
 */
export function useConfigurationStatus(): ConfigurationStatus | null {
  const [status, setStatus] = useState<ConfigurationStatus | null>(null);

  useEffect(() => {
    let alive = true;
    void Promise.all([getOnboardingStatus(), getReadiness()])
      .then(([onboarding, readiness]) => {
        if (!alive) return;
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
      })
      .catch(() => {
        if (alive) setStatus(null);
      });
    return () => {
      alive = false;
    };
  }, []);

  return status;
}

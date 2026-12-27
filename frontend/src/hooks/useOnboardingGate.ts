import { useEffect, useState } from "react";
import { getOnboardingStatus } from "@/api/onboarding";
import { listWorlds } from "@/api/wiki";
import type { ExistingDataStatus } from "@/api/types";

export interface OnboardingGateState {
  loading: boolean;
  needsOnboarding: boolean;
  /** Author content exists on disk and the user still must answer the
   *  "data from a previous install" question (reinstall / reused folder). */
  needsExistingData: boolean;
  existingData: ExistingDataStatus | null;
}

/**
 * First-run gate (ONB-1.1): the app redirects to onboarding when onboarding is
 * not completed AND no world exists yet, or when author content is found on a
 * fresh install (reinstall) and the user has not answered what to do with it.
 *
 * An installation that already has a world and answered the question is
 * usable ("Listo para Trabajar" is satisfiable with local defaults) and must
 * never be forced back into onboarding. On fetch failure the gate fails open
 * to the normal app — this is a UX redirect, not a security boundary; the
 * security boundary is the server-side gated writes.
 */
export function useOnboardingGate(): OnboardingGateState {
  const [state, setState] = useState<OnboardingGateState>({
    loading: true,
    needsOnboarding: false,
    needsExistingData: false,
    existingData: null,
  });

  useEffect(() => {
    let active = true;
    void Promise.all([getOnboardingStatus(), listWorlds()])
      .then(([status, worlds]) => {
        if (!active) return;
        const existing = status.existing_data ?? null;
        setState({
          loading: false,
          needsOnboarding: !status.completed && worlds.length === 0,
          needsExistingData: existing?.needs_answer === true,
          existingData: existing,
        });
      })
      .catch(() => {
        if (!active) return;
        setState({
          loading: false,
          needsOnboarding: false,
          needsExistingData: false,
          existingData: null,
        });
      });
    return () => {
      active = false;
    };
  }, []);

  return state;
}

import {
  useCallback,
  useEffect,
  useSyncExternalStore,
} from "react";
import {
  useLocation,
  useNavigate,
  useNavigationType,
} from "react-router-dom";

/**
 * Router-history mirror for ficha navigation back/forward controls.
 *
 * The store records every history entry key the router visits. An in-app
 * `navigate(-1)` / `navigate(1)` lands on a key already in the list, so the
 * cursor moves instead of appending; any new push after going back drops the
 * discarded forward branch, matching browser history semantics. A `replace`
 * updates the current entry in place.
 *
 * The list lives at module scope because the Relaciones sidebar tab mounts
 * and unmounts while the tracker stays in the shared layout, so the buttons
 * always see history recorded while another tab was active.
 */

const MAX_ENTRIES = 100;

export interface FichaHistoryState {
  canBack: boolean;
  canForward: boolean;
}

let keys: string[] = [];
let cursor = -1;
let snapshot: FichaHistoryState = { canBack: false, canForward: false };
const listeners = new Set<() => void>();

function computeSnapshot(): FichaHistoryState {
  return {
    canBack: cursor > 0,
    canForward: cursor >= 0 && cursor < keys.length - 1,
  };
}

function publish(nextKeys: string[], nextCursor: number): void {
  keys = nextKeys;
  cursor = nextCursor;
  snapshot = computeSnapshot();
  for (const listener of listeners) listener();
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

function getSnapshot(): FichaHistoryState {
  return snapshot;
}

function recordLocation(
  key: string,
  action: "PUSH" | "POP" | "REPLACE",
): void {
  const existing = keys.indexOf(key);
  if (existing >= 0) {
    if (existing !== cursor) publish(keys, existing);
    return;
  }

  if (action === "REPLACE" && cursor >= 0) {
    const next = [...keys];
    next[cursor] = key;
    publish(next, cursor);
    return;
  }

  const next = [...keys.slice(0, cursor + 1), key];
  const trimmed =
    next.length > MAX_ENTRIES
      ? next.slice(next.length - MAX_ENTRIES)
      : next;
  publish(trimmed, trimmed.length - 1);
}

/**
 * Mount once in the shared layout to mirror every router location change.
 */
export function useTrackFichaHistory(): void {
  const location = useLocation();
  const navigationType = useNavigationType();

  useEffect(() => {
    recordLocation(location.key, navigationType);
  }, [location.key, location.pathname, location.search, navigationType]);
}

/**
 * Back/forward controls over the mirrored router history.
 */
export function useFichaHistory(): {
  canBack: boolean;
  canForward: boolean;
  goBack: () => void;
  goForward: () => void;
} {
  const navigate = useNavigate();
  const { canBack, canForward } = useSyncExternalStore(
    subscribe,
    getSnapshot,
    getSnapshot,
  );

  const goBack = useCallback(() => {
    if (canBack) navigate(-1);
  }, [canBack, navigate]);

  const goForward = useCallback(() => {
    if (canForward) navigate(1);
  }, [canForward, navigate]);

  return { canBack, canForward, goBack, goForward };
}

/** Test-only reset of the module-level store. */
export function resetFichaHistory(): void {
  keys = [];
  cursor = -1;
  snapshot = computeSnapshot();
  for (const listener of listeners) listener();
}

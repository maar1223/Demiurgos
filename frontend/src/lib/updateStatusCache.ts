import { getUpdateStatus } from "@/api/updates";
import type { UpdateStatus } from "@/api/types";

/**
 * Ambient update-check cache for the global update chip.
 *
 * The app checks the release channel once when it opens and again on
 * focus/visibility only after the cache TTL expires — no timers, no polling.
 * Advisory failures degrade silently: the last known status stays, or no
 * update badge is shown.
 */
export const UPDATE_STATUS_TTL_MS = 10 * 60 * 1000;

let cached: { status: UpdateStatus; fetchedAt: number } | null = null;
let inflight: Promise<UpdateStatus | null> | null = null;

export function readCachedUpdateStatus(
  now: number = Date.now(),
): UpdateStatus | null {
  return cached && now - cached.fetchedAt < UPDATE_STATUS_TTL_MS
    ? cached.status
    : null;
}

export function writeCachedUpdateStatus(status: UpdateStatus): void {
  cached = { status, fetchedAt: Date.now() };
}

export function fetchUpdateStatusCached(): Promise<UpdateStatus | null> {
  const fresh = readCachedUpdateStatus();
  if (fresh) return Promise.resolve(fresh);
  if (inflight) return inflight;
  inflight = getUpdateStatus()
    .then((status) => {
      writeCachedUpdateStatus(status);
      return status;
    })
    .catch(() => cached?.status ?? null)
    .finally(() => {
      inflight = null;
    });
  return inflight;
}

/** Test-only reset of the module-level cache. */
export function resetUpdateStatusCacheForTests(): void {
  cached = null;
  inflight = null;
}

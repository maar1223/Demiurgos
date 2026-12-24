import { ApiError } from "@/api/types";
import { getErrorMessage } from "@/lib/utils";

/**
 * Shared install-flow helpers for the in-app updater.
 *
 * The installer clears the session and restarts the stack, so the page reloads
 * (login) BEFORE the new version is served. That reload would lose the
 * in-memory apply state and strand the page on the old version. Persist the
 * baseline so the post-apply poll resumes after the reload and reloads again
 * only once the served version actually changed.
 */
export const APPLY_PENDING_KEY = "demiurgos.applyPendingVersion";

export function readPendingBaseline(): {
  pending: boolean;
  baseline: string | null;
} {
  try {
    const raw = sessionStorage.getItem(APPLY_PENDING_KEY);
    if (raw === null) return { pending: false, baseline: null };
    const parsed: unknown = JSON.parse(raw);
    return {
      pending: true,
      baseline: typeof parsed === "string" ? parsed : null,
    };
  } catch {
    return { pending: false, baseline: null };
  }
}

export function writePendingBaseline(baseline: string | null): void {
  try {
    sessionStorage.setItem(APPLY_PENDING_KEY, JSON.stringify(baseline));
  } catch {
    /* storage unavailable: the in-memory state still drives this page */
  }
}

export function clearPendingBaseline(): void {
  try {
    sessionStorage.removeItem(APPLY_PENDING_KEY);
  } catch {
    /* ignore */
  }
}

/** The post-apply reload is version-gated: the old backend stays up while the
 *  installer runs, so a 200 from the same version is not success. */
export function shouldReloadAfterApply(
  baseline: string | null,
  served: string,
): boolean {
  return baseline === null || served !== baseline;
}

/** Resolve a localized message for a caught error, falling back when the
 *  thrown value is not an `ApiError`. */
export function describeUpdateError(
  cause: unknown,
  fallback: string,
): string {
  if (cause instanceof ApiError) {
    return getErrorMessage(cause.status, cause.detail, cause.code, cause.params);
  }
  return fallback;
}

import { apiFetch } from "@/api/client";
import type { AccountAvatarResponse } from "@/api/types";
import { API_BASE_URL } from "@/lib/constants";

/**
 * Account avatar client (account-avatar).
 *
 * The avatar is an optional, purely cosmetic image of the local account. It is
 * stored server-side in the account slot as a compact square WebP data URL;
 * these calls require an active credentials session (vault ON).
 */

const AVATAR_URL = `${API_BASE_URL}/api/auth/avatar`;

/** GET /api/auth/avatar — the stored avatar, or `{ avatar: null }`. */
export function getAccountAvatar(): Promise<AccountAvatarResponse> {
  return apiFetch<AccountAvatarResponse>(AVATAR_URL, {
    credentials: "same-origin",
  });
}

/** PUT /api/auth/avatar — store a prepared data URL (the server validates and
 *  re-encodes it to a small square WebP). */
export function setAccountAvatar(
  image: string,
): Promise<AccountAvatarResponse> {
  return apiFetch<AccountAvatarResponse>(AVATAR_URL, {
    method: "PUT",
    credentials: "same-origin",
    body: JSON.stringify({ image }),
  });
}

/** DELETE /api/auth/avatar — remove the avatar (idempotent). */
export function removeAccountAvatar(): Promise<AccountAvatarResponse> {
  return apiFetch<AccountAvatarResponse>(AVATAR_URL, {
    method: "DELETE",
    credentials: "same-origin",
  });
}

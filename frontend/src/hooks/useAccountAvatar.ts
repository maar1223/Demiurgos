import { useEffect, useState } from "react";
import { getAccountAvatar } from "@/api/avatar";

/**
 * Cross-surface signal for the optional account avatar (account-avatar).
 *
 * Cuenta updates or clears it while the top-bar avatar button lives in the
 * persistent Navbar; the event repaints the button at once instead of waiting
 * for the next full page load.
 */
export const ACCOUNT_AVATAR_CHANGED_EVENT = "demiurgos:account-avatar-changed";

export function notifyAccountAvatarChanged(avatar: string | null): void {
  window.dispatchEvent(
    new CustomEvent<{ avatar: string | null }>(ACCOUNT_AVATAR_CHANGED_EVENT, {
      detail: { avatar },
    }),
  );
}

/**
 * Read the optional account avatar once per mount (when `enabled`) and keep it
 * in sync across surfaces through the change event. Any failure (no session,
 * vault off, transport error) degrades to `null` so the generic icon stays and
 * the cosmetic feature never blocks or nags.
 */
export function useAccountAvatar(enabled: boolean): string | null {
  const [avatar, setAvatar] = useState<string | null>(null);

  useEffect(() => {
    if (!enabled) return;
    let active = true;
    void getAccountAvatar()
      .then((next) => {
        if (active) setAvatar(next.avatar ?? null);
      })
      .catch(() => {
        if (active) setAvatar(null);
      });
    return () => {
      active = false;
    };
  }, [enabled]);

  useEffect(() => {
    if (!enabled) return;
    const onChanged = (event: Event) => {
      const detail = (event as CustomEvent<{ avatar?: string | null }>).detail;
      setAvatar(typeof detail?.avatar === "string" ? detail.avatar : null);
    };
    window.addEventListener(ACCOUNT_AVATAR_CHANGED_EVENT, onChanged);
    return () =>
      window.removeEventListener(ACCOUNT_AVATAR_CHANGED_EVENT, onChanged);
  }, [enabled]);

  return avatar;
}

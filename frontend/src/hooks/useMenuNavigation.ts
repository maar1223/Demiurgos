import { useEffect, type KeyboardEvent as ReactKeyboardEvent, type RefObject } from "react";

const DEFAULT_ITEM_SELECTOR = 'button:not([disabled]), a[href]';

interface UseMenuNavigationOptions {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  triggerRef: RefObject<HTMLElement>;
  menuRef: RefObject<HTMLElement>;
  /** Query for the focusable items inside the popup, in visual order. */
  itemSelector?: string;
}

function itemsOf(menu: HTMLElement | null, selector: string): HTMLElement[] {
  if (!menu) return [];
  return Array.from(menu.querySelectorAll<HTMLElement>(selector)).filter(
    (item) => item.getAttribute("aria-disabled") !== "true",
  );
}

/**
 * Shared keyboard behaviour for a trigger + popup menu (frontend-hygiene S6).
 *
 * - Opening moves focus to the first item.
 * - ArrowDown/ArrowUp/Home/End move focus across items (wrapping).
 * - Escape closes and returns focus to the trigger.
 * - ArrowDown/ArrowUp on the closed trigger opens the menu.
 *
 * Roles/labels stay owned by the caller (listbox vs dialog vs menu), so the
 * same behaviour can back the world selector and the profile popover.
 */
export function useMenuNavigation({
  open,
  onOpenChange,
  triggerRef,
  menuRef,
  itemSelector = DEFAULT_ITEM_SELECTOR,
}: UseMenuNavigationOptions) {
  useEffect(() => {
    if (!open) return;
    const first = itemsOf(menuRef.current, itemSelector)[0];
    (first ?? menuRef.current)?.focus();
    // Only run when the popup opens.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const handleKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      event.preventDefault();
      onOpenChange(false);
      triggerRef.current?.focus();
    };
    document.addEventListener("keydown", handleKey);
    return () => document.removeEventListener("keydown", handleKey);
  }, [open, onOpenChange, triggerRef]);

  const handleTriggerKeyDown = (event: ReactKeyboardEvent<HTMLElement>) => {
    if (open) return;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      onOpenChange(true);
    }
  };

  const handleMenuKeyDown = (event: ReactKeyboardEvent<HTMLElement>) => {
    const items = itemsOf(menuRef.current, itemSelector);
    if (items.length === 0) return;
    const currentIndex = items.indexOf(document.activeElement as HTMLElement);
    let nextIndex: number | null = null;
    switch (event.key) {
      case "ArrowDown":
        nextIndex = currentIndex < 0 ? 0 : (currentIndex + 1) % items.length;
        break;
      case "ArrowUp":
        nextIndex =
          currentIndex < 0 ? items.length - 1 : (currentIndex - 1 + items.length) % items.length;
        break;
      case "Home":
        nextIndex = 0;
        break;
      case "End":
        nextIndex = items.length - 1;
        break;
      default:
        return;
    }
    event.preventDefault();
    items[nextIndex].focus();
  };

  return { handleTriggerKeyDown, handleMenuKeyDown };
}

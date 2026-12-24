import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Icon, type IconName } from "@/components/atoms/Icon";
import { cn } from "@/lib/utils";
import type { FileNode } from "@/api/types";
import { useAppLanguage } from "@/hooks/useAppLanguage";
import type { MessageKey } from "@/i18n/messages";

/**
 * Discriminated action union emitted by the card ⋯ menu (S7).
 * WikiEditor's onAction handler routes each action to its flow.
 */
export type CardAction =
  | "open"
  | "set-cover"
  | "clear-cover"
  | "rename"
  | "move"
  | "move-section"
  | "duplicate"
  | "trash";

interface CardMenuItem {
  action: CardAction;
  labelKey: MessageKey;
  icon?: IconName;
}

/** File actions (S3): Open, Set cover…, Rename, Move to…, Move to section…, Duplicate, Delete. */
const FILE_ACTIONS: CardMenuItem[] = [
  { action: "open", labelKey: "cardMenu.open" },
  { action: "set-cover", labelKey: "cardMenu.setCover" },
  { action: "rename", labelKey: "cardMenu.rename" },
  { action: "move", labelKey: "cardMenu.move" },
  { action: "move-section", labelKey: "cardMenu.moveSection", icon: "corner-up-right" },
  { action: "duplicate", labelKey: "cardMenu.duplicate" },
  { action: "trash", labelKey: "cardMenu.delete" },
];

/**
 * Folder actions (S3/S14): Open, Set cover…, [Remove cover], Rename, Move to
 * section…, Delete. Creation actions moved to the file bar ("Nuevo archivo" /
 * "Nueva carpeta") — a card menu suggests "create inside this card", which is
 * not how the directory scope works.
 */
const DIR_ACTIONS: CardMenuItem[] = [
  { action: "open", labelKey: "cardMenu.open" },
  { action: "set-cover", labelKey: "cardMenu.setCover" },
  { action: "rename", labelKey: "cardMenu.rename" },
  { action: "move-section", labelKey: "cardMenu.moveSection", icon: "corner-up-right" },
  { action: "trash", labelKey: "cardMenu.delete" },
];

/**
 * Folder menu varies on the visible cover: "Quitar portada" only appears
 * when the folder currently shows one (manual or automatic), so removing it
 * is always reachable and never resurrects the automatic image.
 */
function dirActions(node: FileNode): CardMenuItem[] {
  if (!node.portada) return DIR_ACTIONS;
  return [
    { action: "open", labelKey: "cardMenu.open" },
    { action: "set-cover", labelKey: "cardMenu.setCover" },
    { action: "clear-cover", labelKey: "cardMenu.clearCover" },
    { action: "rename", labelKey: "cardMenu.rename" },
    { action: "move-section", labelKey: "cardMenu.moveSection", icon: "corner-up-right" },
    { action: "trash", labelKey: "cardMenu.delete" },
  ];
}

interface CardMenuProps {
  node: FileNode;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onAction: (action: CardAction, node: FileNode) => void;
  /** S14: actions of the node whose request is in flight are disabled. */
  busyPath?: string | null;
  /** S34/S36: API error detail shown inline inside the open menu. */
  error?: string | null;
}

type MenuPlacement = "up" | "down";

/** Gap (px) kept between the trigger and the menu on either side — matches
 *  the `bottom-9` / `top-9` offsets against the 24px trigger wrapper. */
const MENU_GAP = 12;

/**
 * Visible vertical bounds of the nearest clipping ancestor(s) of *el*: any
 * ancestor whose overflow is not `visible` clips the absolutely positioned
 * menu (the editor's `main` is `overflow-y-auto`). Starts from the viewport.
 */
function clippingBounds(el: HTMLElement): { top: number; bottom: number } {
  let top = 0;
  let bottom =
    typeof window === "undefined" ? Number.POSITIVE_INFINITY : window.innerHeight;
  for (let node = el.parentElement; node; node = node.parentElement) {
    const style = window.getComputedStyle(node);
    const clips = (value: string) => value !== "" && value !== "visible";
    if (!clips(style.overflowX) && !clips(style.overflowY)) continue;
    const rect = node.getBoundingClientRect();
    top = Math.max(top, rect.top);
    bottom = Math.min(bottom, rect.bottom);
  }
  return { top, bottom };
}

/**
 * Opens upward when the menu fits above the trigger inside the clipping
 * bounds; otherwise downward (top row cards were clipped by `main`'s top
 * edge). With room on neither side it picks the roomier side.
 */
function chooseMenuPlacement(input: {
  triggerTop: number;
  triggerBottom: number;
  menuHeight: number;
  clipTop: number;
  clipBottom: number;
}): MenuPlacement {
  const spaceAbove = input.triggerTop - input.clipTop - MENU_GAP;
  const spaceBelow = input.clipBottom - input.triggerBottom - MENU_GAP;
  if (spaceAbove >= input.menuHeight) return "up";
  if (spaceBelow >= input.menuHeight) return "down";
  return spaceAbove >= spaceBelow ? "up" : "down";
}

/**
 * Per-card ⋯ action menu (S2-S7, S14).
 *
 * Controlled by the parent (`open`/`onOpenChange`): SectionCards owns the
 * single-open state (S5). The ⋯ trigger and the menu are rendered inside a
 * `div.relative` wrapper as a SIBLING of the card button (never nested — S1)
 * and every click inside stopPropagation so the card's `onSelect` never
 * fires (S4).
 *
 * Closes on document `mousedown` outside (ignoring mousedowns inside the
 * wrapper so a menu click registers) and on Escape (S6).
 */
export function CardMenu({
  node,
  open,
  onOpenChange,
  onAction,
  busyPath,
  error,
}: CardMenuProps) {
  const { t } = useAppLanguage();
  const containerRef = useRef<HTMLDivElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const actions = node.is_dir ? dirActions(node) : FILE_ACTIONS;
  const disabled = busyPath === node.path;
  // Placement is measured before paint; "up" is the historical default.
  const [placement, setPlacement] = useState<MenuPlacement>("up");

  // Keep the menu inside the visible area of its clipping container: flip
  // downward when there is not enough room above (top card rows), re-measure
  // on resize and on any ancestor scroll (capture phase catches `main`).
  useLayoutEffect(() => {
    if (!open) return;
    const updatePlacement = () => {
      const wrapper = containerRef.current;
      const menu = menuRef.current;
      if (!wrapper || !menu) return;
      const wrapperRect = wrapper.getBoundingClientRect();
      const bounds = clippingBounds(wrapper);
      const next = chooseMenuPlacement({
        triggerTop: wrapperRect.top,
        triggerBottom: wrapperRect.bottom,
        menuHeight: menu.getBoundingClientRect().height,
        clipTop: bounds.top,
        clipBottom: bounds.bottom,
      });
      setPlacement((prev) => (prev === next ? prev : next));
    };
    updatePlacement();
    window.addEventListener("resize", updatePlacement);
    window.addEventListener("scroll", updatePlacement, true);
    return () => {
      window.removeEventListener("resize", updatePlacement);
      window.removeEventListener("scroll", updatePlacement, true);
    };
  }, [open, error, node.portada, actions.length]);

  // Global close: document mousedown outside the wrapper + Escape (S6).
  useEffect(() => {
    if (!open) return;

    const handleMousedown = (e: MouseEvent) => {
      if (
        containerRef.current &&
        !containerRef.current.contains(e.target as Node)
      ) {
        onOpenChange(false);
      }
    };
    const handleKeydown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onOpenChange(false);
    };

    document.addEventListener("mousedown", handleMousedown);
    document.addEventListener("keydown", handleKeydown);
    return () => {
      document.removeEventListener("mousedown", handleMousedown);
      document.removeEventListener("keydown", handleKeydown);
    };
  }, [open, onOpenChange]);

  const handleTriggerClick = (e: React.MouseEvent) => {
    // S4: the ⋯ click must never reach the card button underneath.
    e.stopPropagation();
    onOpenChange(!open);
  };

  const handleAction = (e: React.MouseEvent, action: CardAction) => {
    // S4: menu clicks never fire the card's onSelect.
    e.stopPropagation();
    onAction(action, node);
    onOpenChange(false);
  };

  return (
    <div ref={containerRef} className="relative inline-block">
      <button
        type="button"
        aria-label={t("cardMenu.triggerAria", { name: node.name })}
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={handleTriggerClick}
        className={cn(
          "flex h-6 w-6 items-center justify-center rounded-md bg-action text-action-text transition-colors",
          "hover:bg-action-hover focus-visible:outline-none",
          "focus-visible:ring-2 focus-visible:ring-action/50",
          open && "bg-action-hover",
        )}
      >
        <Icon name="dots" size={12} />
      </button>

      {open && (
        <div
          ref={menuRef}
          data-placement={placement}
          role="menu"
          aria-label={t("cardMenu.triggerAria", { name: node.name })}
          className={cn(
            "absolute right-0 z-20 min-w-48 overflow-hidden rounded-lg",
            "border border-edge bg-surface-raised shadow-xl",
            placement === "up" ? "bottom-9" : "top-9",
          )}
        >
          {error && (
            <div
              role="alert"
              className="border-b border-edge px-3 py-2 text-small text-status-error"
            >
              {error}
            </div>
          )}
          {actions.map(({ action, labelKey, icon }) => (
            <button
              key={action}
              type="button"
              role="menuitem"
              disabled={disabled}
              onClick={(e) => handleAction(e, action)}
              className={cn(
                "block w-full px-3 py-2 text-left text-small text-primary transition-colors",
                "hover:bg-surface-hover hover:text-action focus-visible:outline-none",
                "focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-action/50",
                "disabled:cursor-not-allowed disabled:opacity-40",
              )}
            >
              <span className="flex items-center gap-2">
                {icon && (
                  <Icon name={icon} size={14} className="shrink-0 text-muted" />
                )}
                {t(labelKey)}
              </span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

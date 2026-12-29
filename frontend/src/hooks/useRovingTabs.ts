import { useRef, type KeyboardEvent as ReactKeyboardEvent } from "react";

interface UseRovingTabsOptions<T extends string> {
  /** Tab ids in visual order. */
  tabIds: readonly T[];
  activeId: T;
  onSelect: (id: T) => void;
}

/**
 * Shared roving-focus tab contract (frontend-hygiene S7).
 *
 * One tab stop (active tab `tabIndex=0`, others `-1`); Arrow keys (both axes,
 * so horizontal and vertical tablists share one contract) move both focus and
 * selection (wrapping), Home/End jump to the ends. Every tablist in
 * the app (TabBar, SectionTabs, ProfileSectionRail) uses this hook so the
 * accessible behaviour cannot drift between surfaces.
 */
export function useRovingTabs<T extends string>({
  tabIds,
  activeId,
  onSelect,
}: UseRovingTabsOptions<T>) {
  const refs = useRef<Partial<Record<T, HTMLButtonElement | null>>>({});

  const handleKeyDown = (
    event: ReactKeyboardEvent<HTMLButtonElement>,
    id: T,
  ) => {
    const index = tabIds.indexOf(id);
    if (index < 0) return;
    let targetIndex: number | null = null;
    if (event.key === "ArrowRight" || event.key === "ArrowDown")
      targetIndex = (index + 1) % tabIds.length;
    else if (event.key === "ArrowLeft" || event.key === "ArrowUp")
      targetIndex = (index - 1 + tabIds.length) % tabIds.length;
    else if (event.key === "Home") targetIndex = 0;
    else if (event.key === "End") targetIndex = tabIds.length - 1;
    if (targetIndex === null) return;
    event.preventDefault();
    const nextId = tabIds[targetIndex];
    refs.current[nextId]?.focus();
    onSelect(nextId);
  };

  const getTabProps = (id: T) => ({
    ref: (node: HTMLButtonElement | null) => {
      refs.current[id] = node;
    },
    type: "button" as const,
    role: "tab" as const,
    tabIndex: activeId === id ? 0 : -1,
    "aria-selected": activeId === id,
    onKeyDown: (event: ReactKeyboardEvent<HTMLButtonElement>) =>
      handleKeyDown(event, id),
  });

  return { getTabProps };
}

import { Icon, type IconName } from "@/components/atoms/Icon";
import { cn } from "@/lib/utils";
import { useAppLanguage } from "@/hooks/useAppLanguage";
import { useRovingTabs } from "@/hooks/useRovingTabs";

/** One entry of the Perfil section rail: id, user-facing label and glyph. */
export interface ProfileSectionDef {
  id: string;
  label: string;
  icon: IconName;
}

interface ProfileSectionRailProps {
  sections: ProfileSectionDef[];
  /** Currently active section id. */
  activeId: string;
  /**
   * Called with the newly selected section id. `focusPanel` distinguishes a
   * click (the panel heading takes focus after the change) from an arrow-key
   * rove (focus stays in the rail).
   */
  onSelect: (id: string, options?: { focusPanel?: boolean }) => void;
}

/**
 * Perfil section rail — the page-owned ARIA tablist (REQ-PIA-04). Uses the
 * shared roving-focus tab contract from `useRovingTabs` (frontend-hygiene
 * S7): `role=tablist`/`tab`, `aria-selected` on the active tab only,
 * `aria-controls` pointing at the owning panel, one tab stop, and
 * ArrowUp/Down (vertical) + Home/End moving focus AND selection. Clicking
 * still hands focus to the panel (`focusPanel: true`). On small widths the
 * rail scrolls horizontally instead of overflowing (REQ-PIA-11). Each
 * section exposes exactly one icon (REQ-PIA-06).
 */
export function ProfileSectionRail({
  sections,
  activeId,
  onSelect,
}: ProfileSectionRailProps) {
  const { t } = useAppLanguage();
  const { getTabProps } = useRovingTabs({
    tabIds: sections.map((section) => section.id),
    activeId,
    onSelect: (id) => onSelect(id, { focusPanel: false }),
  });

  return (
    <div
      role="tablist"
      aria-label={t("profileRail.aria")}
      className="flex gap-1 overflow-x-auto md:w-56 md:flex-col md:gap-1 md:overflow-visible"
    >
      {sections.map((section) => {
        const active = section.id === activeId;
        return (
          <button
            key={section.id}
            {...getTabProps(section.id)}
            id={`profile-tab-${section.id}`}
            aria-controls={`profile-panel-${section.id}`}
            onClick={() => onSelect(section.id, { focusPanel: true })}
            className={cn(
              "flex shrink-0 items-center gap-2 whitespace-nowrap rounded-lg px-3 py-2 text-left text-body transition-colors",
              "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-action/50",
              active
                ? "bg-surface-raised text-primary"
                : "text-muted hover:bg-surface-raised hover:text-primary",
            )}
          >
            <Icon name={section.icon} size={16} className="shrink-0" />
            {section.label}
          </button>
        );
      })}
    </div>
  );
}

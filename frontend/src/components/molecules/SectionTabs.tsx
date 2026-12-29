import { cn } from "@/lib/utils";
import { VALID_SECTIONS, SECTION_LABELS, type Section } from "@/lib/constants";
import { useAppLanguage } from "@/hooks/useAppLanguage";
import { useRovingTabs } from "@/hooks/useRovingTabs";

interface SectionTabsProps {
  /** Current section from the URL (`lore` | `personajes`) */
  activeSection: string;
  /** Called with the newly selected section */
  onSelect: (section: Section) => void;
}

/**
 * Horizontal tab row for switching world sections above the file tree.
 * Active tab is driven by the current URL section; clicking navigates
 * to the section root. Visual pattern mirrors TabBar (right panel).
 */
export function SectionTabs({ activeSection, onSelect }: SectionTabsProps) {
  const { t } = useAppLanguage();
  const activeId: Section = (VALID_SECTIONS as readonly string[]).includes(
    activeSection,
  )
    ? (activeSection as Section)
    : VALID_SECTIONS[0];
  const { getTabProps } = useRovingTabs({
    tabIds: VALID_SECTIONS,
    activeId,
    onSelect,
  });
  return (
    <div
      role="tablist"
      aria-label={t("section.tabsAria")}
      className="flex shrink-0 border-b border-edge"
    >
      {VALID_SECTIONS.map((section) => (
        <button
          key={section}
          {...getTabProps(section)}
          onClick={() => onSelect(section)}
          className={cn(
            "flex-1 px-3 py-2 text-small font-medium transition-colors",
            "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-action/50",
            activeSection === section
              ? "border-b-2 border-action text-primary"
              : "text-muted hover:text-primary hover:bg-surface-hover/50",
          )}
        >
          {t(SECTION_LABELS[section])}
        </button>
      ))}
    </div>
  );
}

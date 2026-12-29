import type { ReactNode } from "react";
import { useAppLanguage } from "@/hooks/useAppLanguage";

interface ToolWorkshopHeaderProps {
  /** Descriptive subtitle — the page renders a visually hidden `<h1>`
   *  naming the surface (frontend-hygiene S3, supersedes the old no-h1
   *  expectation of SC-TAB-2.1). */
  subtitle: string;
  /** Top-level tab buttons, right-aligned (REQ-TAB-2). */
  tablist: ReactNode;
}

/**
 * Shared header for both render sites of the Taller de Herramientas shell
 * (REQ-TAB-2): the flowing "Taller" view and the EditorLayout header of the
 * "Crear skill" view. Single source of truth for the subtitle + tablist
 * layout — `flex justify-between` puts the subtitle left, tabs right.
 */
export function ToolWorkshopHeader({
  subtitle,
  tablist,
}: ToolWorkshopHeaderProps) {
  const { t } = useAppLanguage();
  return (
    <div className="border-b border-edge px-4 py-3">
      <h1 className="sr-only">{t("nav.links.tallerHerramientas")}</h1>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-body text-muted">{subtitle}</p>
        {tablist}
      </div>
    </div>
  );
}
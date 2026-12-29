import { useEffect, useState } from "react";
import { useParams, useNavigate, Link } from "react-router-dom";
import { useWorlds } from "@/hooks/useWorlds";
import { WorldNotFound } from "@/components/organisms/WorldNotFound";
import { getCurrentWorld, setCurrentWorld } from "@/lib/currentWorld";
import { EditorLayout } from "@/components/templates/EditorLayout";
import { EntityDetail } from "@/components/organisms/EntityDetail";
import { EntityRelations } from "@/components/organisms/EntityRelations";
import { AIAssistantSidebar } from "@/components/organisms/AIAssistantSidebar";
import { TabBar } from "@/components/molecules/TabBar";
import type { SidebarTab } from "@/components/molecules/TabBar";
import { EmptyState } from "@/components/organisms/EmptyState";
import { Spinner } from "@/components/atoms/Spinner";
import { useAppLanguage } from "@/hooks/useAppLanguage";
import { decodePathSegment } from "@/lib/utils";
import { fetchConflicts } from "@/api/conflicts";

/**
 * Entity detail page (`/wiki/:mundo/entity/*path`).
 *
 * Content-first layout: entity body rendered via `EntityDetail` in the main
 * area, sidebar with `TabBar` ([Asistente] | [Relaciones]) for relations.
 *
 * States:
 * - 🟡 Loading worlds: Spinner
 * - 🔴 Missing params / world not found: EmptyState or error
 * - 🟢 No entity path: EmptyState "Selecciona una entidad"
 * - 🟢 Ready: EntityDetail + sidebar relations
 */
export default function EntityPage() {
  const { t } = useAppLanguage();
  const navigate = useNavigate();
  const { mundo, "*": splatPath } = useParams<{
    mundo: string;
    "*"?: string;
  }>();

  const entityName = splatPath ? decodePathSegment(splatPath) : undefined;

  // Sidebar tab — persisted in sessionStorage by TabBar
  const [sidebarTab, setSidebarTab] = useState<SidebarTab>(() => {
    if (typeof window === "undefined") return "asistente";
    const stored = sessionStorage.getItem("sidebar-tab");
    if (stored === "asistente" || stored === "contexto") return stored;
    return "asistente";
  });

  /** Assistant response in flight — the shell holds the panel expanded. */
  const [assistantBusy, setAssistantBusy] = useState(false);

  // World list for validation
  const { worlds, isLoading: worldsLoading } = useWorlds();

  const worldExists = worlds.some((w) => w.name === mundo);

  // Opening a valid route marks `mundo` as the active world (same-tab
  // localStorage) without navigating back.
  useEffect(() => {
    if (mundo && worldExists && getCurrentWorld() !== mundo) {
      setCurrentWorld(mundo);
    }
  }, [mundo, worldExists]);

  // S4 — a ficha carries its own conflict indicator. The world scan is
  // deterministic and model-free; a failure simply shows no banner.
  const [conflictCount, setConflictCount] = useState(0);
  useEffect(() => {
    if (!mundo || !entityName) {
      setConflictCount(0);
      return;
    }
    let alive = true;
    fetchConflicts(mundo)
      .then((data) => {
        if (!alive) return;
        setConflictCount(
          data.conflicts.filter((conflict) => conflict.name === entityName).length,
        );
      })
      .catch(() => {
        if (alive) setConflictCount(0);
      });
    return () => {
      alive = false;
    };
  }, [mundo, entityName]);

  // Right panel content — always visible
  const rightPanelContent = (
    <div className="flex h-full flex-col">
      <TabBar onTabChange={setSidebarTab} />
      {sidebarTab === "asistente" ? (
        <AIAssistantSidebar
          mundo={mundo!}
          onBusyChange={setAssistantBusy}
        />
      ) : (
        <div className="flex min-h-0 flex-1 flex-col overflow-y-auto">
          <EntityRelations mundo={mundo!} entityName={entityName} />
        </div>
      )}
    </div>
  );

  // --- Loading worlds ---
  if (worldsLoading) {
    return (
      <EditorLayout sidebar={null}>
        <div className="flex items-center justify-center py-24">
          <Spinner size="lg" />
        </div>
      </EditorLayout>
    );
  }

  // --- Missing mundo param ---
  if (!mundo) {
    return (
      <EditorLayout sidebar={null}>
        <EmptyState
          icon="error"
          message={t("entityPage.missingMundo")}
          actionLabel={t("entityPage.goHome")}
          onAction={() => navigate("/wiki")}
        />
      </EditorLayout>
    );
  }

  // --- World not found ---
  if (!worldExists) {
    return (
      <EditorLayout sidebar={null}>
        <WorldNotFound mundo={mundo} />
      </EditorLayout>
    );
  }

  // --- Ready ---
  return (
    <EditorLayout
      sidebar={null}
      rightPanel={rightPanelContent}
      assistantPanel={sidebarTab === "asistente"}
      assistantBusy={assistantBusy}
    >
      {!entityName ? (
        <EmptyState
          icon="search"
          message={t("entityPage.noEntity")}
          actionLabel={t("entityPage.goHome")}
          onAction={() => navigate("/wiki")}
        />
      ) : (
        <>
          {conflictCount > 0 ? (
            <div
              data-testid="entity-conflict-banner"
              role="status"
              className="mb-3 flex flex-wrap items-center gap-2 rounded-lg border border-status-error/40 bg-status-error/10 px-3 py-2 text-small text-status-error"
            >
              <span>
                {conflictCount === 1
                  ? t("relaciones.conflictos.entityBannerOne")
                  : t("relaciones.conflictos.entityBanner", {
                      count: conflictCount,
                    })}
              </span>
              <Link
                to={`/taller-mundo/${encodeURIComponent(mundo)}/relaciones-canon`}
                className="font-medium underline"
              >
                {t("relaciones.conflictos.entityBannerLink")}
              </Link>
            </div>
          ) : null}
          <EntityDetail mundo={mundo} entityName={entityName} />
        </>
      )}
    </EditorLayout>
  );
}


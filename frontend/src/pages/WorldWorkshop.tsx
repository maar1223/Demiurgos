import { useEffect } from "react";
import { useNavigate } from "react-router-dom";
import { useWorlds } from "@/hooks/useWorlds";
import { useCurrentWorld } from "@/hooks/useCurrentWorld";
import { setCurrentWorld } from "@/lib/currentWorld";
import { WikiHomeLayout } from "@/components/templates/WikiHomeLayout";
import { CategoryCard } from "@/components/molecules/CategoryCard";
import { EmptyState } from "@/components/organisms/EmptyState";
import { ErrorBanner } from "@/components/organisms/ErrorBanner";
import { Spinner } from "@/components/atoms/Spinner";
import { useAppLanguage } from "@/hooks/useAppLanguage";
import { ROUTES } from "@/lib/constants";
import type { WorldInfo } from "@/api/types";

/**
 * Taller de Mundo shell (`/taller-mundo`).
 *
 * The free Core's world-workshop surface: pick a world and jump into its
 * connected sections (lore, personajes), the guided character flow,
 * and ficha PDF export — all already present in the wiki workspace.
 *
 * States:
 * - 🔀 Active world: redirects to `/wiki/:mundo`
 * - 🟡 Loading: spinner centered on page
 * - 🔴 Error: ErrorBanner with retry
 * - 🟢 Empty: EmptyState with message (no worlds configured yet)
 * - 🟢 Data: responsive grid of CategoryCards → `/wiki/:mundo`
 */
export default function WorldWorkshop() {
  const { t } = useAppLanguage();
  const navigate = useNavigate();
  const { worlds, isLoading, error, mutate } = useWorlds();
  const { world: activeWorld } = useCurrentWorld();

  const activeWorldExists = Boolean(
    activeWorld && worlds.some((w) => w.name === activeWorld),
  );

  useEffect(() => {
    if (!activeWorld || !activeWorldExists) return;
    navigate(`/wiki/${encodeURIComponent(activeWorld)}`, { replace: true });
  }, [activeWorld, activeWorldExists, navigate]);

  const handleWorldClick = (world: WorldInfo) => {
    setCurrentWorld(world.name);
    navigate(`/wiki/${encodeURIComponent(world.name)}`);
  };

  const getFileCount = (world: WorldInfo): number => {
    return world.lore_count + world.character_count + world.reference_count;
  };

  return (
    <WikiHomeLayout>
      <div className="col-span-full">
        <h1 className="font-heading text-h3 text-primary">
          {t("nav.links.tallerMundo")}
        </h1>
        <p className="mt-2 text-body text-muted">{t("worldworkshop.intro")}</p>
      </div>

      {isLoading && (
        <div className="col-span-full flex items-center justify-center py-24">
          <Spinner size="lg" />
        </div>
      )}

      {error && !isLoading && (
        <div className="col-span-full px-4 py-8">
          <ErrorBanner
            message={t("wikiHome.loadError")}
            onRetry={() => mutate()}
          />
        </div>
      )}

      {!isLoading && !error && worlds.length === 0 && (
        <div className="col-span-full">
          <EmptyState
            icon="empty"
            message={t("wikiHome.empty")}
            actionLabel={t("emptyWorld.createWorld")}
            onAction={() => navigate(ROUTES.ONBOARDING)}
          />
        </div>
      )}

      {!isLoading && !error && worlds.length > 0 && (
        <>
          {worlds.map((world) => (
            <CategoryCard
              key={world.name}
              world={world}
              fileCount={getFileCount(world)}
              onClick={() => handleWorldClick(world)}
            />
          ))}
        </>
      )}
    </WikiHomeLayout>
  );
}

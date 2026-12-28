import { lazy, Suspense } from "react";
import {
  BrowserRouter,
  Navigate,
  Outlet,
  Route,
  Routes,
} from "react-router-dom";
import { AppLayout } from "@/components/templates/AppLayout";
import WikiHome from "@/pages/WikiHome";
import WikiWorld from "@/pages/WikiWorld";
import WikiEditor from "@/pages/WikiEditor";
import ProfilePage from "@/pages/ProfilePage";
import ToolWorkshop from "@/pages/ToolWorkshop";
import WorldWorkshop from "@/pages/WorldWorkshop";
import WorldImporter from "@/pages/WorldImporter";
import WorldImportExport from "@/pages/WorldImportExport";
import RelacionesCanon from "@/pages/RelacionesCanon";
import Onboarding from "@/pages/Onboarding";
import LoginScreen from "@/pages/LoginScreen";
import NotFound from "@/pages/NotFound";
import { useOnboardingGate } from "@/hooks/useOnboardingGate";
import { useAuthGate } from "@/hooks/useAuthGate";
import { useTheme } from "@/hooks/useTheme";
import { useAppLanguage } from "@/hooks/useAppLanguage";
import { BackendOfflineOverlay } from "@/components/organisms/BackendOfflineOverlay";

/** Lazy-loaded entity page — code-split because it's only used on entity routes */
const EntityPage = lazy(() => import("@/pages/EntityPage"));

/** Lazy-loaded ideas workshop — world-agnostic two-panel page at /ideas */
const IdeasWorkshop = lazy(() => import("@/pages/IdeasWorkshop"));

/**
 * Authentication gate (MANDATORY when DEMIURGOS_AUTH_MODE=local-dev):
 * when local auth is enabled, the user MUST authenticate before accessing
 * any application surface. This prevents the common UX failure where users
 * navigate the app without realizing they need to authenticate, then
 * encounter silent failures on write operations.
 *
 * The login screen is a full-page blocking screen, similar to onboarding.
 * When auth is disabled (default), the gate always passes through.
 */
function AuthGate() {
  const { t } = useAppLanguage();
  const { loading, needsLogin } = useAuthGate();

  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-surface">
        <span className="text-muted">{t("app.verifyingAuth")}</span>
      </div>
    );
  }

  if (needsLogin) {
    return <LoginScreen />;
  }

  return <Outlet />;
}

/**
 * First-run gate (ONB-1.1): while onboarding is pending AND no world exists,
 * every Core surface redirects to `/onboarding`. Existing installations with
 * a world are never forced back into onboarding.
 */
function FirstRunGate() {
  const { t } = useAppLanguage();
  const { loading, needsOnboarding, needsExistingData } = useOnboardingGate();

  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-surface">
        <span className="text-muted">{t("app.checkingConfig")}</span>
      </div>
    );
  }

  if (needsOnboarding || needsExistingData) {
    return <Navigate to="/onboarding" replace />;
  }

  return <Outlet />;
}

/**
 * Root application component with routing.
 *
 * Routes:
 * - `/` → redirect to `/wiki`
 * - `/onboarding` → first-run onboarding (outside the gate)
 * - `/wiki` → Wiki Home page
 * - `/taller-herramientas` → ToolWorkshop (Taller de Herramientas shell)
 * - `/ideas` → IdeasWorkshop (Taller de Ideas — global, world-agnostic bank)
 * - `/taller-mundo` → WorldWorkshop (Taller de Mundo shell)
 * - `/perfil` → Profile page (Sesión de edición + Centro de Configuración tab +
 *   Integraciones → Captura de ideas (single Telegram surface), Asistente IA,
 *   Mundos incl. migración de carpetas legacy)
 * - `/wiki/:mundo/entity/*path` → EntityPage (entity detail with connections)
 * - `/wiki/:mundo` → WikiWorld (section cards for one world)
 * - `/wiki/:mundo/import-export` → WorldImportExport (world import/export hub)
 * - `/wiki/:mundo/importer` → WorldImporter (world-level import workflow)
 * - `/wiki/:mundo/:section/*` → WikiEditor (file tree + markdown viewer + split diff preview)
 * - `*` → 404 NotFound
 *
 * Route ordering is CRITICAL: `entity` MUST come before `:section` wildcard,
 * and `import-export` + `importer` must be listed before the `:section/*`
 * wildcard so the fixed segments win over the dynamic section match.
 * React Router matches top-down — `:section` would capture `entity` if defined first.
 * `/wiki/:mundo` (exact match) is ranked more specific than the wildcard routes
 * by React Router, but is listed before `:section/*` for clarity.
 */
export default function App() {
  const { t } = useAppLanguage();
  // Run the theme hook at the app root so the resolved theme (`.dark` class
  // on <html> + favicon swap) stays in sync with localStorage/system for the
  // whole tree, including screens rendered before the Navbar mounts.
  useTheme();

  return (
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<Navigate to="/wiki" replace />} />

        <Route element={<AuthGate />}>
          {/* Onboarding sits inside the AuthGate so a direct load or reload
              (e.g. the in-app restart) still bootstraps the loopback
              local-dev session; with the vault off the gate passes through
              and only establishes that session (no login wall). */}
          <Route path="/onboarding" element={<Onboarding />} />
          <Route element={<FirstRunGate />}>
            {/* ONE AppLayout for ALL gated routes. A single persistent layout
                keeps the Navbar mounted across every route change (world pages,
                workshops, profile…) — this is what makes the sliding active-pill
                animation work everywhere, and prevents the Navbar from
                remounting (and losing its pill position) whenever we cross
                between world and non-world routes. `useParams` inside
                AppLayout captures `:mundo` directly, so no separate
                WorldScopedLayout wrapper is needed. */}
            <Route element={<AppLayout />}>
              <Route path="/wiki" element={<WikiHome />} />
              <Route path="/taller-herramientas" element={<ToolWorkshop />} />
              <Route
                path="/ideas"
                element={
                  <Suspense
                    fallback={
                      <div className="flex min-h-screen items-center justify-center bg-surface">
                        <span className="text-muted">{t("app.loadingIdeas")}</span>
                      </div>
                    }
                  >
                    <IdeasWorkshop />
                  </Suspense>
                }
              />
              <Route path="/taller-mundo" element={<WorldWorkshop />} />
              <Route path="/perfil" element={<ProfilePage />} />
              <Route
                path="/wiki/:mundo/entity/*"
                element={
                  <Suspense
                    fallback={
                      <div className="flex min-h-screen items-center justify-center bg-surface">
                        <span className="text-muted">{t("app.loadingEntity")}</span>
                      </div>
                    }
                  >
                    <EntityPage />
                  </Suspense>
                }
              />
              <Route path="/wiki/:mundo" element={<WikiWorld />} />
              {/* Relaciones y Canon — semantic relations graph entry. */}
              <Route
                path="/taller-mundo/:mundo/relaciones-canon/:tab?"
                element={<RelacionesCanon />}
              />
              <Route
                path="/wiki/:mundo/import-export"
                element={<WorldImportExport />}
              />
              <Route path="/wiki/:mundo/importer" element={<WorldImporter />} />
              <Route path="/wiki/:mundo/:section/*" element={<WikiEditor />} />
            </Route>
          </Route>
        </Route>

        <Route path="*" element={<NotFound />} />
      </Routes>

      {/* Above every route: a dead backend must never look like a working one. */}
      <BackendOfflineOverlay />
    </BrowserRouter>
  );
}

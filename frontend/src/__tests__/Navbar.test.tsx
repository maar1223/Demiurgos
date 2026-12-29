import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { Navbar } from "@/components/organisms/Navbar";
import {
  NAV_LINKS,
} from "@/lib/constants";
import { ACTIVE_WORLD_STORAGE_KEY } from "@/lib/currentWorld";
import { notifyConfigStatusChanged } from "@/lib/configStatusEvents";
import { tEs } from "@/__tests__/i18nTestUtils";
import type { WorldInfo } from "@/api/types";
import { useLocalDevAuth } from "@/hooks/useLocalDevAuth";
import { getAuthStatus, logoutSession } from "@/api/wiki";
import { getAccountAvatar } from "@/api/avatar";
import { notifyAccountAvatarChanged } from "@/hooks/useAccountAvatar";
import type { Mock } from "vitest";

vi.mock("@/hooks/useLocalDevAuth", () => ({
  useLocalDevAuth: vi.fn(),
}));

vi.mock("@/api/wiki", () => ({
  getAuthStatus: vi.fn(),
  logoutSession: vi.fn(),
  systemControlAction: vi.fn(),
}));

vi.mock("@/api/onboarding", () => ({
  getOnboardingStatus: vi.fn(),
  getReadiness: vi.fn(),
}));

vi.mock("@/api/avatar", () => ({
  getAccountAvatar: vi.fn(),
}));

import { getOnboardingStatus, getReadiness } from "@/api/onboarding";

const worlds: WorldInfo[] = [
  {
    name: "Vibrantes",
    path: "/vibrantes",
    lore_count: 77,
    character_count: 10, reference_count: 0,
  },
  {
    name: "Sombras",
    path: "/sombras",
    lore_count: 5,
    character_count: 0, reference_count: 0,
  },
];

/** Probe that reports the current router path + search. */
function LocationProbe() {
  const { pathname, search } = useLocation();
  return (
    <div data-testid="path">
      {pathname}
      {search}
    </div>
  );
}

interface NavbarTestProps {
  worlds?: WorldInfo[];
  currentWorld?: string;
  onWorldChange?: (world: string) => void;
}

function renderNavbar(
  props: NavbarTestProps = {},
  initialEntry = "/start",
) {
  return render(
    <MemoryRouter initialEntries={[initialEntry]}>
      <Navbar
        worlds={props.worlds ?? []}
        currentWorld={props.currentWorld}
        onWorldChange={props.onWorldChange}
      />
      <Routes>
        <Route path="*" element={<LocationProbe />} />
      </Routes>
    </MemoryRouter>,
  );
}

/** The mobile-menu-toggle is the only unnamed button when the menu is closed. */
function unnamedButtons() {
  return screen.getAllByRole("button");
}

// Core-only workshop contract: only the available workshops are in the nav.
const availableLinks = NAV_LINKS;

describe("Navbar", () => {
  beforeEach(() => {
    (useLocalDevAuth as Mock).mockReturnValue({
      status: {
        mode: "disabled",
        enabled: false,
        authenticated: false,
        label: null,
      },
      isLoading: false,
      error: null,
      start: vi.fn(),
      logout: vi.fn(),
    });
    (getAuthStatus as Mock).mockResolvedValue({
      mode: "local-dev",
      enabled: true,
      authenticated: false,
      label: null,
    });
    (logoutSession as Mock).mockResolvedValue({
      mode: "local-dev",
      enabled: true,
      authenticated: false,
      label: null,
    });
    (getOnboardingStatus as Mock).mockReset();
    (getOnboardingStatus as Mock).mockResolvedValue({ completed: false });
    (getReadiness as Mock).mockReset();
    (getReadiness as Mock).mockResolvedValue({ cards: {} });
    (getAccountAvatar as Mock).mockReset();
    (getAccountAvatar as Mock).mockResolvedValue({ avatar: null });
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders the brand, every nav link, world selector, and avatar", () => {
    renderNavbar({ worlds });

    // Brand is the theme-aware wordmark image (LOGO-01): the accessible name
    // comes from its alt text, not a text node.
    expect(screen.getByAltText("Demiurgos")).toBeInTheDocument();
    for (const link of NAV_LINKS) {
      expect(
        screen.getByRole("button", { name: tEs(link.label) }),
      ).toBeInTheDocument();
    }
    // No current world → the selector shows the fallback label
    expect(screen.getByRole("button", { name: "Mundos" })).toBeInTheDocument();
  });

  it("makes every available Core nav link navigate to its workshop", async () => {
    const user = userEvent.setup();
    renderNavbar({ worlds });

    for (const link of availableLinks) {
      await user.click(screen.getByRole("button", { name: tEs(link.label) }));
      expect(screen.getByTestId("path")).toHaveTextContent(link.to);
    }
  });

  it("places Taller de Ideas between Taller de Herramientas and Taller de Mundo", () => {
    const availableLabels = NAV_LINKS.map((link) => tEs(link.label));
    expect(availableLabels).toEqual([
      "Taller de Herramientas",
      "Taller de Ideas",
      "Taller de Mundo",
    ]);

    renderNavbar({ worlds });

    // DOM order mirrors NAV_LINKS order: the ideas entry renders between the
    // two existing workshops in the desktop nav.
    const herramientas = screen.getByRole("button", { name: "Taller de Herramientas" });
    const ideas = screen.getByRole("button", { name: "Taller de Ideas" });
    const mundo = screen.getByRole("button", { name: "Taller de Mundo" });
    expect(
      herramientas.compareDocumentPosition(ideas) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    expect(
      ideas.compareDocumentPosition(mundo) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
  });

  it("hides legacy narrative phases and Taller de Publicación while unavailable", () => {
    renderNavbar({ worlds });

    for (const label of [
      "Personajes",
      "Escritura",
      "Planificar",
      "Revisar",
      "Taller de Publicación",
    ]) {
      expect(
        screen.queryByRole("button", { name: label }),
      ).not.toBeInTheDocument();
    }
  });

  it("shows the current world name in the world selector", () => {
    renderNavbar({ worlds, currentWorld: "Vibrantes" });

    expect(
      screen.getByRole("button", { name: "Vibrantes" }),
    ).toBeInTheDocument();
  });

  it("clicking the logo navigates to /wiki", async () => {
    const user = userEvent.setup();
    renderNavbar({ worlds }, "/wiki/Vibrantes/lore");

    await user.click(screen.getByAltText("Demiurgos"));

    expect(screen.getByTestId("path")).toHaveTextContent("/wiki");
  });

  it("clicking the avatar opens the local session control", async () => {
    const user = userEvent.setup();
    renderNavbar({ worlds });

    await user.click(screen.getByRole("button", { name: "Perfil" }));

    expect(screen.getByRole("dialog", { name: "Perfil" })).toBeInTheDocument();
    expect(screen.getByText(/Autenticación local desactivada/i)).toBeInTheDocument();
  });

  it("starts the explicit local session from the profile control", async () => {
    const user = userEvent.setup();
    const start = vi.fn().mockResolvedValue({
      mode: "local-dev",
      enabled: true,
      authenticated: true,
      label: "Local development user",
    });
    (useLocalDevAuth as Mock).mockReturnValue({
      status: {
        mode: "local-dev",
        enabled: true,
        authenticated: false,
        label: null,
      },
      isLoading: false,
      error: null,
      start,
      logout: vi.fn(),
    });

    renderNavbar({ worlds });
    await user.click(screen.getByRole("button", { name: "Perfil" }));
    await user.click(screen.getByRole("button", { name: "Iniciar sesión local" }));

    expect(start).toHaveBeenCalledOnce();
  });

  it("profile dropdown links to the settings page at /perfil", async () => {
    const user = userEvent.setup();
    renderNavbar({ worlds });

    await user.click(screen.getByRole("button", { name: "Perfil" }));
    await user.click(screen.getByRole("button", { name: "Configuración" }));

    expect(screen.getByTestId("path")).toHaveTextContent("/perfil");
  });

  it("profile dropdown exposes the bug-report entry and opens Perfil → Reporte de errores", async () => {
    const user = userEvent.setup();
    renderNavbar({ worlds });

    await user.click(screen.getByRole("button", { name: "Perfil" }));
    const report = screen.getByTestId("nav-report-bug");
    expect(report).toHaveTextContent("Reportar un error");
    await user.click(report);

    expect(screen.getByTestId("path")).toHaveTextContent(
      "/perfil?tab=reporte",
    );
    expect(screen.queryByRole("dialog", { name: "Perfil" })).not.toBeInTheDocument();
  });

  it("shows the account avatar in the avatar button when one is set", async () => {
    (getAccountAvatar as Mock).mockResolvedValue({
      avatar: "data:image/webp;base64,AAAA",
    });
    renderNavbar({ worlds });

    const image = await screen.findByTestId("nav-avatar-image");
    expect(image).toHaveAttribute("src", "data:image/webp;base64,AAAA");
    expect(image).toHaveClass("rounded-full");
    // The accessible name of the trigger stays "Perfil".
    expect(
      screen.getByRole("button", { name: "Perfil" }),
    ).toContainElement(image);
  });

  it("keeps the generic avatar icon when no avatar is set", async () => {
    renderNavbar({ worlds });

    await waitFor(() => expect(getAccountAvatar).toHaveBeenCalled());
    expect(screen.queryByTestId("nav-avatar-image")).not.toBeInTheDocument();
  });

  it("repaints the avatar button when the account avatar changes", async () => {
    renderNavbar({ worlds });
    await waitFor(() => expect(getAccountAvatar).toHaveBeenCalled());
    expect(screen.queryByTestId("nav-avatar-image")).not.toBeInTheDocument();

    act(() => {
      notifyAccountAvatarChanged("data:image/webp;base64,BBBB");
    });
    expect(await screen.findByTestId("nav-avatar-image")).toHaveAttribute(
      "src",
      "data:image/webp;base64,BBBB",
    );

    act(() => {
      notifyAccountAvatarChanged(null);
    });
    await waitFor(() =>
      expect(screen.queryByTestId("nav-avatar-image")).not.toBeInTheDocument(),
    );
  });

  it("world selector opens and reports the selection via onWorldChange after confirming", async () => {
    const user = userEvent.setup();
    const onWorldChange = vi.fn();
    renderNavbar({ worlds, onWorldChange });

    await user.click(screen.getByRole("button", { name: "Mundos" }));
    await user.click(screen.getByRole("option", { name: "Vibrantes" }));
    await user.click(screen.getByRole("button", { name: "Cambiar" }));

    expect(onWorldChange).toHaveBeenCalledWith("Vibrantes");
    // Dropdown closed after selection
    expect(screen.queryByRole("option")).not.toBeInTheDocument();
  });

  it("world selector asks for confirmation and does not navigate", async () => {
    const user = userEvent.setup();
    renderNavbar({ worlds });

    await user.click(screen.getByRole("button", { name: "Mundos" }));
    await user.click(screen.getByRole("option", { name: "Vibrantes" }));

    // Confirmation before any persistence — and no navigation away
    expect(
      screen.getByRole("dialog", { name: /cambiar mundo activo/i }),
    ).toBeInTheDocument();
    expect(screen.getByTestId("path")).toHaveTextContent("/start");

    await user.click(screen.getByRole("button", { name: "Cambiar" }));

    expect(localStorage.getItem(ACTIVE_WORLD_STORAGE_KEY)).toBe("Vibrantes");
    expect(screen.getByTestId("path")).toHaveTextContent("/start");
  });

  it("world selector cancel keeps the previous world and persists nothing", async () => {
    localStorage.setItem(ACTIVE_WORLD_STORAGE_KEY, "Vibrantes");
    const user = userEvent.setup();
    renderNavbar({ worlds });

    await user.click(screen.getByRole("button", { name: "Vibrantes" }));
    await user.click(screen.getByRole("option", { name: "Sombras" }));

    const dialog = screen.getByRole("dialog", { name: /cambiar mundo activo/i });
    await user.click(within(dialog).getByRole("button", { name: "Cancelar" }));

    expect(localStorage.getItem(ACTIVE_WORLD_STORAGE_KEY)).toBe("Vibrantes");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("Taller de Mundo navigates to the active world when one exists", async () => {
    localStorage.setItem(ACTIVE_WORLD_STORAGE_KEY, "Vibrantes");
    const user = userEvent.setup();
    renderNavbar({ worlds });

    await user.click(screen.getByRole("button", { name: "Taller de Mundo" }));

    expect(screen.getByTestId("path")).toHaveTextContent("/wiki/Vibrantes");
  });

  it("Taller de Mundo still leads to the workshop when no world is active", async () => {
    const user = userEvent.setup();
    renderNavbar({ worlds });

    await user.click(screen.getByRole("button", { name: "Taller de Mundo" }));

    expect(screen.getByTestId("path")).toHaveTextContent("/taller-mundo");
  });

  it("keeps Taller de Mundo active on a world-scoped relations route", () => {
    renderNavbar(
      { worlds },
      "/taller-mundo/Vibrantes/relaciones-canon/grafo",
    );

    expect(
      screen.getByRole("button", { name: "Taller de Mundo" }),
    ).toHaveAttribute("aria-current", "page");
  });

  it("shows 'No hay mundos' when the world list is empty", async () => {
    const user = userEvent.setup();
    renderNavbar({ worlds: [] });

    await user.click(screen.getByRole("button", { name: "Mundos" }));

    expect(screen.getByText("No hay mundos")).toBeInTheDocument();
  });

  it("syncs worlds into the selector when the prop arrives after mount (F5 reload)", async () => {
    const user = userEvent.setup();
    // On a hard reload, SWR mounts with an empty list and the real worlds
    // arrive after the fetch resolves — the selector must show them (and the
    // `+ Nuevo mundo` entry), not stay frozen on the initial empty state.
    const view = renderNavbar({ worlds: [] });

    view.rerender(
      <MemoryRouter initialEntries={["/start"]}>
        <Navbar worlds={worlds} onWorldChange={undefined} />
        <Routes>
          <Route path="*" element={<LocationProbe />} />
        </Routes>
      </MemoryRouter>,
    );

    await user.click(screen.getByRole("button", { name: "Mundos" }));

    expect(screen.getByRole("option", { name: "Vibrantes" })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "Sombras" })).toBeInTheDocument();
    expect(screen.getByRole("menuitem", { name: "+ Nuevo mundo" })).toBeInTheDocument();
  });

  it("mobile toggle opens the nav menu (links duplicated)", async () => {
    const user = userEvent.setup();
    renderNavbar({ worlds });

    const buttons = unnamedButtons();
    await user.click(buttons[buttons.length - 1]);

    // Desktop nav + mobile menu
    expect(
      screen.getAllByRole("button", { name: "Taller de Mundo" }),
    ).toHaveLength(2);
  });

  it("mobile available link navigates and closes the menu", async () => {
    const user = userEvent.setup();
    renderNavbar({ worlds });

    const buttons = unnamedButtons();
    await user.click(buttons[buttons.length - 1]);
    await user.click(screen.getAllByRole("button", { name: "Taller de Mundo" })[1]);

    expect(screen.getByTestId("path")).toHaveTextContent("/taller-mundo");
    // Menu closed → only the desktop nav link remains
    expect(
      screen.getAllByRole("button", { name: "Taller de Mundo" }),
    ).toHaveLength(1);
  });

  it("shows the configuration-status pill with the pending optional count and opens the summary", async () => {
    (getOnboardingStatus as Mock).mockResolvedValue({ completed: true });
    (getReadiness as Mock).mockResolvedValue({
      cards: { assistant: "pending", telegram: "pending", backup: "configured" },
    });
    const user = userEvent.setup();
    renderNavbar({ worlds }, "/wiki");

    const pill = await screen.findByTestId("config-status-pill");
    expect(pill).toHaveTextContent(
      tEs("nav.configPill.pendingMany", { count: 2 }),
    );
    // The compact visible label keeps the full detail in its accessible name.
    expect(pill).toHaveAttribute(
      "aria-label",
      `${tEs("nav.configPill.aria")}: ${tEs("nav.configPill.detailPendingMany", { count: 2 })}`,
    );

    await user.click(pill);
    expect(screen.getByTestId("path")).toHaveTextContent("/onboarding?resumen=1");
  });

  it("hides the configuration pill once every optional capability is configured", async () => {
    (getOnboardingStatus as Mock).mockResolvedValue({ completed: true });
    (getReadiness as Mock).mockResolvedValue({
      cards: { assistant: "configured", telegram: "configured", backup: "configured" },
    });
    renderNavbar({ worlds }, "/wiki");

    await waitFor(() => expect(getReadiness).toHaveBeenCalled());
    expect(screen.queryByTestId("config-status-pill")).not.toBeInTheDocument();
  });

  it("refreshes the configuration-status pill when a configuration section reports a save", async () => {
    (getOnboardingStatus as Mock).mockResolvedValue({ completed: true });
    (getReadiness as Mock)
      .mockResolvedValueOnce({
        cards: { assistant: "pending", telegram: "pending", backup: "pending" },
      })
      .mockResolvedValue({
        cards: { assistant: "configured", telegram: "pending", backup: "pending" },
      });
    renderNavbar({ worlds }, "/wiki");

    const pill = await screen.findByTestId("config-status-pill");
    expect(pill).toHaveTextContent(
      tEs("nav.configPill.pendingMany", { count: 3 }),
    );

    act(() => {
      notifyConfigStatusChanged();
    });
    await waitFor(() =>
      expect(screen.getByTestId("config-status-pill")).toHaveTextContent(
        tEs("nav.configPill.pendingMany", { count: 2 }),
      ),
    );
  });

  it("refreshes the configuration-status pill on the next route after configuring a capability", async () => {
    (getOnboardingStatus as Mock).mockResolvedValue({ completed: true });
    (getReadiness as Mock)
      .mockResolvedValueOnce({
        cards: { assistant: "pending", telegram: "pending", backup: "configured" },
      })
      .mockResolvedValue({
        cards: { assistant: "configured", telegram: "pending", backup: "configured" },
      });
    const user = userEvent.setup();
    renderNavbar({ worlds }, "/perfil");

    const pill = await screen.findByTestId("config-status-pill");
    expect(pill).toHaveTextContent(
      tEs("nav.configPill.pendingMany", { count: 2 }),
    );

    await user.click(screen.getByRole("button", { name: "Taller de Mundo" }));
    await waitFor(() =>
      expect(screen.getByTestId("config-status-pill")).toHaveTextContent(
        tEs("nav.configPill.pendingOne"),
      ),
    );
  });

  it("hides the configuration pill when onboarding is not completed", async () => {
    renderNavbar({ worlds }, "/wiki");
    await waitFor(() => expect(getOnboardingStatus).toHaveBeenCalled());
    expect(screen.queryByTestId("config-status-pill")).not.toBeInTheDocument();
  });
  it("marks Taller de Mundo current on the bare /wiki world picker (frontend-hygiene S8)", () => {
    renderNavbar({ worlds }, "/wiki");
    const link = screen.getAllByRole("button", { name: "Taller de Mundo" })[0];
    expect(link).toHaveAttribute("aria-current", "page");
  });

});

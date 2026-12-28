import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import {
  MemoryRouter,
  Route,
  Routes,
  useLocation,
  useParams,
} from "react-router-dom";
import { renderHook } from "@testing-library/react";
import Onboarding from "@/pages/Onboarding";
import { useOnboardingGate } from "@/hooks/useOnboardingGate";
import { ApiError } from "@/api/types";
import { FIRST_VALUE_HANDOFF_PENDING_KEY } from "@/lib/constants";
import { ACTIVE_WORLD_STORAGE_KEY } from "@/lib/currentWorld";
import { tEs } from "@/__tests__/i18nTestUtils";

vi.mock("@/api/onboarding", () => ({
  getOnboardingStatus: vi.fn(),
  submitStep0: vi.fn(),
  createWorld: vi.fn(),
  getReadiness: vi.fn(),
}));

// The shared LocaleForm prefills step 0 from the saved locale; resolve it
// locally so the suite stays hermetic and fast.
vi.mock("@/api/config", () => ({
  getLocale: vi.fn(),
}));

vi.mock("@/api/contentRoot", () => ({
  getContentRoot: vi.fn(),
  setContentRoot: vi.fn(),
  commitContentFolderStep: vi.fn(),
}));

vi.mock("@/api/wiki", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/api/wiki")>();
  return {
    ...original,
    listWorlds: vi.fn(),
    getAuthStatus: vi.fn(),
    createAccount: vi.fn(),
  };
});

import {
  createWorld,
  getOnboardingStatus,
  getReadiness,
  submitStep0,
} from "@/api/onboarding";
import { getLocale } from "@/api/config";
import { commitContentFolderStep, getContentRoot } from "@/api/contentRoot";
import { createAccount, getAuthStatus, listWorlds } from "@/api/wiki";
import type { Mock } from "vitest";

const CREDENTIALS_AUTH = {
  mode: "credentials",
  enabled: true,
  authenticated: false,
  label: null,
  provider: "credentials",
};

const FRESH_STATUS = {
  completed: false,
  current_step: "step0",
  completed_steps: [],
  pending_steps: ["step0", "account", "ai", "telegram", "world", "backup_handoff", "ready"],
  remote_pending: ["ai", "telegram", "backup_handoff"],
  blocking_pending: ["step0"],
};

/** After step 0 the backend derives the BLOCKING account step (R-AC-01). */
const STEP0_DONE_STATUS = {
  ...FRESH_STATUS,
  current_step: "account",
  completed_steps: ["step0"],
  pending_steps: ["account", "ai", "telegram", "world", "backup_handoff", "ready"],
  blocking_pending: ["account"],
};

/** After the account step the flow resumes at the world step. */
const ACCOUNT_DONE_STATUS = {
  ...FRESH_STATUS,
  current_step: "world",
  completed_steps: ["step0", "account"],
  pending_steps: ["ai", "telegram", "world", "backup_handoff", "ready"],
  blocking_pending: ["world"],
};

/** After the first world exists the install is completed (summary view). */
const COMPLETED_STATUS = {
  ...FRESH_STATUS,
  completed: true,
  current_step: "ready",
  completed_steps: ["step0", "account", "content_folder", "world", "ready"],
  pending_steps: ["ai", "telegram", "backup_handoff"],
  blocking_pending: [],
};

const READINESS = {
  local_editor: { probe: "local_editor", ok: true, detail: "storage round-trip ok" },
  cards: {
    assistant: "pending",
    telegram: "pending",
    backup: "pending",
    identity: "configured",
    world: "configured",
    locale: "configured",
    offline: "configured",
    import: "pending",
  },
  legacy: [],
};

const CONTENT_ROOT = {
  path: "/home/autora/Documentos/Demiurgos",
  origin: "pointer",
  configured: true,
  recorded_path: "/home/autora/Documentos/Demiurgos",
  pending_restart: false,
  pinned: false,
  usable: true,
  worlds: 0,
  disk: { free_bytes: 48_000_000_000, total_bytes: 500_000_000_000, volume: null },
  mode: "unknown",
  warning: null,
  reason: null,
};

function renderOnboarding(initialEntry = "/onboarding") {
  return render(
    <MemoryRouter initialEntries={[initialEntry]}>
      <Routes>
        <Route path="/onboarding" element={<Onboarding />} />
        <Route path="/wiki" element={<div data-testid="wiki-home">wiki</div>} />
        <Route
          path="/wiki/:mundo"
          element={<WikiWorldProbe />}
        />
        <Route path="/perfil" element={<ProfileProbe />} />
      </Routes>
    </MemoryRouter>,
  );
}

/** Probe rendering the current :mundo param, to assert the landing world. */
function WikiWorldProbe() {
  const { mundo } = useParams<{ mundo: string }>();
  return <div data-testid="wiki-world">world:{mundo}</div>;
}

/** Probe rendering the profile path + query, to assert deep links. */
function ProfileProbe() {
  const location = useLocation();
  return (
    <div data-testid="perfil">
      {location.pathname}
      {location.search}
    </div>
  );
}

describe("useOnboardingGate (ONB-1.1 first-run gate)", () => {
  beforeEach(() => {
    (getOnboardingStatus as Mock).mockReset();
    (listWorlds as Mock).mockReset();
  });

  it("forces onboarding on a fresh installation (no world, not completed)", async () => {
    (getOnboardingStatus as Mock).mockResolvedValue(FRESH_STATUS);
    (listWorlds as Mock).mockResolvedValue([]);
    const { result } = renderHook(() => useOnboardingGate());
    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(result.current.needsOnboarding).toBe(true);
  });

  it("does NOT force onboarding when a world already exists", async () => {
    (getOnboardingStatus as Mock).mockResolvedValue(FRESH_STATUS);
    (listWorlds as Mock).mockResolvedValue([{ name: "vibrantes" }]);
    const { result } = renderHook(() => useOnboardingGate());
    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(result.current.needsOnboarding).toBe(false);
  });

  it("does NOT force onboarding when already completed", async () => {
    (getOnboardingStatus as Mock).mockResolvedValue({
      ...FRESH_STATUS, completed: true, current_step: "ready",
    });
    (listWorlds as Mock).mockResolvedValue([]);
    const { result } = renderHook(() => useOnboardingGate());
    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(result.current.needsOnboarding).toBe(false);
  });
});

describe("Onboarding page (ONB-1.1/ONB-1.4 + account step R-AC-01)", () => {
  beforeEach(() => {
    (getOnboardingStatus as Mock).mockReset();
    (submitStep0 as Mock).mockReset();
    (createWorld as Mock).mockReset();
    (getAuthStatus as Mock).mockReset();
    (createAccount as Mock).mockReset();
    (getLocale as Mock).mockReset();
    (getLocale as Mock).mockResolvedValue({
      ui: "es",
      conversation: "es",
      content: "es",
      region: null,
      region_explicit: false,
      iana_timezone: "UTC",
    });
    (getAuthStatus as Mock).mockResolvedValue(CREDENTIALS_AUTH);
    (getReadiness as Mock).mockReset();
    (getReadiness as Mock).mockResolvedValue(READINESS);
    (getContentRoot as Mock).mockReset();
    (getContentRoot as Mock).mockResolvedValue(CONTENT_ROOT);
    (commitContentFolderStep as Mock).mockReset();
    (commitContentFolderStep as Mock).mockResolvedValue({} as never);
    (listWorlds as Mock).mockReset();
    (listWorlds as Mock).mockResolvedValue([]);
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("shows step 0 (locale) with the progress rail map and the plan", async () => {
    (getOnboardingStatus as Mock).mockResolvedValue(FRESH_STATUS);
    renderOnboarding();

    expect(
      await screen.findByRole("heading", { name: tEs("onboarding.title") }),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Idioma de la interfaz")).toBeInTheDocument();
    expect(screen.getByLabelText(tEs("locale.conversation"))).toBeInTheDocument();
    expect(screen.getByLabelText(tEs("locale.content"))).toBeInTheDocument();

    const rail = screen.getByRole("complementary", {
      name: tEs("onboarding.rail.aria"),
    });
    expect(
      within(rail).getByText(tEs("onboarding.rail.progress", { current: 1, total: 4 })),
    ).toBeInTheDocument();
    expect(within(rail).getByText(tEs("onboarding.rail.minutes"))).toBeInTheDocument();
    const stepKeys = [
      "onboarding.rail.step.language",
      "onboarding.rail.step.account",
      "onboarding.rail.step.folder",
      "onboarding.rail.step.world",
      "onboarding.rail.step.assistant",
      "onboarding.rail.step.telegram",
      "onboarding.rail.step.backup",
    ] as const;
    for (const key of stepKeys) {
      expect(within(rail).getByText(tEs(key))).toBeInTheDocument();
    }
    expect(within(rail).getByText(tEs("onboarding.rail.required"))).toBeInTheDocument();
    expect(within(rail).getByText(tEs("onboarding.rail.optional"))).toBeInTheDocument();
    expect(within(rail).getByText(tEs("onboarding.rail.note"))).toBeInTheDocument();

    // "Lo que sigue" plan strip
    expect(
      screen.getByText(tEs("onboarding.welcome.planLabel")),
    ).toBeInTheDocument();
    expect(
      screen.getByText(tEs("onboarding.welcome.planWorld")),
    ).toBeInTheDocument();
  });

  it("submits three independent languages + region + IANA timezone", async () => {
    (getOnboardingStatus as Mock).mockResolvedValue(FRESH_STATUS);
    (submitStep0 as Mock).mockResolvedValue(STEP0_DONE_STATUS);
    const user = userEvent.setup();
    renderOnboarding();

    await screen.findByRole("heading", { name: tEs("onboarding.title") });
    await user.selectOptions(screen.getByLabelText("Idioma de la interfaz"), "en");
    const regionSelect = screen.getByLabelText(/Región \(opcional/);
    expect(regionSelect).toHaveRole("combobox");
    await user.selectOptions(regionSelect, "AR");
    // Grid layout: choosing a region is itself the explicit override; the
    // stacked-only checkbox is not rendered in onboarding.
    expect(screen.queryByLabelText(/Confirmo la región/)).toBeNull();
    await user.selectOptions(
      screen.getByLabelText(/Zona horaria/),
      "Europe/Madrid",
    );
    await user.click(screen.getByRole("button", { name: "Continuar" }));

    await waitFor(() =>
      expect(submitStep0).toHaveBeenCalledWith({
        ui: "en",
        conversation: "en",
        content: "en",
        conversation_explicit: false,
        content_explicit: false,
        region: "AR",
        region_explicit: true,
        iana_timezone: "Europe/Madrid",
      }),
    );
    // After step 0, the BLOCKING account step is offered (not step 0 again).
    expect(await screen.findByRole("heading", { name: tEs("onboarding.account.title") })).toBeInTheDocument();
  });

  it("creates the account and shows the recovery words exactly once", async () => {
    (getOnboardingStatus as Mock)
      .mockResolvedValueOnce(STEP0_DONE_STATUS)
      .mockResolvedValue(ACCOUNT_DONE_STATUS);
    (createAccount as Mock).mockResolvedValue({
      username: "el-autor",
      words: "alpha beta gamma delta",
    });
    const user = userEvent.setup();
    renderOnboarding();

    await screen.findByRole("heading", { name: tEs("onboarding.account.title") });
    await user.type(screen.getByLabelText("Usuario"), "el-autor");
    await user.type(screen.getByLabelText("Contraseña (opcional)"), "clave-fuerte");
    await user.click(screen.getByRole("button", { name: "Crear cuenta" }));

    await waitFor(() =>
      expect(createAccount).toHaveBeenCalledWith("el-autor", "clave-fuerte"),
    );

    // The words are shown once (S-AC-01a) as a numbered grid with the loss
    // warning (R-NF-03); continuing requires the explicit confirmation.
    const wordsGrid = await screen.findByTestId("onboarding-words");
    for (const word of ["alpha", "beta", "gamma", "delta"]) {
      expect(within(wordsGrid).getByText(word)).toBeInTheDocument();
    }
    expect(screen.getByText(tEs("onboarding.words.warning"))).toBeInTheDocument();

    const continueButton = screen.getByRole("button", {
      name: tEs("common.continue"),
    });
    expect(continueButton).toBeDisabled();
    await user.click(screen.getByLabelText(tEs("onboarding.words.savedLabel")));
    expect(continueButton).toBeEnabled();
    await user.click(continueButton);

    // Words never shown again; the world step is offered next.
    expect(screen.queryByTestId("onboarding-words")).not.toBeInTheDocument();
    expect(
      await screen.findByRole("heading", { name: tEs("onboarding.world.title") }),
    ).toBeInTheDocument();
  });

  it("copies and downloads the recovery words, and shows an eye toggle on the password", async () => {
    (getOnboardingStatus as Mock).mockResolvedValue(STEP0_DONE_STATUS);
    (createAccount as Mock).mockResolvedValue({
      username: "el-autor",
      words: "alpha beta gamma delta",
    });
    const user = userEvent.setup();
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText },
      configurable: true,
    });
    const createObjectURL = vi.fn().mockReturnValue("blob:words");
    const revokeObjectURL = vi.fn();
    Object.defineProperty(URL, "createObjectURL", {
      value: createObjectURL,
      configurable: true,
    });
    Object.defineProperty(URL, "revokeObjectURL", {
      value: revokeObjectURL,
      configurable: true,
    });
    const anchorClick = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(() => undefined);

    renderOnboarding();

    await screen.findByRole("heading", { name: tEs("onboarding.account.title") });
    await user.type(screen.getByLabelText("Usuario"), "el-autor");

    const password = screen.getByLabelText(tEs("onboarding.account.password"));
    await user.type(password, "clave-fuerte");
    expect(password).toHaveAttribute("type", "password");
    await user.click(screen.getByRole("button", { name: "Mostrar" }));
    expect(password).toHaveAttribute("type", "text");
    await user.click(screen.getByRole("button", { name: "Ocultar" }));
    expect(password).toHaveAttribute("type", "password");

    await user.click(screen.getByRole("button", { name: "Crear cuenta" }));
    await screen.findByTestId("onboarding-words");

    await user.click(
      screen.getByRole("button", { name: tEs("onboarding.words.copy") }),
    );
    expect(writeText).toHaveBeenCalledWith("alpha beta gamma delta");
    expect(
      await screen.findByRole("button", { name: tEs("onboarding.words.copied") }),
    ).toBeInTheDocument();

    await user.click(
      screen.getByRole("button", { name: tEs("onboarding.words.download") }),
    );
    expect(createObjectURL).toHaveBeenCalledTimes(1);
    expect(anchorClick).toHaveBeenCalledTimes(1);
  });

  it("creates a passwordless account (empty password → undefined)", async () => {
    (getOnboardingStatus as Mock).mockResolvedValue(STEP0_DONE_STATUS);
    (createAccount as Mock).mockResolvedValue({
      username: "el-autor",
      words: "alpha beta gamma delta",
    });
    const user = userEvent.setup();
    renderOnboarding();

    await screen.findByRole("heading", { name: tEs("onboarding.account.title") });
    await user.type(screen.getByLabelText("Usuario"), "el-autor");
    await user.click(screen.getByRole("button", { name: "Crear cuenta" }));

    await waitFor(() =>
      expect(createAccount).toHaveBeenCalledWith("el-autor", undefined),
    );
  });

  it("goes back from the account step to adjust locale and returns after saving", async () => {
    (getOnboardingStatus as Mock).mockResolvedValue(STEP0_DONE_STATUS);
    (submitStep0 as Mock).mockResolvedValue(STEP0_DONE_STATUS);
    const user = userEvent.setup();
    renderOnboarding();

    await screen.findByRole("heading", { name: tEs("onboarding.account.title") });
    await user.click(screen.getByRole("button", { name: tEs("common.back") }));

    // Back on step 0 with the shared LocaleForm prefilled from the saved locale.
    expect(
      await screen.findByRole("heading", { name: tEs("onboarding.title") }),
    ).toBeInTheDocument();
    expect(screen.getByLabelText(tEs("locale.ui"))).toHaveValue("es");

    await user.click(
      screen.getByRole("button", { name: tEs("common.continue") }),
    );
    await waitFor(() => expect(submitStep0).toHaveBeenCalledTimes(1));
    expect(
      await screen.findByRole("heading", { name: tEs("onboarding.account.title") }),
    ).toBeInTheDocument();
  });

  it("goes back from the world step to review the content folder and returns", async () => {
    (getOnboardingStatus as Mock).mockResolvedValue(ACCOUNT_DONE_STATUS);
    const user = userEvent.setup();
    renderOnboarding();

    await screen.findByRole("heading", { name: tEs("onboarding.world.title") });
    await user.click(screen.getByRole("button", { name: tEs("common.back") }));

    expect(
      await screen.findByRole("heading", { name: tEs("onboarding.folder.title") }),
    ).toBeInTheDocument();
    await user.click(
      screen.getByRole("button", {
        name: new RegExp(tEs("onboarding.folder.accept"), "i"),
      }),
    );

    await waitFor(() =>
      expect(commitContentFolderStep).toHaveBeenCalledTimes(1),
    );
    expect(
      await screen.findByRole("heading", { name: tEs("onboarding.world.title") }),
    ).toBeInTheDocument();
  });

  it("shows the account step even outside credentials mode (no authMode guard)", async () => {
    // vault-settings-configure: the account step is ALWAYS active on a fresh
    // install (R-AC-01) — the old `authMode === "credentials"` guard is gone,
    // so local-dev/disabled onboarding offers the account step too (S-AC-01b).
    (getAuthStatus as Mock).mockResolvedValue({
      mode: "local-dev",
      enabled: true,
      authenticated: true,
      label: "Local development user",
      provider: "local-dev",
    });
    (getOnboardingStatus as Mock).mockResolvedValue(STEP0_DONE_STATUS);
    renderOnboarding();

    expect(
      await screen.findByRole("heading", { name: tEs("onboarding.account.title") }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { name: tEs("onboarding.world.title") }),
    ).not.toBeInTheDocument();
  });

  it("resumes at the account step after a restart: step 0 is never replayed", async () => {
    (getOnboardingStatus as Mock).mockResolvedValue(STEP0_DONE_STATUS);
    renderOnboarding();

    expect(
      await screen.findByRole("heading", { name: tEs("onboarding.account.title") }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { name: /Paso 1: idioma/ }),
    ).not.toBeInTheDocument();
  });

  it("creates a world, shows the summary, and enters the world only on demand", async () => {
    (getOnboardingStatus as Mock)
      .mockResolvedValueOnce(ACCOUNT_DONE_STATUS)
      .mockResolvedValue(COMPLETED_STATUS);
    (createWorld as Mock).mockResolvedValue({
      kind: "created",
      name: "mi-mundo",
      path: "/x",
      message: "",
    });
    (listWorlds as Mock).mockResolvedValue([
      { name: "mi-mundo", path: "/x", lore_count: 0, character_count: 0, reference_count: 0 },
    ]);
    const user = userEvent.setup();
    renderOnboarding();

    await screen.findByRole("heading", { name: tEs("onboarding.world.title") });
    await user.type(screen.getByLabelText("Nombre del mundo"), "mi-mundo");
    await user.click(screen.getByRole("button", { name: "Crear mundo" }));

    await waitFor(() => expect(createWorld).toHaveBeenCalledWith("mi-mundo", true));

    // Summary first: required 4 of 4 vs optional 0 of 3. The first-value
    // handoff is NOT armed until the author enters the world.
    expect(
      await screen.findByRole("heading", { name: tEs("onboarding.summary.title") }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(tEs("onboarding.summary.requiredPill")),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        tEs("onboarding.summary.optionalPill", { configured: 0, total: 3 }),
      ),
    ).toBeInTheDocument();
    expect(localStorage.getItem(FIRST_VALUE_HANDOFF_PENDING_KEY)).toBeNull();

    await user.click(
      screen.getByRole("button", { name: tEs("onboarding.summary.enterWorld") }),
    );
    expect(await screen.findByTestId("wiki-world")).toHaveTextContent(
      "world:mi-mundo",
    );
    expect(localStorage.getItem(FIRST_VALUE_HANDOFF_PENDING_KEY)).toBe(
      '["mi-mundo"]',
    );
  });

  it("shows the collision error and sets no pending flag", async () => {
    (getOnboardingStatus as Mock).mockResolvedValue(ACCOUNT_DONE_STATUS);
    (createWorld as Mock).mockResolvedValue({
      kind: "collision",
      name: "mi-mundo",
      path: null,
      message: "Ya existe un mundo con ese nombre",
    });
    const user = userEvent.setup();
    renderOnboarding();

    await screen.findByRole("heading", { name: tEs("onboarding.world.title") });
    await user.type(screen.getByLabelText("Nombre del mundo"), "mi-mundo");
    await user.click(screen.getByRole("button", { name: "Crear mundo" }));

    expect(
      await screen.findByRole("alert"),
    ).toHaveTextContent(/ya existe un mundo/i);
    expect(localStorage.getItem(FIRST_VALUE_HANDOFF_PENDING_KEY)).toBeNull();
    expect(screen.queryByTestId("wiki-world")).not.toBeInTheDocument();
  });

  it("shows the invalid-name error and sets no pending flag", async () => {
    (getOnboardingStatus as Mock).mockResolvedValue(ACCOUNT_DONE_STATUS);
    (createWorld as Mock).mockResolvedValue({
      kind: "invalid_name",
      name: "mi-mundo",
      path: null,
      message: "El nombre no es válido",
    });
    const user = userEvent.setup();
    renderOnboarding();

    await screen.findByRole("heading", { name: tEs("onboarding.world.title") });
    await user.type(screen.getByLabelText("Nombre del mundo"), "mi-mundo");
    await user.click(screen.getByRole("button", { name: "Crear mundo" }));

    expect(
      await screen.findByRole("alert"),
    ).toHaveTextContent(/no es válido/i);
    expect(localStorage.getItem(FIRST_VALUE_HANDOFF_PENDING_KEY)).toBeNull();
    expect(screen.queryByTestId("wiki-world")).not.toBeInTheDocument();
  });

  it("preserves /wiki landing for already_exists with no pending flag", async () => {
    (getOnboardingStatus as Mock).mockResolvedValue(ACCOUNT_DONE_STATUS);
    (createWorld as Mock).mockResolvedValue({
      kind: "already_exists",
      name: "mi-mundo",
      path: "/x",
      message: "",
    });
    const user = userEvent.setup();
    renderOnboarding();

    await screen.findByRole("heading", { name: tEs("onboarding.world.title") });
    await user.type(screen.getByLabelText("Nombre del mundo"), "mi-mundo");
    await user.click(screen.getByRole("button", { name: "Crear mundo" }));

    expect(await screen.findByTestId("wiki-home")).toBeInTheDocument();
    expect(localStorage.getItem(FIRST_VALUE_HANDOFF_PENDING_KEY)).toBeNull();
  });

  it("preserves /wiki landing for io_error with no pending flag", async () => {
    (getOnboardingStatus as Mock).mockResolvedValue(ACCOUNT_DONE_STATUS);
    (createWorld as Mock).mockResolvedValue({
      kind: "io_error",
      name: "mi-mundo",
      path: null,
      message: "No se pudo escribir el mundo",
    });
    const user = userEvent.setup();
    renderOnboarding();

    await screen.findByRole("heading", { name: tEs("onboarding.world.title") });
    await user.type(screen.getByLabelText("Nombre del mundo"), "mi-mundo");
    await user.click(screen.getByRole("button", { name: "Crear mundo" }));

    expect(await screen.findByTestId("wiki-home")).toBeInTheDocument();
    expect(localStorage.getItem(FIRST_VALUE_HANDOFF_PENDING_KEY)).toBeNull();
  });

  it("surfaces a clear hint when a gated write is unauthenticated (fail closed)", async () => {
    (getOnboardingStatus as Mock).mockResolvedValue(FRESH_STATUS);
    (submitStep0 as Mock).mockRejectedValue(new ApiError(401, "Authentication required."));
    const user = userEvent.setup();
    renderOnboarding();

    await screen.findByRole("heading", { name: tEs("onboarding.title") });
    await user.click(screen.getByRole("button", { name: "Continuar" }));

    expect(
      await screen.findByText(/La sesión expiró/i),
    ).toBeInTheDocument();
  });

  it("summary lists optional capabilities as pending with direct profile entries (resumen=1)", async () => {
    (getOnboardingStatus as Mock).mockResolvedValue(COMPLETED_STATUS);
    (listWorlds as Mock).mockResolvedValue([
      { name: "mi-mundo", path: "/x", lore_count: 0, character_count: 0, reference_count: 0 },
    ]);
    const user = userEvent.setup();
    renderOnboarding("/onboarding?resumen=1");

    expect(
      await screen.findByRole("heading", { name: tEs("onboarding.summary.title") }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(tEs("onboarding.summary.requiredPill")),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        tEs("onboarding.summary.optionalPill", { configured: 0, total: 3 }),
      ),
    ).toBeInTheDocument();
    const optionalSection = screen.getByRole("region", {
      name: tEs("onboarding.summary.optionalAria"),
    });
    expect(
      within(optionalSection).getByText(
        tEs("onboarding.summary.optional.assistant.title"),
      ),
    ).toBeInTheDocument();
    expect(
      within(optionalSection).getByText(
        tEs("onboarding.summary.optional.telegram.title"),
      ),
    ).toBeInTheDocument();
    expect(
      within(optionalSection).getByText(
        tEs("onboarding.summary.optional.backup.title"),
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText(tEs("onboarding.rail.requiredComplete")),
    ).toBeInTheDocument();

    // Every optional item is actionable (no "resume from the Profile" dead end).
    const configureButtons = screen.getAllByRole("button", {
      name: tEs("onboarding.summary.configureNow"),
    });
    expect(configureButtons).toHaveLength(3);

    await user.click(configureButtons[0]);
    expect(await screen.findByTestId("perfil")).toHaveTextContent(
      "/perfil?tab=conexiones",
    );
  });

  it("summary entry via ?resumen=1 preserves the active world and does not re-arm the handoff", async () => {
    localStorage.setItem(ACTIVE_WORLD_STORAGE_KEY, "otro-mundo");
    (getOnboardingStatus as Mock).mockResolvedValue(COMPLETED_STATUS);
    (listWorlds as Mock).mockResolvedValue([
      { name: "Marescalia", path: "/x", lore_count: 1, character_count: 0, reference_count: 0 },
      { name: "otro-mundo", path: "/y", lore_count: 1, character_count: 0, reference_count: 0 },
    ]);
    const user = userEvent.setup();
    renderOnboarding("/onboarding?resumen=1");

    await screen.findByRole("heading", { name: tEs("onboarding.summary.title") });
    // The required world row reflects the active world, not worlds[0].
    expect(await screen.findByText(/otro-mundo/)).toBeInTheDocument();

    await user.click(
      screen.getByRole("button", { name: tEs("onboarding.summary.enterWorld") }),
    );
    expect(await screen.findByTestId("wiki-world")).toHaveTextContent(
      "world:otro-mundo",
    );
    // Opening the configuration summary must not switch the active world nor
    // re-arm the first-value handoff bubble.
    expect(localStorage.getItem(ACTIVE_WORLD_STORAGE_KEY)).toBe("otro-mundo");
    expect(localStorage.getItem(FIRST_VALUE_HANDOFF_PENDING_KEY)).toBeNull();
  });

  it("marks optional capabilities as configured from readiness and links backup to its section", async () => {
    (getOnboardingStatus as Mock).mockResolvedValue(COMPLETED_STATUS);
    (getReadiness as Mock).mockResolvedValue({
      ...READINESS,
      cards: { ...READINESS.cards, assistant: "configured", telegram: "configured" },
    });
    const user = userEvent.setup();
    renderOnboarding("/onboarding?resumen=1");

    await screen.findByRole("heading", { name: tEs("onboarding.summary.title") });
    await waitFor(() =>
      expect(
        screen.getByText(
          tEs("onboarding.summary.optionalPill", { configured: 2, total: 3 }),
        ),
      ).toBeInTheDocument(),
    );
    expect(
      screen.getAllByRole("button", { name: tEs("onboarding.summary.review") }),
    ).toHaveLength(2);
    await user.click(
      screen.getByRole("button", { name: tEs("onboarding.summary.configureNow") }),
    );
    expect(await screen.findByTestId("perfil")).toHaveTextContent(
      "/perfil?tab=respaldo",
    );
  });

  it("does not treat ?resumen=1 as a summary while the install is still incomplete", async () => {
    (getOnboardingStatus as Mock).mockResolvedValue(FRESH_STATUS);
    renderOnboarding("/onboarding?resumen=1");

    expect(
      await screen.findByRole("heading", { name: tEs("onboarding.title") }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { name: tEs("onboarding.summary.title") }),
    ).not.toBeInTheDocument();
  });

  it("prefills step 0 from the saved locale via the shared LocaleForm (REQ-PIA-12)", async () => {
    // The extracted locale form loads GET /api/locale on mount, so the
    // onboarding step reflects the persisted values instead of hardcoded
    // defaults (the reconfigure path this replaces is retired).
    (getOnboardingStatus as Mock).mockResolvedValue(FRESH_STATUS);
    (getLocale as Mock).mockResolvedValue({
      ui: "en",
      conversation: "en",
      content: "es",
      region: "MX",
      region_explicit: true,
      iana_timezone: "America/Mexico_City",
    });
    renderOnboarding();

    await screen.findByRole("heading", { name: tEs("onboarding.title") });
    expect(screen.getByLabelText("Idioma de la interfaz")).toHaveValue("en");
    // AD-7: without explicit domain flags the conversation/content selects
    // prefill as "inherit" (""), resolving to the ui value on save.
    expect(screen.getByLabelText(tEs("locale.conversation"))).toHaveValue("");
    expect(screen.getByLabelText(tEs("locale.content"))).toHaveValue("");
    expect(screen.getByLabelText(/Región \(opcional/)).toHaveValue("MX");
    expect(screen.queryByLabelText(/Confirmo la región/)).toBeNull();
    // The timezone control is a dropdown and the stored zone is the selected
    // option (labelled with its main city), not a raw free-text value.
    const tzSelect = screen.getByLabelText(/Zona horaria/);
    expect(tzSelect).toHaveRole("combobox");
    expect(tzSelect).toHaveValue("America/Mexico_City");
    expect(
      (
        screen.getByRole("option", {
          name: "America/Mexico_City - Mexico City",
        }) as HTMLOptionElement
      ).selected,
    ).toBe(true);
  });

  it("renders the timezone field as a grouped select, not a free-text input", async () => {
    (getOnboardingStatus as Mock).mockResolvedValue(FRESH_STATUS);
    renderOnboarding();

    await screen.findByRole("heading", { name: tEs("onboarding.title") });
    const tzSelect = screen.getByLabelText(/Zona horaria/);

    // Under the old free-text implementation this control was an <input>
    // (role "textbox", tagName "INPUT"), so both assertions fail there.
    expect(tzSelect).toHaveRole("combobox");
    expect(tzSelect.tagName).toBe("SELECT");
    expect(tzSelect).not.toHaveAttribute("list");
  });

  it("labels every timezone option with its IANA zone and main city", async () => {
    (getOnboardingStatus as Mock).mockResolvedValue(FRESH_STATUS);
    renderOnboarding();

    await screen.findByRole("heading", { name: tEs("onboarding.title") });
    const tzSelect = screen.getByLabelText(/Zona horaria/);

    // City is derived from the last path segment (underscores → spaces).
    const mexicoCity = within(tzSelect).getByRole("option", {
      name: "America/Mexico_City - Mexico City",
    });
    expect(mexicoCity).toHaveValue("America/Mexico_City");
    expect(within(tzSelect).getByRole("option", { name: "Europe/Madrid - Madrid" })).toBeInTheDocument();

    // ~400 zones are unusable flat: they are grouped by first IANA segment.
    expect(within(tzSelect).getByRole("group", { name: "Europe" })).toBeInTheDocument();
    expect(within(tzSelect).getByRole("group", { name: "America" })).toBeInTheDocument();
  });

  it("keeps a stored IANA alias the engine canonicalizes away as an option", async () => {
    // ICU canonicalizes `America/Argentina/Buenos_Aires` to
    // `America/Buenos_Aires`, so the stored alias is absent from the derived
    // list and must be injected to stay selectable and selected.
    (getOnboardingStatus as Mock).mockResolvedValue(FRESH_STATUS);
    (getLocale as Mock).mockResolvedValue({
      ui: "es",
      conversation: "es",
      content: "es",
      region: null,
      region_explicit: false,
      iana_timezone: "America/Argentina/Buenos_Aires",
    });
    renderOnboarding();

    await screen.findByRole("heading", { name: tEs("onboarding.title") });
    const tzSelect = screen.getByLabelText(/Zona horaria/);
    const alias = within(tzSelect).getByRole("option", {
      name: "America/Argentina/Buenos_Aires - Buenos Aires",
    });
    expect(alias).toHaveValue("America/Argentina/Buenos_Aires");
    expect(tzSelect).toHaveValue("America/Argentina/Buenos_Aires");
    expect((alias as HTMLOptionElement).selected).toBe(true);
  });

  it("preserves a stored zone the runtime does not list (UTC) as a selected option", async () => {
    // `Intl.supportedValuesOf("timeZone")` enumerates the IANA set but omits
    // UTC, so the control must inject the stored value instead of dropping it.
    (getOnboardingStatus as Mock).mockResolvedValue(FRESH_STATUS);
    (getLocale as Mock).mockResolvedValue({
      ui: "es",
      conversation: "es",
      content: "es",
      region: null,
      region_explicit: false,
      iana_timezone: "UTC",
    });
    renderOnboarding();

    await screen.findByRole("heading", { name: tEs("onboarding.title") });
    const tzSelect = screen.getByLabelText(/Zona horaria/);
    const utc = within(tzSelect).getByRole("option", { name: "UTC" });
    expect(utc).toHaveValue("UTC");
    expect(tzSelect).toHaveValue("UTC");
    expect((utc as HTMLOptionElement).selected).toBe(true);
  });

  it("falls back to a curated list when Intl.supportedValuesOf is unavailable", async () => {
    const intl = Intl as unknown as { supportedValuesOf?: (key: string) => string[] };
    const original = intl.supportedValuesOf;
    intl.supportedValuesOf = undefined;
    try {
      (getOnboardingStatus as Mock).mockResolvedValue(FRESH_STATUS);
      renderOnboarding();

      await screen.findByRole("heading", { name: tEs("onboarding.title") });
      const tzSelect = screen.getByLabelText(/Zona horaria/);
      expect(tzSelect).toHaveRole("combobox");
      expect(
        within(tzSelect).getByRole("option", { name: "Europe/Madrid - Madrid" }),
      ).toBeInTheDocument();
      expect(within(tzSelect).getByRole("option", { name: "UTC" })).toBeInTheDocument();
    } finally {
      intl.supportedValuesOf = original;
    }
  });

  it("derives the options at runtime and injects the stored value on top", async () => {
    const intl = Intl as unknown as { supportedValuesOf?: (key: string) => string[] };
    const original = intl.supportedValuesOf;
    intl.supportedValuesOf = () => ["Europe/Madrid", "America/New_York", "Asia/Tokyo"];
    try {
      (getOnboardingStatus as Mock).mockResolvedValue(FRESH_STATUS);
      renderOnboarding();

      await screen.findByRole("heading", { name: tEs("onboarding.title") });
      const tzSelect = screen.getByLabelText(/Zona horaria/);
      // The three mocked zones plus the stored "UTC" the engine did not list.
      expect(within(tzSelect).getAllByRole("option")).toHaveLength(4);
      expect(within(tzSelect).getByRole("group", { name: "Asia" })).toBeInTheDocument();
      expect(
        (within(tzSelect).getByRole("option", { name: "UTC" }) as HTMLOptionElement).selected,
      ).toBe(true);
    } finally {
      intl.supportedValuesOf = original;
    }
  });
});

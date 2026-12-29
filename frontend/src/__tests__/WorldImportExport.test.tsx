import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, waitFor, fireEvent, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import {
  MemoryRouter,
  Route,
  Routes,
  useLocation,
  useParams,
} from "react-router-dom";
import type { Mock } from "vitest";
import WorldImportExport from "@/pages/WorldImportExport";
import WikiWorld from "@/pages/WikiWorld";
import Onboarding from "@/pages/Onboarding";
import { ApiError } from "@/api/types";
import type { WorldPackageInspectResponse } from "@/api/types";
import { useWorlds } from "@/hooks/useWorlds";
import {
  exportWorldDocx,
  getPandocStatus,
  preparePandoc,
} from "@/api/worldDocx";
import {
  exportWorldPackage,
  importWorldPackage,
  inspectWorldPackage,
} from "@/api/worldPackage";
import { downloadBlob } from "@/lib/downloadBlob";
import { ACTIVE_WORLD_STORAGE_KEY } from "@/lib/currentWorld";
import { FIRST_VALUE_HANDOFF_PENDING_KEY } from "@/lib/constants";
import { getOnboardingStatus } from "@/api/onboarding";
import { tEs } from "@/__tests__/i18nTestUtils";
import wikiEditorSource from "@/pages/WikiEditor.tsx?raw";

vi.mock("@/hooks/useWorlds", () => ({
  useWorlds: vi.fn(),
}));

vi.mock("@/api/worldPackage", () => ({
  exportWorldPackage: vi.fn(),
  inspectWorldPackage: vi.fn(),
  importWorldPackage: vi.fn(),
}));

vi.mock("@/api/worldDocx", () => ({
  preparePandoc: vi.fn(),
  getPandocStatus: vi.fn(),
  exportWorldDocx: vi.fn(),
}));

vi.mock("@/lib/downloadBlob", () => ({
  downloadBlob: vi.fn(),
}));

vi.mock("@/api/onboarding", () => ({
  getOnboardingStatus: vi.fn(),
  createWorld: vi.fn(),
  submitStep0: vi.fn(),
  getReadiness: vi.fn(),
}));

vi.mock("@/api/wiki", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/api/wiki")>();
  return {
    ...original,
    createAccount: vi.fn(),
    getAuthStatus: vi.fn(),
    listWorlds: vi.fn(),
  };
});

const world = (
  name: string,
): {
  name: string;
  path: string;
  lore_count: number;
  character_count: number;
  reference_count: number;
} => ({
  name,
  path: `/${name}`,
  lore_count: 1,
  character_count: 0,
  reference_count: 0,
});

function inspectPayload(
  overrides: Partial<WorldPackageInspectResponse> = {},
): WorldPackageInspectResponse {
  return {
    package_id: "pkg-1",
    source: "package",
    world_name: "Marescalia",
    suggested_name: "Marescalia",
    app_version: "0.42.0",
    created_at: "2026-12-01T10:00:00Z",
    layers: ["world"],
    counts: { lore: 3, personajes: 2, referencias: 1, media: 4, total: 10 },
    files_count: 12,
    bytes: 4096,
    collides: false,
    ...overrides,
  };
}

function LocationProbe() {
  const location = useLocation();
  return <div data-testid="location">{location.pathname}</div>;
}

function WorldHomeProbe() {
  const { mundo } = useParams<{ mundo: string }>();
  return <div data-testid="world-home">world:{mundo}</div>;
}

function ImportExportProbe() {
  const { mundo } = useParams<{ mundo: string }>();
  return <div data-testid="import-export-page">import-export:{mundo}</div>;
}

function ImporterProbe() {
  return <div data-testid="importer-page">importer</div>;
}

function renderHub() {
  return render(
    <MemoryRouter initialEntries={["/wiki/Actual/import-export"]}>
      <LocationProbe />
      <Routes>
        <Route
          path="/wiki/:mundo/import-export"
          element={<WorldImportExport />}
        />
        <Route path="/wiki/:mundo/importer" element={<ImporterProbe />} />
        <Route path="/wiki/:mundo" element={<WorldHomeProbe />} />
        <Route
          path="/wiki/:mundo/:section/*"
          element={<div data-testid="section-page" />}
        />
      </Routes>
    </MemoryRouter>,
  );
}

function renderWorldHome() {
  return render(
    <MemoryRouter initialEntries={["/wiki/Actual"]}>
      <LocationProbe />
      <Routes>
        <Route path="/wiki/:mundo" element={<WikiWorld />} />
        <Route
          path="/wiki/:mundo/import-export"
          element={<ImportExportProbe />}
        />
      </Routes>
    </MemoryRouter>,
  );
}

function renderOnboarding() {
  return render(
    <MemoryRouter initialEntries={["/onboarding"]}>
      <LocationProbe />
      <Routes>
        <Route path="/onboarding" element={<Onboarding />} />
        <Route path="/wiki/:mundo" element={<WorldHomeProbe />} />
        <Route path="/wiki" element={<div data-testid="wiki-home">wiki</div>} />
      </Routes>
    </MemoryRouter>,
  );
}

function selectPackage(file: File) {
  fireEvent.change(screen.getByLabelText(tEs("worldPackage.import.fileAria")), {
    target: { files: [file] },
  });
}

describe("WorldImportExport hub", () => {
  const mutate = vi.fn();

  beforeEach(() => {
    (useWorlds as Mock).mockReturnValue({
      worlds: [world("Actual"), world("Otro")],
      isLoading: false,
      error: null,
      mutate,
    });
    (exportWorldPackage as Mock).mockReset();
    (inspectWorldPackage as Mock).mockReset();
    (importWorldPackage as Mock).mockReset();
    (preparePandoc as Mock).mockReset();
    (preparePandoc as Mock).mockResolvedValue({ state: "ready" });
    (getPandocStatus as Mock).mockReset();
    (getPandocStatus as Mock).mockResolvedValue({ state: "ready" });
    (exportWorldDocx as Mock).mockReset();
    (downloadBlob as Mock).mockReset();
    mutate.mockReset();
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("shows the two artifact columns and the four actions with the world badge and back link", () => {
    renderHub();

    expect(
      screen.getByRole("heading", { name: "Importar / Exportar mundo" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Mundo: Actual")).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Volver a Actual" }),
    ).toHaveAttribute("href", "/wiki/Actual");

    expect(
      screen.getByRole("heading", { name: "Documentos" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: "Paquete de mundo (.zip)" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: "Importar contenido" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: "Exportar documento (.docx)" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: "Importar mundo" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: "Exportar paquete (.zip)" }),
    ).toBeInTheDocument();

    expect(
      screen.getByText("Fichas desde Word, PDF, Markdown o Notion"),
    ).toBeInTheDocument();
    expect(
      screen.getByText("El mundo entero en un Word navegable"),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Crea un mundo nuevo desde un paquete .zip"),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Copia fiel: fichas, imágenes e historial"),
    ).toBeInTheDocument();

    expect(
      screen.getByRole("button", { name: "Importar contenido" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Exportar documento (.docx)" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Importar mundo (.zip)" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Exportar paquete (.zip)" }),
    ).toBeInTheDocument();
  });

  it("keeps the four hub actions at equal visual weight", async () => {
    renderHub();

    const importButton = screen.getByRole("button", {
      name: "Importar contenido",
    });
    const packageButton = screen.getByRole("button", {
      name: "Exportar paquete (.zip)",
    });
    const importPackageButton = screen.getByRole("button", {
      name: "Importar mundo (.zip)",
    });
    const wordButton = await screen.findByRole("button", {
      name: "Exportar documento (.docx)",
    });

    for (const button of [
      importButton,
      packageButton,
      importPackageButton,
      wordButton,
    ]) {
      expect(button.className).toContain("bg-surface-raised");
      expect(button.className).not.toContain("bg-action");
    }
  });

  it("navigates path 1 'Importar contenido' to the existing importer route", async () => {
    const user = userEvent.setup();
    renderHub();

    await user.click(
      screen.getByRole("button", { name: "Importar contenido" }),
    );

    expect(screen.getByTestId("importer-page")).toBeInTheDocument();
  });

  it("exports the current world, shows a busy state and downloads the dated zip", async () => {
    const blob = new Blob(["zip-bytes"], { type: "application/zip" });
    let resolveExport!: (value: Blob) => void;
    (exportWorldPackage as Mock).mockReturnValue(
      new Promise<Blob>((resolve) => {
        resolveExport = resolve;
      }),
    );
    const user = userEvent.setup();
    renderHub();

    await user.click(
      screen.getByRole("button", { name: "Exportar paquete (.zip)" }),
    );

    expect(exportWorldPackage).toHaveBeenCalledWith("Actual");
    const busy = screen.getByRole("button", { name: /Exportando/ });
    expect(busy).toBeDisabled();

    resolveExport(blob);

    const today = new Date().toISOString().slice(0, 10);
    await waitFor(() =>
      expect(downloadBlob).toHaveBeenCalledWith(
        blob,
        `Actual-${today}.zip`,
      ),
    );
    expect(
      await screen.findByRole("button", {
        name: "Exportar paquete (.zip)",
      }),
    ).toBeEnabled();
  });

  it("surfaces an export failure without downloading", async () => {
    (exportWorldPackage as Mock).mockRejectedValue(new Error("boom"));
    const user = userEvent.setup();
    renderHub();

    await user.click(
      screen.getByRole("button", { name: "Exportar paquete (.zip)" }),
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(
      tEs("worldPackage.export.error"),
    );
    expect(downloadBlob).not.toHaveBeenCalled();
  });

  it("shows the Documentos column Word export and exports the world as a single docx", async () => {
    const blob = new Blob(["docx-bytes"], {
      type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    });
    (exportWorldDocx as Mock).mockResolvedValue(blob);
    const user = userEvent.setup();
    renderHub();

    expect(
      await screen.findByRole("heading", {
        name: "Exportar documento (.docx)",
      }),
    ).toBeInTheDocument();
    expect(preparePandoc).toHaveBeenCalled();
    const button = await screen.findByRole("button", {
      name: "Exportar documento (.docx)",
    });
    await waitFor(() => expect(button).toBeEnabled());

    await user.click(button);

    expect(exportWorldDocx).toHaveBeenCalledWith("Actual", "es");
    await waitFor(() =>
      expect(downloadBlob).toHaveBeenCalledWith(blob, "Actual.docx"),
    );
  });

  it("shows the preparing state while the converter downloads and enables the button when ready", async () => {
    let resolveStatus!: (value: { state: "ready" }) => void;
    (preparePandoc as Mock).mockResolvedValue({ state: "downloading" });
    (getPandocStatus as Mock).mockReturnValue(
      new Promise((resolve) => {
        resolveStatus = resolve;
      }),
    );
    renderHub();

    const preparing = await screen.findByRole("button", {
      name: "Preparando el conversor…",
    });
    expect(preparing).toBeDisabled();
    expect(
      screen.getByText(tEs("worldPackage.docx.preparingHelp")),
    ).toBeInTheDocument();

    resolveStatus({ state: "ready" });

    await waitFor(
      () =>
        expect(
          screen.getByRole("button", {
            name: "Exportar documento (.docx)",
          }),
        ).toBeEnabled(),
      { timeout: 3000 },
    );
  });

  it("shows a retryable error when the converter cannot be prepared", async () => {
    (preparePandoc as Mock)
      .mockResolvedValueOnce({ state: "failed" })
      .mockResolvedValueOnce({ state: "ready" });
    const user = userEvent.setup();
    renderHub();

    expect(
      await screen.findByText(tEs("worldPackage.docx.prepareError")),
    ).toBeInTheDocument();
    const button = screen.getByRole("button", {
      name: "Exportar documento (.docx)",
    });
    expect(button).toBeDisabled();

    await user.click(screen.getByRole("button", { name: "Reintentar" }));

    await waitFor(() => expect(button).toBeEnabled());
    expect(preparePandoc).toHaveBeenCalledTimes(2);
  });

  it("surfaces a docx export failure without downloading", async () => {
    (exportWorldDocx as Mock).mockRejectedValue(new Error("boom"));
    const user = userEvent.setup();
    renderHub();

    const button = await screen.findByRole("button", {
      name: "Exportar documento (.docx)",
    });
    await waitFor(() => expect(button).toBeEnabled());
    await user.click(button);

    expect(
      await screen.findByText(tEs("worldPackage.docx.error")),
    ).toBeInTheDocument();
    expect(downloadBlob).not.toHaveBeenCalled();
  });

  it("inspects a selected package and renders the review with editable name and metadata", async () => {
    (inspectWorldPackage as Mock).mockResolvedValue(inspectPayload());
    const user = userEvent.setup();
    renderHub();

    const file = new File(["zip"], "marescalia.zip", {
      type: "application/zip",
    });
    selectPackage(file);

    await waitFor(() =>
      expect(inspectWorldPackage).toHaveBeenCalledWith(file),
    );
    expect(
      await screen.findByRole("heading", { name: "Revisar paquete" }),
    ).toBeInTheDocument();

    expect(screen.getByText("marescalia.zip")).toBeInTheDocument();
    expect(screen.getByText("0.42.0")).toBeInTheDocument();
    expect(screen.getByText("2026-12-01T10:00:00Z")).toBeInTheDocument();
    expect(screen.getByText("world")).toBeInTheDocument();
    expect(screen.getByText("3")).toBeInTheDocument();
    expect(screen.getByText("4")).toBeInTheDocument();
    expect(
      screen.getByText(tEs("worldPackage.import.source.package")),
    ).toBeInTheDocument();

    const nameInput = screen.getByLabelText("Nombre del mundo nuevo");
    expect(nameInput).toHaveValue("Marescalia");
    expect(
      screen.getByText("Se creará un mundo NUEVO: Marescalia"),
    ).toBeInTheDocument();
    expect(
      screen.getByText("El mundo actual (Actual) no se modificará."),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Cancelar" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Crear mundo" }),
    ).toBeEnabled();
    expect(
      screen.queryByRole("button", { name: /Reemplazar|Fusionar/i }),
    ).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Cancelar" }));
    expect(
      screen.queryByRole("heading", { name: "Revisar paquete" }),
    ).not.toBeInTheDocument();
  });

  it("flags a server-side collision, suggests the next free suffix and enables confirm after applying it", async () => {
    (useWorlds as Mock).mockReturnValue({
      worlds: [world("Actual")],
      isLoading: false,
      error: null,
      mutate,
    });
    (inspectWorldPackage as Mock).mockResolvedValue(
      inspectPayload({ collides: true }),
    );
    const user = userEvent.setup();
    renderHub();

    selectPackage(new File(["zip"], "marescalia.zip"));
    await screen.findByRole("heading", { name: "Revisar paquete" });

    expect(screen.getByText(tEs("worldPackage.import.nameCollision"))).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Crear mundo" }),
    ).toBeDisabled();

    await user.click(screen.getByRole("button", { name: "Marescalia-2" }));

    expect(screen.getByLabelText("Nombre del mundo nuevo")).toHaveValue(
      "Marescalia-2",
    );
    expect(
      screen.queryByText(tEs("worldPackage.import.nameCollision")),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Crear mundo" }),
    ).toBeEnabled();
  });

  it("checks duplicates case-insensitively against the existing worlds and rejects invalid names", async () => {
    (useWorlds as Mock).mockReturnValue({
      worlds: [world("Actual"), world("Marescalia")],
      isLoading: false,
      error: null,
      mutate,
    });
    (inspectWorldPackage as Mock).mockResolvedValue(
      inspectPayload({ suggested_name: "Marescalia-2" }),
    );
    const user = userEvent.setup();
    renderHub();

    selectPackage(new File(["zip"], "marescalia.zip"));
    await screen.findByRole("heading", { name: "Revisar paquete" });
    const nameInput = screen.getByLabelText("Nombre del mundo nuevo");
    expect(nameInput).toHaveValue("Marescalia-2");
    expect(
      screen.getByRole("button", { name: "Crear mundo" }),
    ).toBeEnabled();

    await user.clear(nameInput);
    await user.type(nameInput, "MARESCALIA");
    expect(screen.getByText(tEs("worldPackage.import.nameCollision"))).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Crear mundo" }),
    ).toBeDisabled();

    // Friendly names are normalized automatically instead of rejected.
    await user.clear(nameInput);
    await user.type(nameInput, "mal nombre");
    expect(
      screen.getByRole("button", { name: "Crear mundo" }),
    ).toBeEnabled();
    expect(screen.queryByText(tEs("worldPackage.import.nameInvalid"))).not.toBeInTheDocument();

    // Unsafe paths are still rejected.
    await user.clear(nameInput);
    await user.type(nameInput, "mal/nombre");
    expect(screen.getByText(tEs("worldPackage.import.nameInvalid"))).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Crear mundo" }),
    ).toBeDisabled();

    await user.clear(nameInput);
    await user.type(nameInput, "Marescalia-tormenta");
    expect(
      screen.getByRole("button", { name: "Crear mundo" }),
    ).toBeEnabled();
  });

  it("confirms with the chosen name and opens the imported world from the success state", async () => {
    (inspectWorldPackage as Mock).mockResolvedValue(inspectPayload());
    (importWorldPackage as Mock).mockResolvedValue({
      status: "created",
      name: "Marescalia-tormenta",
      counts: inspectPayload().counts,
    });
    const user = userEvent.setup();
    renderHub();

    selectPackage(new File(["zip"], "marescalia.zip"));
    await screen.findByRole("heading", { name: "Revisar paquete" });

    const nameInput = screen.getByLabelText("Nombre del mundo nuevo");
    await user.clear(nameInput);
    await user.type(nameInput, "Marescalia-tormenta");
    await user.click(screen.getByRole("button", { name: "Crear mundo" }));

    await waitFor(() =>
      expect(importWorldPackage).toHaveBeenCalledWith(
        "pkg-1",
        "Marescalia-tormenta",
      ),
    );
    expect(
      await screen.findByText("Se creó el mundo Marescalia-tormenta."),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Abrir mundo importado" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Ir al mundo actual (Actual)" }),
    ).toHaveAttribute("href", "/wiki/Actual");

    await user.click(
      screen.getByRole("button", { name: "Abrir mundo importado" }),
    );

    expect(screen.getByTestId("location")).toHaveTextContent(
      "/wiki/Marescalia-tormenta",
    );
    expect(localStorage.getItem(ACTIVE_WORLD_STORAGE_KEY)).toBe(
      "Marescalia-tormenta",
    );
    expect(mutate).toHaveBeenCalled();
  });

  it("keeps the review view and shows a 409 collision error from the server", async () => {
    (inspectWorldPackage as Mock).mockResolvedValue(inspectPayload());
    (importWorldPackage as Mock).mockRejectedValue(
      new ApiError(409, "Ya existe un mundo con ese nombre"),
    );
    const user = userEvent.setup();
    renderHub();

    selectPackage(new File(["zip"], "marescalia.zip"));
    await screen.findByRole("heading", { name: "Revisar paquete" });
    await user.click(screen.getByRole("button", { name: "Crear mundo" }));

    expect(
      await screen.findByText(tEs("worldPackage.import.nameCollision")),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: "Revisar paquete" }),
    ).toBeInTheDocument();
    expect(
      screen.getByLabelText("Nombre del mundo nuevo"),
    ).toHaveValue("Marescalia");
    expect(
      screen.queryByText(/Se creó el mundo/),
    ).not.toBeInTheDocument();
  });

  it("resets the review state when a new file is selected", async () => {
    (inspectWorldPackage as Mock)
      .mockResolvedValueOnce(inspectPayload())
      .mockResolvedValueOnce(
        inspectPayload({
          package_id: "pkg-2",
          world_name: "Nueva",
          suggested_name: "Nueva",
          app_version: null,
          created_at: null,
        }),
      );
    renderHub();

    selectPackage(new File(["zip"], "marescalia.zip"));
    await screen.findByText("0.42.0");
    expect(screen.getByLabelText("Nombre del mundo nuevo")).toHaveValue(
      "Marescalia",
    );

    selectPackage(new File(["zip"], "nueva.zip"));

    await waitFor(() =>
      expect(screen.getByLabelText("Nombre del mundo nuevo")).toHaveValue(
        "Nueva",
      ),
    );
    expect(screen.queryByText("0.42.0")).not.toBeInTheDocument();
    expect(screen.getByText("nueva.zip")).toBeInTheDocument();
    expect(inspectWorldPackage).toHaveBeenCalledTimes(2);
  });
});

describe("World home import/export entry", () => {
  it("shows the fifth 'Importar / Exportar mundo' card and navigates to the hub", async () => {
    (useWorlds as Mock).mockReturnValue({
      worlds: [world("Actual")],
      isLoading: false,
      error: null,
      mutate: vi.fn(),
    });
    const user = userEvent.setup();
    renderWorldHome();

    expect(
      screen.getByRole("heading", { name: "Importar / Exportar mundo" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        "Trae documentos a este mundo o lleva el mundo completo en un .zip.",
      ),
    ).toBeInTheDocument();

    await user.click(
      screen.getByRole("button", { name: /Importar \/ Exportar mundo/ }),
    );

    expect(screen.getByTestId("import-export-page")).toHaveTextContent(
      "import-export:Actual",
    );
  });
});

describe("WikiEditor sidebar entry removal", () => {
  it("no longer renders the old sidebar 'Importar contenido' importer entry", () => {
    expect(wikiEditorSource).not.toContain("Importar contenido");
    expect(wikiEditorSource).not.toContain("/importer");
  });
});

describe("Onboarding world package import", () => {
  beforeEach(() => {
    (getOnboardingStatus as Mock).mockReset();
    (inspectWorldPackage as Mock).mockReset();
    (importWorldPackage as Mock).mockReset();
    (getOnboardingStatus as Mock).mockResolvedValue({
      completed: false,
      current_step: "world",
      completed_steps: ["step0", "account"],
      pending_steps: ["ai", "telegram", "world", "backup_handoff", "ready"],
      remote_pending: ["ai", "telegram", "backup_handoff"],
      blocking_pending: ["world"],
    });
  });

  it("imports a package as a new world, shows the summary and enters the world on demand", async () => {
    (inspectWorldPackage as Mock).mockResolvedValue(
      inspectPayload({ suggested_name: "Marescalia-nueva" }),
    );
    (importWorldPackage as Mock).mockResolvedValue({
      status: "created",
      name: "Marescalia-nueva",
      counts: inspectPayload().counts,
    });
    const user = userEvent.setup();
    renderOnboarding();

    // Import lives in the second decision card of the world step.
    await user.click(
      await screen.findByRole("radio", { name: /Importar paquete/i }),
    );
    expect(
      await screen.findByRole("button", { name: "Elegir archivo…" }),
    ).toBeInTheDocument();

    selectPackage(new File(["zip"], "marescalia.zip"));
    const reviewHeading = await screen.findByRole("heading", {
      name: "Revisar paquete",
    });
    const review = reviewHeading.closest("section")!;
    await user.click(
      within(review).getByRole("button", { name: "Crear mundo" }),
    );

    await waitFor(() =>
      expect(importWorldPackage).toHaveBeenCalledWith(
        "pkg-1",
        "Marescalia-nueva",
      ),
    );

    // Summary first; entering the world arms the first-value handoff.
    expect(
      await screen.findByRole("heading", { name: tEs("onboarding.summary.title") }),
    ).toBeInTheDocument();
    expect(localStorage.getItem(FIRST_VALUE_HANDOFF_PENDING_KEY)).toBeNull();

    await user.click(
      screen.getByRole("button", { name: tEs("onboarding.summary.enterWorld") }),
    );
    expect(await screen.findByTestId("world-home")).toHaveTextContent(
      "world:Marescalia-nueva",
    );
    expect(localStorage.getItem(ACTIVE_WORLD_STORAGE_KEY)).toBe(
      "Marescalia-nueva",
    );
    expect(localStorage.getItem(FIRST_VALUE_HANDOFF_PENDING_KEY)).toBe(
      '["Marescalia-nueva"]',
    );
  });
});

describe("WorldImportExport hub — verification regressions", () => {
  const mutate = vi.fn();

  beforeEach(() => {
    (useWorlds as Mock).mockReturnValue({
      worlds: [world("Actual")],
      isLoading: false,
      error: null,
      mutate,
    });
    (inspectWorldPackage as Mock).mockReset();
    (importWorldPackage as Mock).mockReset();
    mutate.mockReset();
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("shows the package original name in the review", async () => {
    (inspectWorldPackage as Mock).mockResolvedValue(
      inspectPayload({ world_name: "Mi Mundo", suggested_name: "Mi-Mundo" }),
    );
    renderHub();
    selectPackage(new File(["zip"], "paquete.zip"));
    await screen.findByRole("heading", { name: "Revisar paquete" });
    expect(screen.getByText("Mi Mundo")).toBeInTheDocument();
  });

  it("offers a suggestion on a server 409 for a name not in the worlds list", async () => {
    (inspectWorldPackage as Mock).mockResolvedValue(inspectPayload());
    (importWorldPackage as Mock).mockRejectedValue(
      new ApiError(409, "Ya existe un mundo con ese nombre."),
    );
    const user = userEvent.setup();
    renderHub();
    selectPackage(new File(["zip"], "marescalia.zip"));
    await screen.findByRole("heading", { name: "Revisar paquete" });
    await user.click(screen.getByRole("button", { name: "Crear mundo" }));
    expect(
      await screen.findByText(tEs("worldPackage.import.nameCollision")),
    ).toBeInTheDocument();
    await user.click(
      await screen.findByRole("button", { name: "Marescalia-2" }),
    );
    expect(screen.getByLabelText("Nombre del mundo nuevo")).toHaveValue(
      "Marescalia-2",
    );
  });
});

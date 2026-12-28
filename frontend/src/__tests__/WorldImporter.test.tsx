import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import type { Mock } from "vitest";
import WorldImporter from "@/pages/WorldImporter";
import { ApiError } from "@/api/types";
import type {
  ClassificationSuggestion,
  ImportApprovalResponse,
  ImportCandidate,
  ImportJob,
  ImportSuggestion,
  RelationshipSuggestion,
  VisionSuggestion,
} from "@/api/types";

vi.mock("@/hooks/useWorlds", () => ({
  useWorlds: vi.fn(),
}));

vi.mock("@/api/importer", () => ({
  createImportJob: vi.fn(),
  streamImportChunk: vi.fn(),
  streamImportFile: vi.fn(),
  analyzeImportJob: vi.fn(),
  getImportJob: vi.fn(),
  getImportReview: vi.fn(),
  listImportJobs: vi.fn(),
  approveImportGroups: vi.fn(),
  executeImport: vi.fn(),
  cancelImportJob: vi.fn(),
  resumeImportJob: vi.fn(),
  rollbackImportJob: vi.fn(),
  deleteImportJob: vi.fn(),
  postReviewDecisions: vi.fn(),
  updateImportSections: vi.fn(),
  IMPORT_CHUNK_BYTES: 512 * 1024,
  IMPORT_MAX_FILE_BYTES: 500 * 1024 * 1024,
  IMPORT_MAX_JOB_BYTES: 5 * 1024 * 1024 * 1024,
  IMPORT_SYSTEM_DIRS: [
    "_context",
    ".history",
    ".papelera",
    "relaciones",
    "canon",
    "conflictos",
    "propuestas",
  ],
}));

import { tEs } from "@/__tests__/i18nTestUtils";
import { useWorlds } from "@/hooks/useWorlds";
import {
  analyzeImportJob,
  approveImportGroups,
  cancelImportJob,
  createImportJob,
  deleteImportJob,
  executeImport,
  getImportReview,
  getImportJob,
  listImportJobs,
  postReviewDecisions,
  streamImportFile,
  updateImportSections,
} from "@/api/importer";

const world = { name: "mundo", path: "/mundo", lore_count: 1, character_count: 0, reference_count: 0 };

function job(overrides: Partial<ImportJob> = {}): ImportJob {
  return {
    job_id: "job1",
    world: "mundo",
    owner_principal: "p",
    state: "review",
    source_kind: "loose",
    aggregate_uncompressed_bytes: 0,
    aggregate_compressed_bytes: 0,
    file_count: 1,
    revision: 1,
    error: "",
    created_at: "2026-01-01T00:00:00",
    updated_at: "2026-01-01T00:00:00",
    ...overrides,
  };
}

function candidate(overrides: Partial<ImportCandidate> = {}): ImportCandidate {
  return {
    candidate_id: "c1",
    job_id: "job1",
    world: "mundo",
    normalized_identity: "Planos",
    source_hash: "sha256:abc",
    provenance: {
      source_path: "carpeta/planos.md",
      source_kind: "loose",
      source_hash: "sha256:abc",
      heading_path: "## Ciudad Alta",
      source_sequence: 1,
      chunk_id: null,
      nearby_text_anchor: "las murallas",
      image_anchor: "",
      source_order: 0,
    },
    content_preview: "Las murallas de la Ciudad Alta…",
    // Importador-auto-frontmatter (Phase 4) — analyzed metadata. Default to
    // empty/no-analysis so existing assertions stay clean; per-test overrides
    // attach canonical identity, summaries, frontmatter, and media diagnostics.
    canonical_id: "",
    display_title: "",
    summary: "",
    frontmatter: null,
    media_diagnostics: [],
    status: "pending",
    okf_issues: [],
    size_bytes: 1024,
    images: [],
    merge: null,
    replacement: null,
    // Slice 2 — default to "no suggestions" so existing assertions stay
    // clean; per-test overrides attach enrichment payloads where relevant.
    enrichment_json: null,
    enrichment_status: "disabled",
    section: "lore",
    section_origin: "auto",
    section_confidence: "high",
    target_resolution: null,
    ...overrides,
  };
}

/** Wire the full analyze flow to land in the review step. */
function mockAnalyzeToReview(candidates: ImportCandidate[]) {
  (createImportJob as Mock).mockResolvedValue({ job: job({ state: "pending" }) });
  (streamImportFile as Mock).mockImplementation(
    async (
      _m: string,
      _j: string,
      file: File,
      _rel: string,
      onProgress?: (streamed: number, total: number) => void,
    ) => {
      onProgress?.(file.size, file.size);
      return file.size;
    },
  );
  (analyzeImportJob as Mock).mockResolvedValue({
    job: job({ state: "review" }),
    candidates: candidates.length,
  });
  (getImportReview as Mock).mockResolvedValue({
    job: job({ state: "review" }),
    digest: "digest1",
    candidates,
  });
}

function renderImporter() {
  return render(
    <MemoryRouter initialEntries={["/wiki/mundo/importer"]}>
      <Routes>
        <Route path="/wiki/:mundo/importer" element={<WorldImporter />} />
      </Routes>
    </MemoryRouter>,
  );
}

async function selectFileAndAnalyze(fileName = "planos.md") {
  await screen.findByRole("heading", { name: "Importar contenido" });
  const input = screen.getByLabelText("Selección de fuentes");
  fireEvent.change(input, { target: { files: [new File(["abc"], fileName)] } });
  fireEvent.click(screen.getByRole("button", { name: /Analizar/ }));
  await screen.findByRole("heading", { name: tEs("importer.heading.review") });
}

/** Advance the review wizard from Revisar → Destinos → Importar. */
function goToImportStage() {
  fireEvent.click(screen.getByTestId("review-continue"));
  fireEvent.click(screen.getByTestId("review-continue"));
}

describe("WorldImporter — accessible, preservation-first workflow (slice 3)", () => {
  beforeEach(() => {
    (useWorlds as Mock).mockReturnValue({
      worlds: [world],
      isLoading: false,
      error: null,
      mutate: vi.fn(),
    });
    // Default: no history. Slice 2 tests override per-case.
    (listImportJobs as Mock).mockResolvedValue({ jobs: [], next_cursor: null });
  });

  // The page persists the active job in sessionStorage for resume-after-
  // reload; tests must never inherit a job written by a previous test.
  afterEach(() => {
    window.sessionStorage.clear();
  });

  it("includes ready fichas by default and confirms with the included candidate ids", async () => {
    mockAnalyzeToReview([candidate()]);
    renderImporter();

    const analyze = screen.getByRole("button", { name: /Analizar \(solo lectura\)/ });
    expect(analyze).toBeDisabled();

    await selectFileAndAnalyze();

    // Review module: the ready ficha is included automatically.
    expect(screen.getByTestId("candidate-summary-c1")).toHaveTextContent(
      "lista para importar",
    );
    fireEvent.click(screen.getByTestId("review-continue"));
    fireEvent.click(screen.getByTestId("review-continue"));

    expect(screen.getByTestId("import-summary")).toHaveTextContent(
      "1 ficha lista para importar.",
    );
    const cta = screen.getByTestId("import-cta");
    expect(cta).toHaveTextContent("Importar 1 ficha");
    expect(cta).toBeEnabled();
    expect(executeImport).not.toHaveBeenCalled();

    const approval: ImportApprovalResponse = {
      approval_id: "a1",
      token: "tok-1",
      digest: "digest1",
      expires_at: "2026-01-01T00:30:00",
    };
    (approveImportGroups as Mock).mockResolvedValue(approval);
    (executeImport as Mock).mockResolvedValue({
      job: job({ state: "completed" }),
      outcomes: [],
    });

    fireEvent.click(cta);
    const dialog = await screen.findByRole("dialog");
    expect(
      within(dialog).getByText(/Se importará: 1 ficha/),
    ).toBeInTheDocument();
    expect(approveImportGroups).not.toHaveBeenCalled();
    expect(executeImport).not.toHaveBeenCalled();

    fireEvent.click(
      within(dialog).getByRole("button", { name: "Importar 1 ficha" }),
    );
    await waitFor(() => {
      expect(approveImportGroups).toHaveBeenCalledWith(
        "mundo",
        expect.any(String),
        ["fichas"],
        [],
        ["c1"],
      );
    });
    await waitFor(() => {
      expect(executeImport).toHaveBeenCalledWith(
        "mundo",
        expect.any(String),
        "digest1",
        "tok-1",
        [],
      );
    });
  });

  it("opens one card at a time, collapses a decided card and marks it green", async () => {
    mockAnalyzeToReview([
      candidate({
        candidate_id: "c1",
        display_title: "El Mercado de Arcilla",
        status: "conflict",
        frontmatter: {
          title: "El Mercado de Arcilla",
          type: "evento",
          description: "",
          relaciones: [],
          state: "generated",
        },
        okf_issues: [
          {
            code: "missing-minimum",
            message: "missing temporal",
            field: "date, fecha, orden, temporal",
          },
        ],
      }),
      candidate({
        candidate_id: "c2",
        display_title: "Hermana Mira",
        normalized_identity: "Hermana Mira",
        status: "conflict",
        frontmatter: {
          title: "Hermana Mira",
          type: "personaje",
          description: "",
          relaciones: [],
          state: "generated",
        },
        okf_issues: [
          {
            code: "missing-minimum",
            message: "missing desire",
            field: "deseo, motivación",
          },
        ],
      }),
      candidate({
        candidate_id: "c3",
        display_title: "Vado Ceniza",
        normalized_identity: "Vado Ceniza",
      }),
    ]);
    renderImporter();
    await selectFileAndAnalyze();

    const cardOf = (id: string) =>
      screen
        .getByTestId(`candidate-summary-${id}`)
        .closest("details") as HTMLDetailsElement;

    // Only the first pending ficha is open; the rest stay collapsed. The
    // auto-open runs in an effect after the review renders, so wait for it.
    await waitFor(() => {
      expect(cardOf("c1").open).toBe(true);
      expect(cardOf("c2").open).toBe(false);
      expect(cardOf("c3").open).toBe(false);
    });
    expect(cardOf("c1")).toHaveAttribute("data-decision", "pending");
    expect(screen.getByTestId("candidate-state-c1")).toHaveTextContent(
      "falta decidir",
    );

    // Deciding c1 folds it with a green frame and opens the next pending one.
    fireEvent.click(
      within(screen.getByTestId("review-decision-c1")).getByRole("radio", {
        name: /Incluir como borrador/,
      }),
    );
    expect(cardOf("c1").open).toBe(false);
    expect(cardOf("c1")).toHaveAttribute("data-decision", "include");
    expect(cardOf("c1").className).toContain("border-status-success");
    expect(screen.getByTestId("candidate-state-c1")).toHaveTextContent(
      "incluida como borrador",
    );
    expect(cardOf("c2").open).toBe(true);

    // Deciding c2 leaves every card folded and both states visible.
    fireEvent.click(
      within(screen.getByTestId("review-decision-c2")).getByRole("radio", {
        name: /Dejar fuera/,
      }),
    );
    expect(cardOf("c2").open).toBe(false);
    expect(cardOf("c2")).toHaveAttribute("data-decision", "exclude");
    expect(cardOf("c2").className).toContain("border-status-error");
    expect(cardOf("c2").className).not.toContain("border-status-success");
    expect(screen.getByTestId("candidate-state-c2")).toHaveTextContent(
      "dejada fuera",
    );
    expect(
      within(screen.getByTestId("review-decision-c2"))
        .getByRole("radio", { name: /Dejar fuera/ })
        .closest("label")?.className,
    ).toContain("border-status-error");
    expect(screen.getByTestId("review-decision-c2").className).toContain(
      "border-status-error/60",
    );
    expect(screen.getByTestId("review-decision-c1").className).toContain(
      "border-status-success/60",
    );
    expect(cardOf("c1").open).toBe(false);
    expect(cardOf("c3").open).toBe(false);
  });

  it("scrolls the newly opened ficha into view from its title", async () => {
    const proto = HTMLElement.prototype as unknown as {
      scrollIntoView?: unknown;
    };
    const original = proto.scrollIntoView;
    const scrollSpy = vi.fn();
    proto.scrollIntoView = scrollSpy;
    try {
      mockAnalyzeToReview([
        candidate({
          candidate_id: "c1",
          display_title: "El Mercado de Arcilla",
          status: "conflict",
          frontmatter: {
            title: "El Mercado de Arcilla",
            type: "evento",
            description: "",
            relaciones: [],
            state: "generated",
          },
          okf_issues: [
            {
              code: "missing-minimum",
              message: "missing temporal",
              field: "date, fecha, orden, temporal",
            },
          ],
        }),
        candidate({
          candidate_id: "c2",
          display_title: "Hermana Mira",
          normalized_identity: "Hermana Mira",
          status: "conflict",
          frontmatter: {
            title: "Hermana Mira",
            type: "personaje",
            description: "",
            relaciones: [],
            state: "generated",
          },
          okf_issues: [
            {
              code: "missing-minimum",
              message: "missing desire",
              field: "deseo, motivación",
            },
          ],
        }),
      ]);
      renderImporter();
      await selectFileAndAnalyze();

      // The initial pending card does not jump the page on load.
      expect(scrollSpy).not.toHaveBeenCalled();

      fireEvent.click(
        within(screen.getByTestId("review-decision-c1")).getByRole("radio", {
          name: /Incluir como borrador/,
        }),
      );

      expect(scrollSpy).toHaveBeenCalledWith({
        behavior: "smooth",
        block: "start",
      });
      const nextCard = screen
        .getByTestId("candidate-summary-c2")
        .closest("details");
      const contexts = scrollSpy.mock.contexts as unknown[];
      expect(contexts[contexts.length - 1]).toBe(nextCard);
    } finally {
      proto.scrollIntoView = original;
    }
  });

  it("flags ambiguous image placements for review and includes them as drafts by default", async () => {
    mockAnalyzeToReview([
      candidate({
        images: [
          {
            gallery_asset_id: "g1",
            relative_media_path: "wiki/media/x.png#left",
            alt_text: "mapa",
            target_ficha: "",
            confidence: 0.4,
            placement_status: "ambiguous",
          },
        ],
      }),
    ]);
    renderImporter();
    await selectFileAndAnalyze();

    // The candidate detail flags the ambiguous placement for review.
    expect(screen.getByText("requiere revisión")).toBeInTheDocument();
    // Flagged ficha opens undecided: Continue is blocked until a choice.
    const decision = screen.getByTestId("review-decision-c1");
    expect(
      within(decision).getByRole("radio", { name: /Incluir como borrador/ }),
    ).not.toBeChecked();
    expect(
      within(decision).getByRole("radio", { name: /Dejar fuera/ }),
    ).not.toBeChecked();
    expect(screen.getByTestId("review-decision-c1")).toHaveTextContent(
      "Falta decidir esta ficha.",
    );
    expect(screen.getByTestId("review-continue")).toBeDisabled();

    fireEvent.click(
      within(decision).getByRole("radio", { name: /Incluir como borrador/ }),
    );
    expect(
      within(decision).getByRole("radio", { name: /Incluir como borrador/ }),
    ).toBeChecked();
    expect(screen.getByTestId("candidate-state-c1")).toHaveTextContent(
      "borrador",
    );

    goToImportStage();
    expect(screen.getByTestId("import-summary")).toHaveTextContent(
      "1 ficha se importará como borrador",
    );
    expect(screen.getByTestId("import-cta")).toHaveTextContent(
      "Importar 1 ficha",
    );
  });

  it("excludes a flagged ficha from approval and import when left out", async () => {
    mockAnalyzeToReview([
      candidate({
        candidate_id: "c1",
        display_title: "El Mercado de Arcilla",
        status: "conflict",
        frontmatter: {
          title: "El Mercado de Arcilla",
          type: "evento",
          description: "",
          relaciones: [],
          state: "generated",
        },
        okf_issues: [
          {
            code: "missing-minimum",
            message:
              "Entity of type 'evento' is missing a required minimum; expected one of: date, fecha, orden, temporal.",
            field: "date, fecha, orden, temporal",
          },
        ],
      }),
      candidate({
        candidate_id: "c2",
        display_title: "Vado Ceniza",
        normalized_identity: "Vado Ceniza",
      }),
    ]);
    renderImporter();
    await selectFileAndAnalyze();

    const decision = screen.getByTestId("review-decision-c1");
    fireEvent.click(
      within(decision).getByRole("radio", { name: /Dejar fuera/ }),
    );
    expect(screen.getByTestId("candidate-state-c1")).toHaveTextContent(
      "dejada fuera",
    );

    goToImportStage();
    const summary = screen.getByTestId("import-summary");
    expect(summary).toHaveTextContent("1 ficha lista para importar.");
    expect(summary).toHaveTextContent(
      "1 ficha quedó fuera de esta importación.",
    );
    expect(screen.getByTestId("import-cta")).toHaveTextContent(
      "Importar 1 ficha",
    );

    const approval: ImportApprovalResponse = {
      approval_id: "a1",
      token: "tok-1",
      digest: "digest1",
      expires_at: "2026-01-01T00:30:00",
    };
    (approveImportGroups as Mock).mockResolvedValue(approval);
    (executeImport as Mock).mockResolvedValue({
      job: job({ state: "completed" }),
      outcomes: [],
    });
    fireEvent.click(screen.getByTestId("import-cta"));
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(
      within(dialog).getByRole("button", { name: "Importar 1 ficha" }),
    );
    await waitFor(() => {
      expect(approveImportGroups).toHaveBeenCalledWith(
        "mundo",
        expect.any(String),
        ["fichas"],
        [],
        ["c2"],
      );
    });
  });

  it("surfaces DOCX position metadata and actionable warnings in image review (PR2)", async () => {
    mockAnalyzeToReview([
      candidate({
        images: [
          {
            gallery_asset_id: "g1",
            relative_media_path: "media/Enciclopedia/portada.png",
            alt_text: "retrato",
            target_ficha: "Origen",
            confidence: 1.0,
            placement_status: "proposed",
            document_order: 1,
            paragraph_index: 1,
            anchor_type: "inline",
            structural_path: "body/p[1]/r[0]/inline[0]",
            heading_path: "Origen",
            context_text: "La fundadora partió al exilio",
            warnings: [
              "header part 'word/_rels/header1.xml.rels' embeds 2 image(s) — headers are not supported; skipped",
            ],
          },
        ],
      }),
    ]);
    renderImporter();
    await selectFileAndAnalyze();

    // Source order, structural position, and anchor type are perceivable.
    expect(screen.getByLabelText("Orden de origen: 1")).toBeInTheDocument();
    expect(screen.getByText("alineada")).toBeInTheDocument();
    expect(
      screen.getByText("body/p[1]/r[0]/inline[0]"),
    ).toBeInTheDocument();
    expect(screen.getByText("Sección: Origen")).toBeInTheDocument();
    expect(
      screen.getByText(/Contexto: La fundadora partió al exilio/),
    ).toBeInTheDocument();

    // Warnings are actionable and exposed accessibly (labelled list).
    const warnings = screen.getByLabelText("Advertencias de imagen");
    expect(warnings).toBeInTheDocument();
    expect(
      within(warnings).getByText(/headers are not supported; skipped/),
    ).toBeInTheDocument();
  });

  it("renders placements without position data as before (legacy compatibility)", async () => {
    mockAnalyzeToReview([
      candidate({
        images: [
          {
            gallery_asset_id: "g1",
            relative_media_path: "img.png",
            alt_text: "foto",
            target_ficha: "",
            confidence: 1.0,
            placement_status: "proposed",
          },
        ],
      }),
    ]);
    renderImporter();
    await selectFileAndAnalyze();

    // No position metadata rendered, no anchor badge, no warnings block.
    expect(screen.getByText("img.png")).toBeInTheDocument();
    expect(screen.queryByText("alineada")).not.toBeInTheDocument();
    expect(screen.queryByText("anclada")).not.toBeInTheDocument();
    expect(
      screen.queryByLabelText("Advertencias de imagen"),
    ).not.toBeInTheDocument();
  });

  it("renders gallery-compatible Markdown and a live #align-size preview", async () => {
    mockAnalyzeToReview([
      candidate({
        images: [
          {
            gallery_asset_id: "g1",
            relative_media_path: "wiki/media/x.png#left",
            alt_text: "mapa",
            target_ficha: "ciudades/planos",
            confidence: 0.9,
            placement_status: "proposed",
          },
        ],
      }),
    ]);
    renderImporter();
    await selectFileAndAnalyze();

    // Exact picker-compatible Markdown line (keeps the #align-size suffix).
    expect(
      screen.getByText("![mapa](wiki/media/x.png#left)"),
    ).toBeInTheDocument();

    // Rendered previews (thumbnail + MarkdownViewer) resolve through the
    // media API on the CLEAN path — the #align-size suffix never leaks.
    await waitFor(() => {
      const previews = screen.getAllByAltText("mapa");
      expect(previews.length).toBeGreaterThan(0);
      for (const preview of previews) {
        expect(preview).toHaveAttribute(
          "src",
          "/api/mundo/media?path=wiki%2Fmedia%2Fx.png",
        );
      }
    });
  });

  it("announces progress through a polite aria-live region", async () => {
    (createImportJob as Mock).mockResolvedValue({ job: job({ state: "pending" }) });
    // The stream never resolves in this test so the analyzing panel (with
    // its live region) stays on screen long enough to be asserted.
    (streamImportFile as Mock).mockImplementation(
      async () => new Promise<number>(() => undefined),
    );
    renderImporter();

    await screen.findByRole("heading", { name: "Importar contenido" });
    const input = screen.getByLabelText("Selección de fuentes");
    fireEvent.change(input, {
      target: { files: [new File(["abc"], "planos.md")] },
    });
    fireEvent.click(screen.getByRole("button", { name: /Analizar/ }));

    // The Spinner also exposes role="status" — pick the polite progress
    // region (the one carrying aria-live) and verify it announces the file.
    const status = (await screen.findAllByRole("status")).find(
      (el) => el.getAttribute("aria-live") === "polite",
    );
    expect(status).toBeTruthy();
    expect(status!.textContent).toMatch(/planos\.md/);
  });

  it("moves keyboard focus to the step heading after a transition", async () => {
    mockAnalyzeToReview([candidate()]);
    renderImporter();
    await selectFileAndAnalyze();

    expect(document.activeElement?.textContent).toContain(
      tEs("importer.heading.review"),
    );
  });

  it("shows an honest failure state — never a false success", async () => {
    (createImportJob as Mock).mockResolvedValue({ job: job({ state: "pending" }) });
    (streamImportFile as Mock).mockResolvedValue(3);
    (analyzeImportJob as Mock).mockResolvedValue({
      job: job({ state: "failed", error: "malformed provider output" }),
      candidates: 0,
    });
    renderImporter();

    await screen.findByRole("heading", { name: "Importar contenido" });
    const input = screen.getByLabelText("Selección de fuentes");
    fireEvent.change(input, {
      target: { files: [new File(["abc"], "planos.md")] },
    });
    fireEvent.click(screen.getByRole("button", { name: /Analizar/ }));

    await screen.findByRole("heading", { name: "Resultado de la importación" });
    expect(screen.getByText("La importación no se completó")).toBeInTheDocument();
    expect(screen.queryByText("Importación completada")).not.toBeInTheDocument();
    const alert = screen.getByRole("alert");
    expect(alert.textContent).toContain("malformed provider output");
  });

  it("cancel during analysis leaves canon untouched and offers resume", async () => {
    (createImportJob as Mock).mockResolvedValue({ job: job({ state: "pending" }) });
    (streamImportFile as Mock).mockImplementation(
      async (_m: string, _j: string) => new Promise<number>(() => undefined),
    );
    (cancelImportJob as Mock).mockResolvedValue({ job: job({ state: "cancelled" }) });
    renderImporter();

    await screen.findByRole("heading", { name: "Importar contenido" });
    const input = screen.getByLabelText("Selección de fuentes");
    fireEvent.change(input, {
      target: { files: [new File(["abc"], "planos.md")] },
    });
    fireEvent.click(screen.getByRole("button", { name: /Analizar/ }));

    await screen.findByRole("heading", { name: "Analizando fuentes" });
    fireEvent.click(screen.getByRole("button", { name: /Cancelar análisis/ }));

    await screen.findByRole("heading", { name: "Resultado de la importación" });
    expect(screen.getByText("Importación cancelada")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /Reanudar revisión/ }),
    ).toBeInTheDocument();
  });

  it("does not ask for a section upfront and explains automatic classification", async () => {
    mockAnalyzeToReview([candidate()]);
    renderImporter();
    await screen.findByRole("heading", { name: "Importar contenido" });
    const input = screen.getByLabelText("Selección de fuentes");
    fireEvent.change(input, {
      target: {
        files: [new File(["abc"], "planos.md"), new File(["def"], "personas.md")],
      },
    });

    expect(
      await screen.findByText(tEs("importer.select.autoSectionHint")),
    ).toBeInTheDocument();
    // No per-file section dropdown in the selection step.
    expect(screen.queryAllByRole("combobox")).toHaveLength(0);

    fireEvent.click(screen.getByRole("button", { name: /Analizar/ }));
    await screen.findByRole("heading", { name: tEs("importer.heading.review") });
    const createCall = (createImportJob as Mock).mock.calls[0];
    expect(createCall[1]).not.toHaveProperty("sections");
  });

  it("shows auto-classified destinations and changes a branch section in review", async () => {
    const lore = candidate({
      candidate_id: "c1",
      normalized_identity: "Vado Ceniza",
      canonical_id: "Vado Ceniza",
      display_title: "Vado Ceniza",
      section: "lore",
      target_resolution: {
        canonical_path: "lore/vado-ceniza/vado-ceniza.md",
        status: "resolved",
      },
    });
    const character = candidate({
      candidate_id: "c2",
      normalized_identity: "Hermana Mira",
      canonical_id: "Hermana Mira",
      display_title: "Hermana Mira",
      section: "personajes",
      section_confidence: "high",
      target_resolution: {
        canonical_path: "personajes/hermana-mira/hermana-mira.md",
        status: "resolved",
      },
    });
    const moved = {
      ...character,
      section: "referencias",
      section_origin: "author",
      target_resolution: {
        canonical_path: "referencias/hermana-mira/hermana-mira.md",
        status: "resolved",
      },
    };
    mockAnalyzeToReview([lore, character]);
    (updateImportSections as Mock).mockResolvedValue({
      updated: 1,
      candidates: [moved],
      job: job({ revision: 2 }),
      digest: "digest1",
    });
    renderImporter();
    await screen.findByRole("heading", { name: "Importar contenido" });
    fireEvent.change(screen.getByLabelText("Selección de fuentes"), {
      target: { files: [new File(["abc"], "enciclopedia.md")] },
    });
    fireEvent.click(screen.getByRole("button", { name: /Analizar/ }));
    await screen.findByRole("heading", { name: tEs("importer.heading.review") });
    fireEvent.click(screen.getByTestId("review-continue"));

    expect(screen.getByTestId("import-destinations")).toBeInTheDocument();
    expect(screen.getByTestId("destination-summary")).toHaveTextContent("2 fichas");
    expect(screen.getByTestId("destination-summary")).toHaveTextContent("Lore 1");
    expect(screen.getByTestId("destination-summary")).toHaveTextContent(
      "Personajes 1",
    );
    expect(screen.getByTestId("destination-branch-lore")).toHaveTextContent(
      "Vado Ceniza",
    );
    expect(screen.getByTestId("destination-branch-personajes")).toHaveTextContent(
      "Hermana Mira",
    );
    expect(screen.getByTestId("destination-branch-personajes")).toHaveTextContent(
      "1 ficha",
    );
    expect(screen.getByTestId("destination-branch-personajes")).not.toHaveTextContent(
      "1 fichas",
    );
    expect(screen.getByTestId("destination-mapping-c1")).toHaveTextContent(
      "lore/vado-ceniza/vado-ceniza.md",
    );

    const groupSelect = screen.getByLabelText("Sección para Hermana Mira");
    expect(groupSelect).toHaveValue("personajes");
    fireEvent.change(groupSelect, { target: { value: "referencias" } });
    await waitFor(() =>
      expect(updateImportSections).toHaveBeenCalledWith("mundo", "job1", [
        { candidate_id: "c2", section: "referencias" },
      ]),
    );
    fireEvent.click(screen.getByTestId("review-back"));
    expect(
      screen.getByTestId("destination-path-c2"),
    ).toHaveTextContent("referencias/hermana-mira/hermana-mira.md");
  });

  it("separates destinations by branch and surfaces unassigned fiches", async () => {
    mockAnalyzeToReview([
      candidate({
        candidate_id: "c1",
        display_title: "Vado Ceniza",
        normalized_identity: "Vado Ceniza",
        section: "lore",
      }),
      candidate({
        candidate_id: "c2",
        display_title: "Sin destino",
        normalized_identity: "Sin destino",
        section: "",
      }),
    ]);
    renderImporter();
    await selectFileAndAnalyze();
    fireEvent.click(screen.getByTestId("review-continue"));

    expect(screen.getByTestId("destination-branch-lore")).toHaveTextContent(
      "Vado Ceniza",
    );
    expect(screen.getByTestId("destination-branch-unassigned")).toHaveTextContent(
      "Sin destino",
    );
    expect(screen.getByTestId("destination-summary")).toHaveTextContent(
      "Sin sección 1",
    );
  });

  it("lets the author change one ficha destination from the candidate detail", async () => {
    const lore = candidate({
      candidate_id: "c1",
      normalized_identity: "Vado Ceniza",
      canonical_id: "Vado Ceniza",
      display_title: "Vado Ceniza",
      section: "lore",
    });
    mockAnalyzeToReview([lore]);
    (updateImportSections as Mock).mockResolvedValue({
      updated: 1,
      candidates: [
        {
          ...lore,
          section: "personajes",
          section_origin: "author",
          target_resolution: {
            canonical_path: "personajes/vado-ceniza/vado-ceniza.md",
            status: "resolved",
          },
        },
      ],
      job: job({ revision: 2 }),
      digest: "digest1",
    });
    renderImporter();
    await screen.findByRole("heading", { name: "Importar contenido" });
    fireEvent.change(screen.getByLabelText("Selección de fuentes"), {
      target: { files: [new File(["abc"], "enciclopedia.md")] },
    });
    fireEvent.click(screen.getByRole("button", { name: /Analizar/ }));
    await screen.findByRole("heading", { name: tEs("importer.heading.review") });

    const select = screen.getByLabelText("Sección destino de Vado Ceniza");
    fireEvent.change(select, { target: { value: "personajes" } });
    await waitFor(() =>
      expect(updateImportSections).toHaveBeenCalledWith("mundo", "job1", [
        { candidate_id: "c1", section: "personajes" },
      ]),
    );
  });

  it("shows one review module at a time and advances forward with Continuar", async () => {
    mockAnalyzeToReview([
      candidate({
        candidate_id: "c1",
        display_title: "El Mercado de Arcilla",
        status: "conflict",
        okf_issues: [
          {
            code: "missing-minimum",
            message:
              "Entity of type 'evento' is missing a required minimum; expected one of: date, fecha, orden, temporal.",
            field: "date, fecha, orden, temporal",
          },
        ],
      }),
      candidate({
        candidate_id: "c2",
        display_title: "Vado Ceniza",
        normalized_identity: "Vado Ceniza",
      }),
    ]);
    renderImporter();
    await selectFileAndAnalyze();

    // Stage 1: only the review module is rendered; the single header
    // progress trail tracks the active stage.
    const currentStep = () =>
      screen.getByTestId("import-steps").querySelector(
        'li[aria-current="step"]',
      )?.textContent ?? "";
    expect(screen.queryByTestId("review-stages")).not.toBeInTheDocument();
    expect(currentStep()).toContain("Revisar fichas");
    expect(
      screen.getByRole("heading", { name: "Revisa las fichas" }),
    ).toBeInTheDocument();
    expect(screen.getByTestId("candidate-summary-c2")).toBeInTheDocument();
    expect(screen.queryByTestId("import-destinations")).not.toBeInTheDocument();
    expect(screen.queryByTestId("import-cta")).not.toBeInTheDocument();
    expect(screen.queryByTestId("review-back")).not.toBeInTheDocument();
    expect(screen.getByTestId("authoring-guide")).not.toHaveAttribute("open");

    // Changing the documents to import is a destructive action pinned at the
    // bottom-left of the footer, level with the forward button.
    const footer = screen.getByTestId("review-footer");
    expect(within(footer).getByTestId("review-continue")).toBeInTheDocument();
    const changeSources = within(footer).getByTestId("review-change-sources");
    expect(changeSources).toHaveTextContent("Cambiar Documentos a Importar");
    expect(changeSources.className).toContain("bg-status-error");

    // Continue stays blocked until every flagged ficha has an explicit choice.
    expect(screen.getByTestId("review-continue")).toBeDisabled();
    expect(screen.getByTestId("review-pending-hint")).toBeInTheDocument();
    fireEvent.click(
      within(screen.getByTestId("review-decision-c1")).getByRole("radio", {
        name: /Incluir como borrador/,
      }),
    );
    expect(screen.getByTestId("review-continue")).toBeEnabled();

    // Forward to destinations.
    fireEvent.click(screen.getByTestId("review-continue"));
    expect(
      screen.getByRole("heading", { name: "Confirma los destinos" }),
    ).toBeInTheDocument();
    expect(currentStep()).toContain("Destinos");
    expect(screen.getByTestId("import-destinations")).toBeInTheDocument();
    expect(screen.queryByTestId("candidate-summary-c2")).not.toBeInTheDocument();
    expect(screen.queryByTestId("import-cta")).not.toBeInTheDocument();

    // Forward to import.
    fireEvent.click(screen.getByTestId("review-continue"));
    expect(screen.getByTestId("import-cta")).toBeInTheDocument();
    expect(currentStep()).toContain("Importar");
    expect(screen.queryByTestId("import-destinations")).not.toBeInTheDocument();
    expect(screen.queryByTestId("review-continue")).not.toBeInTheDocument();

    // Optional back keeps earlier modules reachable and state intact.
    fireEvent.click(screen.getByTestId("review-back"));
    expect(screen.getByTestId("import-destinations")).toBeInTheDocument();
    expect(currentStep()).toContain("Destinos");
    fireEvent.click(screen.getByTestId("review-back"));
    expect(screen.getByTestId("candidate-summary-c2")).toBeInTheDocument();
    expect(currentStep()).toContain("Revisar fichas");
  });

  it("asks before discarding the analysis when changing sources", async () => {
    (cancelImportJob as Mock).mockClear();
    mockAnalyzeToReview([candidate()]);
    renderImporter();
    await selectFileAndAnalyze();

    fireEvent.click(screen.getByTestId("review-change-sources"));
    let dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent(
      "Se descarta este análisis y todas las decisiones en revisión, y volverás a elegir los documentos a importar. Las fichas en revisión no se importarán.",
    );
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancelar" }));
    expect(cancelImportJob).not.toHaveBeenCalled();

    fireEvent.click(screen.getByTestId("review-change-sources"));
    dialog = await screen.findByRole("dialog");
    fireEvent.click(
      within(dialog).getByRole("button", { name: "Cambiar Documentos a Importar" }),
    );
    await waitFor(() => {
      expect(cancelImportJob).toHaveBeenCalledWith("mundo", "job1");
    });
  });

  it("starts at the review module even when no ficha needs a decision", async () => {
    mockAnalyzeToReview([candidate()]);
    renderImporter();
    await selectFileAndAnalyze();

    expect(screen.getByTestId("candidate-summary-c1")).toBeInTheDocument();
    expect(screen.queryByTestId("import-destinations")).not.toBeInTheDocument();
    fireEvent.click(screen.getByTestId("review-continue"));
    expect(screen.getByTestId("import-destinations")).toBeInTheDocument();
  });

  it("translates OKF missing-minimum issues into actionable copy", async () => {
    mockAnalyzeToReview([
      candidate({
        candidate_id: "c1",
        display_title: "El Mercado de Arcilla",
        status: "conflict",
        frontmatter: {
          title: "El Mercado de Arcilla",
          type: "evento",
          description: "",
          relaciones: [],
          state: "generated",
        },
        okf_issues: [
          {
            code: "missing-minimum",
            message:
              "Entity of type 'evento' is missing a required minimum; expected one of: date, fecha, orden, temporal.",
            field: "date, fecha, orden, temporal",
            reference: null,
          },
        ],
      }),
      candidate({
        candidate_id: "c2",
        display_title: "Hermana Mira",
        normalized_identity: "Hermana Mira",
        status: "conflict",
        frontmatter: {
          title: "Hermana Mira",
          type: "personaje",
          description: "",
          relaciones: [],
          state: "generated",
        },
        okf_issues: [
          {
            code: "missing-minimum",
            message:
              "Entity of type 'personaje' is missing a required minimum; expected one of: deseo, motivación.",
            field: "deseo, motivación",
            reference: null,
          },
        ],
      }),
    ]);
    renderImporter();
    await selectFileAndAnalyze();

    expect(screen.getByTestId("issues-c1")).toHaveTextContent(
      "A esta ficha de tipo Evento le falta una fecha.",
    );
    expect(screen.getByTestId("issues-c2")).toHaveTextContent(
      "A esta ficha de tipo Personaje le falta un deseo o motivación.",
    );
    // Raw backend English diagnostics never reach the reviewer.
    expect(
      screen.queryByText(/is missing a required minimum/),
    ).not.toBeInTheDocument();
    // Internal jargon from the previous review screen is gone.
    expect(screen.queryByText(/Grupos de aprobación/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Contenido de fichas/)).not.toBeInTheDocument();
    expect(
      screen.queryByText(/diagnóstico completo revisado/),
    ).not.toBeInTheDocument();

    // Both flagged fichas need an explicit decision; choosing draft lets the
    // import module explain exactly what will happen.
    expect(screen.getByTestId("review-continue")).toBeDisabled();
    fireEvent.click(
      within(screen.getByTestId("review-decision-c1")).getByRole("radio", {
        name: /Incluir como borrador/,
      }),
    );
    fireEvent.click(
      within(screen.getByTestId("review-decision-c2")).getByRole("radio", {
        name: /Incluir como borrador/,
      }),
    );
    goToImportStage();
    expect(screen.getByTestId("import-summary")).toHaveTextContent(
      "2 fichas se importarán como borrador para completar sus datos después.",
    );
  });

  it("highlights the decision above the editable destination and read-only info", async () => {
    mockAnalyzeToReview([
      candidate({
        candidate_id: "c1",
        display_title: "El Mercado de Arcilla",
        status: "conflict",
        summary: "Un mercado estacional de alfarería.",
        relation_quality: ["standalone"],
        frontmatter: {
          title: "El Mercado de Arcilla",
          type: "evento",
          description: "Mercado de alfareros.",
          relaciones: [],
          state: "generated",
        },
        okf_issues: [
          {
            code: "missing-minimum",
            message: "missing temporal",
            field: "date, fecha, orden, temporal",
          },
        ],
      }),
    ]);
    renderImporter();
    await selectFileAndAnalyze();

    // The ficha name is the card's primary heading, not secondary chrome.
    const summary = screen.getByTestId("candidate-summary-c1");
    const fichaHeading = within(summary).getByRole("heading", {
      name: "El Mercado de Arcilla",
    });
    expect(fichaHeading).toHaveClass("font-heading", "text-h3");

    // The decision is the hero of the expanded ficha: the missing-data
    // statement leads and the two options follow.
    const hero = screen.getByTestId("review-decision-c1");
    expect(hero).toHaveTextContent("Tu decisión");
    expect(hero).toHaveTextContent(
      "A esta ficha de tipo Evento le falta una fecha.",
    );
    expect(hero).toHaveTextContent("Incluir como borrador");
    expect(hero).toHaveTextContent("Dejar fuera");

    // Destination is an editable control inside the same decision block.
    expect(
      within(hero).getByLabelText("Sección destino de El Mercado de Arcilla"),
    ).toBeInTheDocument();

    // Read-only content is grouped under a clearly labelled info section and
    // does not pretend to be an editable decision.
    const info = screen.getByRole("region", {
      name: "Información de la ficha",
    });
    expect(within(info).getByTestId("summary-c1")).toHaveTextContent(
      "Un mercado estacional de alfarería.",
    );
    expect(within(info).getByTestId("frontmatter-c1")).toHaveTextContent(
      "Metadatos que se guardarán",
    );

    // Graph relation warnings and raw metadata stay inside collapsed
    // technical details.
    const tech = screen.getByTestId("technical-details-c1");
    expect(tech).toHaveTextContent("Relación con el grafo");
    expect(tech).not.toHaveAttribute("open");
  });

  it("summarizes validation state and tucks technical metadata into a collapsed block", async () => {
    mockAnalyzeToReview([
      candidate({
        candidate_id: "c1",
        canonical_id: "Ayagares::Forma Base",
        display_title: "Forma Base",
        summary: "La Forma Base es la morfología corporal estándar.",
        content_preview: "La Forma Base es la morfología corporal estándar.",
      }),
      candidate({
        candidate_id: "c2",
        display_title: "El Mercado de Arcilla",
        status: "conflict",
        frontmatter: {
          title: "El Mercado de Arcilla",
          type: "evento",
          description: "",
          relaciones: [],
          state: "generated",
        },
        okf_issues: [
          {
            code: "missing-minimum",
            message:
              "Entity of type 'evento' is missing a required minimum; expected one of: date, fecha, orden, temporal.",
            field: "date, fecha, orden, temporal",
            reference: null,
          },
        ],
      }),
    ]);
    renderImporter();
    await selectFileAndAnalyze();

    const ready = screen.getByTestId("candidate-summary-c1");
    expect(ready).toHaveTextContent("lista para importar");
    expect(ready).not.toHaveTextContent("falta decidir");

    const review = screen.getByTestId("candidate-summary-c2");
    expect(review).toHaveTextContent("falta decidir");
    expect(review).toHaveTextContent(
      "A esta ficha de tipo Evento le falta una fecha.",
    );

    const technical = screen.getByTestId("technical-details-c1");
    expect(technical.tagName).toBe("DETAILS");
    expect(technical).not.toHaveAttribute("open");
    expect(technical).toHaveTextContent("Ayagares::Forma Base");
    expect(technical).toHaveTextContent(
      "La Forma Base es la morfología corporal estándar.",
    );
  });

  it("keeps multi-column grids on desktop (>=1200px)", async () => {
    mockAnalyzeToReview([
      candidate({
        frontmatter: {
          title: "Planos",
          type: "lore",
          description: "Mapas de la ciudad.",
          relaciones: [],
          state: "generated",
        },
      }),
    ]);
    renderImporter();
    await screen.findByRole("heading", { name: "Importar contenido" });
    expect(screen.getByTestId("source-kind-options")).toHaveClass(
      "desktop:grid-cols-3",
    );

    await selectFileAndAnalyze();
    expect(screen.getByTestId("candidate-meta-c1")).toHaveClass(
      "desktop:grid-cols-2",
    );
    expect(screen.getByTestId("candidate-frontmatter-c1")).toHaveClass(
      "desktop:grid-cols-2",
    );
  });
});

// ---------------------------------------------------------------------------
// Slice 2 — History endpoint + server-driven recovery (IM-2.5 / IM-2.7)
//
// The store-level contract lives in wiki/tests/test_import_store.py; here we
// pin what only the page can prove: history rendering, outage handling, the
// server-driven recovery flow from both sessionStorage and the history list.
// ---------------------------------------------------------------------------

describe("WorldImporter — guided select step", () => {
  beforeEach(() => {
    (useWorlds as Mock).mockReturnValue({
      worlds: [world],
      isLoading: false,
      error: null,
      mutate: vi.fn(),
    });
    (listImportJobs as Mock).mockResolvedValue({ jobs: [], next_cursor: null });
  });

  afterEach(() => {
    window.sessionStorage.clear();
  });

  it("shows one clear import progress trail, a back link to the hub and the source picker", async () => {
    renderImporter();
    await screen.findByRole("heading", { name: "Importar contenido" });

    const steps = screen.getByTestId("import-steps");
    expect(within(steps).getAllByRole("listitem")).toHaveLength(5);
    for (const label of [
      "Fuentes",
      "Revisar fichas",
      "Destinos",
      "Importar",
      "Resultado",
    ]) {
      expect(within(steps).getByText(label)).toBeInTheDocument();
    }
    // Narrow screens get a spelled-out current step instead of five cramped
    // labels; no second progress trail exists.
    expect(screen.getByTestId("import-steps-compact")).toHaveTextContent(
      "Paso 1 de 5 · Fuentes",
    );
    expect(screen.queryByTestId("review-stages")).not.toBeInTheDocument();

    expect(
      screen.getByRole("link", { name: "Importar / Exportar mundo" }),
    ).toHaveAttribute("href", "/wiki/mundo/import-export");
    expect(
      screen.getByText("Selecciona al menos un archivo para continuar."),
    ).toBeInTheDocument();
  });

  it("shows a local-session prompt instead of a stale outage when history returns 401", async () => {
    (listImportJobs as Mock).mockRejectedValue(
      new ApiError(401, "Authentication required."),
    );
    renderImporter();
    await screen.findByTestId("history-auth-required");
    expect(
      screen.getAllByRole("button", { name: /Iniciar sesión local/ }).length,
    ).toBeGreaterThan(0);
    expect(screen.getByTestId("session-expired-banner")).toBeInTheDocument();
    expect(screen.queryByTestId("history-outage")).not.toBeInTheDocument();
  });
});

describe("WorldImporter — history + recovery (slice 2)", () => {
  beforeEach(() => {
    (useWorlds as Mock).mockReturnValue({
      worlds: [world],
      isLoading: false,
      error: null,
      mutate: vi.fn(),
    });
    (listImportJobs as Mock).mockResolvedValue({ jobs: [], next_cursor: null });
  });

  afterEach(() => {
    window.sessionStorage.clear();
  });

  it("renders an empty state when the history is empty", async () => {
    renderImporter();
    await screen.findByRole("heading", { name: "Importar contenido" });
    expect(screen.getByTestId("history-empty")).toBeInTheDocument();
    expect(screen.getByText(/No hay importaciones previas/)).toBeInTheDocument();
  });

  it("renders each history row with date, state, candidate count and open action", async () => {
    // ``mockImplementation`` (not ``mockResolvedValueOnce``) so StrictMode's
    // double-mount of the initial fetch effect still gets a real response.
    (listImportJobs as Mock).mockImplementation(async () => ({
      jobs: [
        job({ job_id: "j1", state: "review", file_count: 5 }),
        job({ job_id: "j2", state: "completed", file_count: 0 }),
      ],
      next_cursor: null,
    }));

    renderImporter();
    await screen.findByRole("heading", { name: "Importar contenido" });

    const list = screen.getByTestId("history-list");
    expect(list).toBeInTheDocument();
    expect(list.children).toHaveLength(2);
    expect(screen.getByTestId("history-open-j1")).toBeInTheDocument();
    expect(screen.getByTestId("history-open-j2")).toBeInTheDocument();
    // The state badge label is honest — server enum, mapped to UI copy.
    expect(screen.getByText("en revisión")).toBeInTheDocument();
    expect(screen.getByText("completado")).toBeInTheDocument();
  });

  it("shows a stale indicator and retry button on outage, and clears it on success", async () => {
    // Initial fetch fails: the UI must surface the outage (banner + retry)
    // rather than silently dropping the user into an empty list.
    (listImportJobs as Mock).mockImplementation(async () => {
      throw new ApiError(0, "offline");
    });
    renderImporter();
    await screen.findByTestId("history-outage");
    expect(screen.getByText(/Datos en caché/)).toBeInTheDocument();
    // The empty list message must NOT render during outage — the user
    // sees "no se pudo actualizar", not "no hay historial" (which would
    // promote a connection error as a negative result).
    expect(screen.queryByTestId("history-empty")).not.toBeInTheDocument();

    // Retry succeeds: the banner clears and the list renders normally.
    (listImportJobs as Mock).mockImplementation(async () => ({
      jobs: [job({ job_id: "j1", state: "review" })],
      next_cursor: null,
    }));
    fireEvent.click(screen.getByRole("button", { name: /Reintentar/ }));
    await screen.findByTestId("history-open-j1");
    expect(screen.queryByTestId("history-outage")).not.toBeInTheDocument();
  });

  it("paginates via 'Cargar más' using the server cursor", async () => {
    // Cursor-driven mock: StrictMode's double mount of the initial effect
    // calls listImportJobs twice with no cursor; the click calls it once
    // with the server cursor.
    (listImportJobs as Mock).mockImplementation(
      async (_m: string, opts?: { cursor?: string | null }) => {
        if (opts?.cursor === "cursor-A") {
          return { jobs: [job({ job_id: "j3" })], next_cursor: null };
        }
        return {
          jobs: [job({ job_id: "j1" }), job({ job_id: "j2" })],
          next_cursor: "cursor-A",
        };
      },
    );

    renderImporter();
    await screen.findByTestId("history-open-j1");
    expect(screen.getByTestId("history-open-j2")).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("history-load-more"));
    await screen.findByTestId("history-open-j3");
    // No more pages → button gone.
    expect(screen.queryByTestId("history-load-more")).not.toBeInTheDocument();
    // The cursor must be echoed back to the server untouched.
    expect(listImportJobs).toHaveBeenCalledWith(
      "mundo",
      expect.objectContaining({ cursor: "cursor-A" }),
    );
  });

  it("sessionStorage recovery surfaces a 404 and clears the stale pointer", async () => {
    window.sessionStorage.setItem(
      "demiurgos-importer-job:mundo",
      JSON.stringify({ jobId: "ghost", sourceKind: "loose" }),
    );
    (getImportJob as Mock).mockRejectedValueOnce(
      new ApiError(404, "not found"),
    );

    renderImporter();

    await screen.findByRole("heading", { name: "Importar contenido" });
    // The page must NOT silently swallow the 404: it tells the user the
    // saved job is gone and the local pointer is cleared.
    expect(
      screen.getByText(/ya no existe en el servidor/i),
    ).toBeInTheDocument();
    expect(window.sessionStorage.getItem("demiurgos-importer-job:mundo")).toBeNull();
  });

  it("'Open' from history restores a job in REVIEW state into the review step", async () => {
    (listImportJobs as Mock).mockImplementation(async () => ({
      jobs: [job({ job_id: "j-review", state: "review" })],
      next_cursor: null,
    }));
    (getImportReview as Mock).mockResolvedValue({
      job: job({ job_id: "j-review", state: "review" }),
      digest: "digest",
      candidates: [candidate({ candidate_id: "c-hist", job_id: "j-review" })],
    });

    renderImporter();
    await screen.findByTestId("history-open-j-review");
    fireEvent.click(screen.getByTestId("history-open-j-review"));

    // Drives the page to the review step with the server-side candidates.
    await screen.findByRole("heading", { name: tEs("importer.heading.review") });
    expect(getImportReview).toHaveBeenCalledWith("mundo", "j-review");
  });

  it("'Open' from history surfaces a terminal job in the result step", async () => {
    (listImportJobs as Mock).mockImplementation(async () => ({
      jobs: [job({ job_id: "j-done", state: "completed" })],
      next_cursor: null,
    }));

    renderImporter();
    await screen.findByTestId("history-open-j-done");
    fireEvent.click(screen.getByTestId("history-open-j-done"));

    await screen.findByRole("heading", { name: "Resultado de la importación" });
    expect(screen.getByText("Importación completada")).toBeInTheDocument();
    // A terminal job must NOT keep the recovery pointer around.
    expect(window.sessionStorage.getItem("demiurgos-importer-job:mundo")).toBeNull();
  });

  // -------------------------------------------------------------------------
  // Opción A — manual delete of terminal jobs (confirm-gated).
  // -------------------------------------------------------------------------

  it("shows an Eliminar button only for deletable history states", async () => {
    (listImportJobs as Mock).mockImplementation(async () => ({
      jobs: [
        job({ job_id: "j-completed", state: "completed" }),
        job({ job_id: "j-failed", state: "failed" }),
        job({ job_id: "j-empty-review", state: "review", file_count: 0 }),
        job({ job_id: "j-full-review", state: "review", file_count: 3 }),
        job({ job_id: "j-intaking", state: "intaking" }),
      ],
      next_cursor: null,
    }));

    renderImporter();
    await screen.findByTestId("history-delete-j-completed");
    // Deletable: completed, failed, empty review.
    expect(screen.getByTestId("history-delete-j-completed")).toBeInTheDocument();
    expect(screen.getByTestId("history-delete-j-failed")).toBeInTheDocument();
    expect(screen.getByTestId("history-delete-j-empty-review")).toBeInTheDocument();
    // NOT deletable: review with candidates, non-terminal states.
    expect(screen.queryByTestId("history-delete-j-full-review")).not.toBeInTheDocument();
    expect(screen.queryByTestId("history-delete-j-intaking")).not.toBeInTheDocument();
  });

  it("requires confirmation before deleting and then calls DELETE + reloads", async () => {
    (listImportJobs as Mock).mockImplementation(async () => ({
      jobs: [job({ job_id: "j1", state: "completed" })],
      next_cursor: null,
    }));
    (deleteImportJob as Mock).mockResolvedValue({ success: true });

    renderImporter();
    const delBtn = await screen.findByTestId("history-delete-j1");

    // No delete happens until the dialog is confirmed.
    fireEvent.click(delBtn);
    expect(deleteImportJob).not.toHaveBeenCalled();
    expect(
      screen.getByRole("dialog", { name: /Eliminar importación/i }),
    ).toBeInTheDocument();

    // Cancel closes without deleting.
    fireEvent.click(screen.getByRole("button", { name: /Cancelar/i }));
    expect(deleteImportJob).not.toHaveBeenCalled();
    expect(
      screen.queryByRole("dialog", { name: /Eliminar importación/i }),
    ).not.toBeInTheDocument();

    // Reopen and confirm → DELETE called with the job id, history reloaded.
    fireEvent.click(screen.getByTestId("history-delete-j1"));
    // REQ-PIA-08: this deletion is irreversible, so its confirm action carries
    // the danger treatment instead of the primary style.
    const deleteConfirm = within(
      screen.getByRole("dialog", { name: /Eliminar importación/i }),
    ).getByRole("button", { name: "Eliminar" });
    expect(deleteConfirm.className).toContain("bg-status-error");
    expect(deleteConfirm.className).not.toContain("bg-action");
    fireEvent.click(deleteConfirm);
    await waitFor(() =>
      expect(deleteImportJob).toHaveBeenCalledWith("mundo", "j1"),
    );
    await waitFor(() => expect(listImportJobs).toHaveBeenCalled());
  });

  it("reloads and drops the local pointer when the deleted job was being viewed", async () => {
    // A job whose history row is also the currently open one (empty review).
    (listImportJobs as Mock).mockImplementation(async () => ({
      jobs: [job({ job_id: "j-empty", state: "review", file_count: 0 })],
      next_cursor: null,
    }));
    (getImportReview as Mock).mockResolvedValue({
      job: job({ job_id: "j-empty", state: "review", file_count: 0 }),
      digest: "digest",
      candidates: [],
    });
    (deleteImportJob as Mock).mockResolvedValue({ success: true });

    renderImporter();
    await screen.findByTestId("history-open-j-empty");
    fireEvent.click(screen.getByTestId("history-open-j-empty"));
    await screen.findByRole("heading", { name: tEs("importer.heading.review") });

    // Empty review shows the "Eliminar este job" button.
    fireEvent.click(screen.getByTestId("review-delete-job"));
    fireEvent.click(screen.getByRole("button", { name: "Eliminar" }));

    await waitFor(() =>
      expect(deleteImportJob).toHaveBeenCalledWith("mundo", "j-empty"),
    );
    // Returns to a fresh selection and clears the persisted pointer.
    await screen.findByRole("heading", { name: "Importar contenido" });
    expect(window.sessionStorage.getItem("demiurgos-importer-job:mundo")).toBeNull();
  });

  // -------------------------------------------------------------------------
  // Slice 2 — Hermes advisory enrichment (opt-in, advisory only).
  // -------------------------------------------------------------------------

  function classificationSuggestion(
    overrides: Partial<ClassificationSuggestion> = {},
  ): ClassificationSuggestion & { __type__: "classification" } {
    return {
      id: "cls-1",
      candidate_id: "c1",
      type: "personaje",
      tags: ["mago"],
      confidence: 0.82,
      evidence: "Nombre propio y rasgos mágicos en el primer párrafo.",
      provenance: { provider: "hermes-gateway", model: "hermes-agent" },
      review_state: "pending",
      __type__: "classification",
      ...overrides,
    };
  }

  function relationshipSuggestion(
    overrides: Partial<RelationshipSuggestion> = {},
  ): RelationshipSuggestion & { __type__: "relationship" } {
    return {
      id: "rel-1",
      source_candidate_id: "c1",
      target_candidate_id: null,
      target_name: "Ciudad Alta",
      relationship_type: "habita-en",
      confidence: 0.71,
      evidence: "Menciones explícitas a la Ciudad Alta.",
      provenance: { provider: "hermes-gateway", model: "hermes-agent" },
      review_state: "pending",
      __type__: "relationship",
      ...overrides,
    };
  }

  // PR4 — vision suggestions ride in the same enrichment payload with
  // ``__type__: "vision"`` (server shape from PR3). The media path is the
  // spool-relative location; no thumbnail_url is servable during review.
  function visionSuggestion(
    overrides: Partial<VisionSuggestion> = {},
  ): VisionSuggestion & { __type__: "vision" } {
    return {
      id: "vision:abc",
      candidate_id: "c1",
      relative_media_path: "media/Enciclopedia/portada.png",
      description: "Retrato de la reina en claroscuro",
      verdict: "confirma",
      analysis: "La imagen coincide con la descripción del texto.",
      tags: ["retrato"],
      confidence: 0.0,
      provenance: { provider: "vision", capability: "multimodal" },
      evidence: "image:media/Enciclopedia/portada.png",
      review_state: "pending",
      __type__: "vision",
      ...overrides,
    };
  }

  /** Wire analyze→review for tests that need enrichment in the payload. */
  function mockAnalyzeWithEnrichment(
    candidates: ImportCandidate[],
    reviewEnrichmentStatus: "ok" | "no_suggestions" | "error" | "disabled" = "ok",
  ) {
    (createImportJob as Mock).mockResolvedValue({ job: job({ state: "pending" }) });
    (streamImportFile as Mock).mockImplementation(
      async (
        _m: string,
        _j: string,
        file: File,
        _rel: string,
        onProgress?: (streamed: number, total: number) => void,
      ) => {
        onProgress?.(file.size, file.size);
        return file.size;
      },
    );
    (analyzeImportJob as Mock).mockResolvedValue({
      job: job({ state: "review" }),
      candidates: candidates.length,
      enrichment_status: reviewEnrichmentStatus,
    });
    const suggestions: Record<string, ImportSuggestion[]> = {};
    for (const c of candidates) {
      suggestions[c.candidate_id] = c.enrichment_json ?? [];
    }
    (getImportReview as Mock).mockResolvedValue({
      job: job({ state: "review" }),
      digest: "digest1",
      candidates,
      enrichment_status: reviewEnrichmentStatus,
      suggestions,
    });
  }

  it("always sends the enrich flag (enrichment is not user-toggleable)", async () => {
    mockAnalyzeToReview([candidate()]);
    renderImporter();

    // There is no enrichment checkbox on the select step: enrichment always
    // runs (the graph needs the resulting type/relationships) and the user
    // cannot opt out by accident.
    expect(screen.queryByTestId("enrich-toggle")).not.toBeInTheDocument();

    await selectFileAndAnalyze();
    // The flag is explicit ``{enrich: true}`` — no toggle can send false.
    // Vision is a UX decision: never exposed, never requested.
    expect(analyzeImportJob).toHaveBeenCalledWith(
      "mundo",
      expect.any(String),
      { enrich: true, vision: false },
    );
  });

  it("renders advisory cards with provenance and confidence per suggestion", async () => {
    const enriched: ImportCandidate = candidate({
      enrichment_json: [
        classificationSuggestion(),
        relationshipSuggestion(),
      ],
      enrichment_status: "ok",
    });
    mockAnalyzeWithEnrichment([enriched]);

    renderImporter();
    await screen.findByRole("heading", { name: "Importar contenido" });
    const input = screen.getByLabelText("Selección de fuentes");
    fireEvent.change(input, { target: { files: [new File(["abc"], "planos.md")] } });
    fireEvent.click(screen.getByRole("button", { name: /Analizar/ }));
    await screen.findByRole("heading", { name: tEs("importer.heading.review") });

    // Enrichment banner is shown when status is "ok".
    expect(screen.getByTestId("enrichment-banner")).toHaveAttribute(
      "data-enrichment-status",
      "ok",
    );

    // Both suggestion cards are present with their provenance + confidence.
    expect(screen.getByTestId("suggestion-cls-1")).toBeInTheDocument();
    expect(screen.getByTestId("suggestion-rel-1")).toBeInTheDocument();
    expect(screen.getByText(/confianza 82%/)).toBeInTheDocument();
    expect(screen.getByText(/confianza 71%/)).toBeInTheDocument();
    // Both suggestion cards carry the same provenance line; assert at
    // least one (not exactly one) is present so the test stays robust.
    expect(screen.getAllByText(/hermes-gateway/).length).toBeGreaterThan(0);
  });

  it("does not offer approve/reject decisions for funnel-generated metadata suggestions", async () => {
    const enriched: ImportCandidate = candidate({
      frontmatter: {
        title: "Planos",
        type: "concepto",
        description: "Ciudad alta",
        relaciones: [],
        state: "generated",
      },
      enrichment_json: [
        classificationSuggestion({ id: "cls-auto" }),
        relationshipSuggestion({ id: "rel-auto" }),
      ],
      enrichment_status: "ok",
    });
    mockAnalyzeWithEnrichment([enriched]);

    renderImporter();
    await screen.findByRole("heading", { name: "Importar contenido" });
    const input = screen.getByLabelText("Selección de fuentes");
    fireEvent.change(input, { target: { files: [new File(["abc"], "planos.md")] } });
    fireEvent.click(screen.getByRole("button", { name: /Analizar/ }));
    await screen.findByRole("heading", { name: tEs("importer.heading.review") });

    // Suggestions remain visible as assistant context, but the automatic
    // frontmatter already carries the decision, so no dead buttons appear.
    expect(screen.getByTestId("suggestion-cls-auto")).toBeInTheDocument();
    expect(screen.getByTestId("suggestion-rel-auto")).toBeInTheDocument();
    expect(screen.queryByTestId("suggestion-approve-cls-auto")).not.toBeInTheDocument();
    expect(screen.queryByTestId("suggestion-reject-cls-auto")).not.toBeInTheDocument();
    expect(screen.queryByTestId("suggestion-approve-rel-auto")).not.toBeInTheDocument();
    expect(screen.queryByTestId("suggestion-reject-rel-auto")).not.toBeInTheDocument();
    expect(
      screen.getByText(tEs("importer.candidate.textSuggestionsIntroAuto")),
    ).toBeInTheDocument();
  });

  it("renders relationship suggestions with the readable name, not the hex id (target_name primary)", async () => {
    const enriched: ImportCandidate = candidate({
      enrichment_json: [
        relationshipSuggestion({
          target_candidate_id: "7d2078e270c244f78b6f740a517f2dc2",
          target_name: "Ciudad Alta",
        }),
      ],
      enrichment_status: "ok",
    });
    mockAnalyzeWithEnrichment([enriched]);

    renderImporter();
    await screen.findByRole("heading", { name: "Importar contenido" });
    const input = screen.getByLabelText("Selección de fuentes");
    fireEvent.change(input, { target: { files: [new File(["abc"], "planos.md")] } });
    fireEvent.click(screen.getByRole("button", { name: /Analizar/ }));
    await screen.findByRole("heading", { name: tEs("importer.heading.review") });

    const card = screen.getByTestId("suggestion-rel-1");

    // The label prefers the readable name over the internal hex id.
    expect(card).toHaveTextContent("habita-en → Ciudad Alta");
    // The hex id must never be surfaced as the prominent relationship label.
    expect(card).not.toHaveTextContent("7d2078e270c244f78b6f740a517f2dc2");

    // The human-facing description (evidence) is the primary content.
    expect(card).toHaveTextContent("Menciones explícitas a la Ciudad Alta.");
  });

  it("falls back to the candidate id only when the readable name is blank", async () => {
    const enriched: ImportCandidate = candidate({
      enrichment_json: [
        relationshipSuggestion({
          target_candidate_id: "7d2078e270c244f78b6f740a517f2dc2",
          target_name: "   ",
        }),
      ],
      enrichment_status: "ok",
    });
    mockAnalyzeWithEnrichment([enriched]);

    renderImporter();
    await screen.findByRole("heading", { name: "Importar contenido" });
    const input = screen.getByLabelText("Selección de fuentes");
    fireEvent.change(input, { target: { files: [new File(["abc"], "planos.md")] } });
    fireEvent.click(screen.getByRole("button", { name: /Analizar/ }));
    await screen.findByRole("heading", { name: tEs("importer.heading.review") });

    expect(screen.getByTestId("suggestion-rel-1")).toHaveTextContent(
      "habita-en → 7d2078e270c244f78b6f740a517f2dc2",
    );
  });

  it("approving a suggestion posts to decisions and binds the ID to execute (slice 2)", async () => {
    const enriched: ImportCandidate = candidate({
      enrichment_json: [classificationSuggestion({ id: "cls-1" })],
      enrichment_status: "ok",
    });
    mockAnalyzeWithEnrichment([enriched]);
    (postReviewDecisions as Mock).mockResolvedValue({ accepted: 1 });

    renderImporter();
    const input = screen.getByLabelText("Selección de fuentes");
    fireEvent.change(input, { target: { files: [new File(["abc"], "planos.md")] } });
    fireEvent.click(screen.getByRole("button", { name: /Analizar/ }));
    await screen.findByRole("heading", { name: tEs("importer.heading.review") });

    // Approve the suggestion via the per-card button.
    fireEvent.click(screen.getByTestId("suggestion-approve-cls-1"));

    await waitFor(() => {
      expect(postReviewDecisions).toHaveBeenCalledWith(
        "mundo",
        expect.any(String),
        [{ suggestion_id: "cls-1", decision: "approve" }],
      );
    });

    // The summary surfaces the approved-IDs commitment so the reviewer
    // sees what the approval token will bind to.
    goToImportStage();
    expect(screen.getByTestId("approved-suggestions-summary")).toHaveTextContent(
      "1 sugerencia aprobada",
    );

    // Approve the group → the suggestion_ids round-trip through approve
    // and execute (server-side they bind to the single-use token).
    const approval: ImportApprovalResponse = {
      approval_id: "a1",
      token: "tok-1",
      digest: "digest1",
      expires_at: "2026-01-01T00:30:00",
    };
    (approveImportGroups as Mock).mockResolvedValue(approval);
    (executeImport as Mock).mockResolvedValue({
      job: job({ state: "completed" }),
      outcomes: [],
    });

    fireEvent.click(screen.getByTestId("import-cta"));
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(
      within(dialog).getByRole("button", { name: "Importar 1 ficha" }),
    );
    await waitFor(() => {
      expect(approveImportGroups).toHaveBeenCalledWith(
        "mundo",
        expect.any(String),
        ["fichas"],
        ["cls-1"],
        ["c1"],
      );
    });

    await waitFor(() => {
      expect(executeImport).toHaveBeenCalledWith(
        "mundo",
        expect.any(String),
        "digest1",
        "tok-1",
        ["cls-1"],
      );
    });
  });

  it("independent reject on one suggestion does not affect siblings (slice 2)", async () => {
    const enriched: ImportCandidate = candidate({
      enrichment_json: [
        classificationSuggestion({ id: "cls-keep" }),
        classificationSuggestion({ id: "cls-drop" }),
      ],
      enrichment_status: "ok",
    });
    mockAnalyzeWithEnrichment([enriched]);
    (postReviewDecisions as Mock).mockResolvedValue({ accepted: 1 });

    renderImporter();
    const input = screen.getByLabelText("Selección de fuentes");
    fireEvent.change(input, { target: { files: [new File(["abc"], "planos.md")] } });
    fireEvent.click(screen.getByRole("button", { name: /Analizar/ }));
    await screen.findByRole("heading", { name: tEs("importer.heading.review") });

    fireEvent.click(screen.getByTestId("suggestion-reject-cls-drop"));

    await waitFor(() => {
      expect(postReviewDecisions).toHaveBeenCalledWith(
        "mundo",
        expect.any(String),
        [{ suggestion_id: "cls-drop", decision: "reject" }],
      );
    });

    // The sibling stays pending — independent decisions are per-suggestion.
    expect(screen.getByTestId("suggestion-cls-drop")).toHaveAttribute(
      "data-suggestion-state",
      "rejected",
    );
    expect(screen.getByTestId("suggestion-cls-keep")).toHaveAttribute(
      "data-suggestion-state",
      "pending",
    );

    // Approve the sibling → only its ID ends up in approvedSuggestionIds.
    fireEvent.click(screen.getByTestId("suggestion-approve-cls-keep"));
    await waitFor(() => {
      expect(postReviewDecisions).toHaveBeenCalledWith(
        "mundo",
        expect.any(String),
        [{ suggestion_id: "cls-keep", decision: "approve" }],
      );
    });
    goToImportStage();
    expect(screen.getByTestId("approved-suggestions-summary")).toHaveTextContent(
      "1 sugerencia aprobada",
    );
  });

  it("renders vision suggestion cards with verdict, description, tags and advisory copy (PR4)", async () => {
    const enriched: ImportCandidate = candidate({
      enrichment_json: [
        classificationSuggestion(),
        visionSuggestion(),
      ],
      enrichment_status: "ok",
    });
    mockAnalyzeWithEnrichment([enriched]);
    renderImporter();
    const input = screen.getByLabelText("Selección de fuentes");
    fireEvent.change(input, { target: { files: [new File(["abc"], "planos.md")] } });
    fireEvent.click(screen.getByRole("button", { name: /Analizar/ }));
    await screen.findByRole("heading", { name: tEs("importer.heading.review") });

    // The vision card renders inside the candidate detail with its own
    // section, alongside the text suggestion family.
    expect(screen.getByTestId("vision-suggestions-c1")).toBeInTheDocument();
    const card = screen.getByTestId("suggestion-vision:abc");
    expect(card).toHaveAttribute("data-suggestion-state", "pending");

    // Verdict badge + family badge + advisory copy.
    expect(screen.getByText("confirma")).toBeInTheDocument();
    expect(screen.getByText("visión")).toBeInTheDocument();
    expect(
      screen.getByText(/Imágenes analizadas con visión — orientativas/),
    ).toBeInTheDocument();

    // Description (alt-text), spool path, tags, provenance, evidence.
    expect(
      screen.getByText("Retrato de la reina en claroscuro"),
    ).toBeInTheDocument();
    expect(
      screen.getByText("media/Enciclopedia/portada.png"),
    ).toBeInTheDocument();
    expect(screen.getByText("#retrato")).toBeInTheDocument();
    expect(screen.getByText(/Origen: vision/)).toBeInTheDocument();

    // Review-time images live in the spool (pre-gallery) — the card shows a
    // placeholder, never a broken <img>.
    expect(
      screen.getByLabelText("Imagen sin vista previa disponible"),
    ).toBeInTheDocument();

    // The text family still renders alongside (independent families).
    expect(screen.getByTestId("suggestion-cls-1")).toBeInTheDocument();
  });

  it("approving a vision suggestion posts the decision and binds the ID to execute (PR4)", async () => {
    const enriched: ImportCandidate = candidate({
      enrichment_json: [visionSuggestion()],
      enrichment_status: "ok",
    });
    mockAnalyzeWithEnrichment([enriched]);
    (postReviewDecisions as Mock).mockResolvedValue({ accepted: 1 });

    renderImporter();
    const input = screen.getByLabelText("Selección de fuentes");
    fireEvent.change(input, { target: { files: [new File(["abc"], "planos.md")] } });
    fireEvent.click(screen.getByRole("button", { name: /Analizar/ }));
    await screen.findByRole("heading", { name: tEs("importer.heading.review") });

    // Approve the image via the per-card button (same decisions endpoint
    // as text suggestions — the vision id is just another suggestion id).
    fireEvent.click(screen.getByTestId("suggestion-approve-vision:abc"));

    await waitFor(() => {
      expect(postReviewDecisions).toHaveBeenCalledWith(
        "mundo",
        expect.any(String),
        [{ suggestion_id: "vision:abc", decision: "approve" }],
      );
    });
    expect(screen.getByTestId("suggestion-vision:abc")).toHaveAttribute(
      "data-suggestion-state",
      "approved",
    );
    goToImportStage();
    expect(screen.getByTestId("approved-suggestions-summary")).toHaveTextContent(
      "1 sugerencia aprobada",
    );

    // The approved vision id round-trips through approve AND execute so the
    // executor registers the original in the gallery with alt-text.
    const approval: ImportApprovalResponse = {
      approval_id: "a1",
      token: "tok-1",
      digest: "digest1",
      expires_at: "2026-01-01T00:30:00",
    };
    (approveImportGroups as Mock).mockResolvedValue(approval);
    (executeImport as Mock).mockResolvedValue({
      job: job({ state: "completed" }),
      outcomes: [],
    });

    fireEvent.click(screen.getByTestId("import-cta"));
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(
      within(dialog).getByRole("button", { name: "Importar 1 ficha" }),
    );
    await waitFor(() => {
      expect(approveImportGroups).toHaveBeenCalledWith(
        "mundo",
        expect.any(String),
        ["fichas"],
        ["vision:abc"],
        ["c1"],
      );
    });

    await waitFor(() => {
      expect(executeImport).toHaveBeenCalledWith(
        "mundo",
        expect.any(String),
        "digest1",
        "tok-1",
        ["vision:abc"],
      );
    });
  });

  it("rejecting a vision suggestion keeps it out of the approval commitment (PR4)", async () => {
    const enriched: ImportCandidate = candidate({
      enrichment_json: [
        visionSuggestion(),
        classificationSuggestion({ id: "cls-1" }),
      ],
      enrichment_status: "ok",
    });
    mockAnalyzeWithEnrichment([enriched]);
    (postReviewDecisions as Mock).mockResolvedValue({ accepted: 1 });

    renderImporter();
    const input = screen.getByLabelText("Selección de fuentes");
    fireEvent.change(input, { target: { files: [new File(["abc"], "planos.md")] } });
    fireEvent.click(screen.getByRole("button", { name: /Analizar/ }));
    await screen.findByRole("heading", { name: tEs("importer.heading.review") });

    fireEvent.click(screen.getByTestId("suggestion-reject-vision:abc"));

    await waitFor(() => {
      expect(postReviewDecisions).toHaveBeenCalledWith(
        "mundo",
        expect.any(String),
        [{ suggestion_id: "vision:abc", decision: "reject" }],
      );
    });
    expect(screen.getByTestId("suggestion-vision:abc")).toHaveAttribute(
      "data-suggestion-state",
      "rejected",
    );
    // The text sibling stays pending — independent decisions.
    expect(screen.getByTestId("suggestion-cls-1")).toHaveAttribute(
      "data-suggestion-state",
      "pending",
    );
    // No approved suggestions → the summary stays hidden and no ID binds.
    expect(
      screen.queryByTestId("approved-suggestions-summary"),
    ).not.toBeInTheDocument();
  });

  it("shows the Hermes-unavailable banner when status is 'error' (fail-open)", async () => {
    mockAnalyzeWithEnrichment([candidate()], "error");
    renderImporter();
    const input = screen.getByLabelText("Selección de fuentes");
    fireEvent.change(input, { target: { files: [new File(["abc"], "planos.md")] } });
    fireEvent.click(screen.getByRole("button", { name: /Analizar/ }));
    await screen.findByRole("heading", { name: tEs("importer.heading.review") });

    const banner = screen.getByTestId("enrichment-banner");
    expect(banner).toHaveAttribute("data-enrichment-status", "error");
    expect(banner).toHaveTextContent(/El asistente no respondió/);
    // Fail-open: analyze already succeeded — the page is still in review.
    goToImportStage();
    expect(screen.getByTestId("import-cta")).toBeInTheDocument();
  });

  it("hides the enrichment banner when status is 'disabled' (legacy path)", async () => {
    mockAnalyzeWithEnrichment([candidate()], "disabled");
    renderImporter();
    const input = screen.getByLabelText("Selección de fuentes");
    fireEvent.change(input, { target: { files: [new File(["abc"], "planos.md")] } });
    fireEvent.click(screen.getByRole("button", { name: /Analizar/ }));
    await screen.findByRole("heading", { name: tEs("importer.heading.review") });

    expect(screen.queryByTestId("enrichment-banner")).not.toBeInTheDocument();
  });

  it("reverts optimistic state when the decisions endpoint rejects (slice 2)", async () => {
    const enriched: ImportCandidate = candidate({
      enrichment_json: [classificationSuggestion({ id: "cls-1" })],
      enrichment_status: "ok",
    });
    mockAnalyzeWithEnrichment([enriched]);
    (postReviewDecisions as Mock).mockRejectedValueOnce(
      // Use a plain Error so importErrorMessage falls through to
      // ``err.message`` — the 409/422/500 cases in ``getErrorMessage``
      // overwrite the wire detail with a fixed copy.
      new Error("suggestion_digest_mismatch"),
    );

    renderImporter();
    const input = screen.getByLabelText("Selección de fuentes");
    fireEvent.change(input, { target: { files: [new File(["abc"], "planos.md")] } });
    fireEvent.click(screen.getByRole("button", { name: /Analizar/ }));
    await screen.findByRole("heading", { name: tEs("importer.heading.review") });

    fireEvent.click(screen.getByTestId("suggestion-approve-cls-1"));

    // Failure path: the card flips back to pending (server is the authority)
    // and the error banner surfaces the reason.
    await waitFor(() => {
      expect(screen.getByTestId("suggestion-cls-1")).toHaveAttribute(
        "data-suggestion-state",
        "pending",
      );
    });
    // The ErrorBanner renders role="alert"; assert the server's wire
    // detail round-trips into the banner copy.
    const alerts = screen.getAllByRole("alert");
    const alertTexts = alerts.map((a) => a.textContent ?? "");
    expect(
      alertTexts.some((t) => t.includes("suggestion_digest_mismatch")),
    ).toBe(true);
  });

  it("shows 'Continuar análisis' for an intaking job and skips create+stream", async () => {
    // Clear accumulated calls from prior tests so the assertion below is
    // scoped to THIS test's interactions only.
    vi.mocked(createImportJob).mockClear();
    vi.mocked(streamImportFile).mockClear();
    vi.mocked(analyzeImportJob).mockClear();
    vi.mocked(getImportReview).mockClear();

    // Simulate sessionStorage recovery of a job stuck in "intaking" state.
    window.sessionStorage.setItem(
      "demiurgos-importer-job:mundo",
      JSON.stringify({ jobId: "j-intaking", sourceKind: "loose" }),
    );
    (getImportJob as Mock).mockResolvedValue({
      job: job({ job_id: "j-intaking", state: "intaking" }),
    });
    // Wire analyze → review so the flow completes after the button click.
    (analyzeImportJob as Mock).mockResolvedValue({
      job: job({ job_id: "j-intaking", state: "review" }),
      candidates: 1,
    });
    (getImportReview as Mock).mockResolvedValue({
      job: job({ job_id: "j-intaking", state: "review" }),
      digest: "digest-intaking",
      candidates: [candidate({ job_id: "j-intaking" })],
    });

    renderImporter();

    // Wait for recovery to finish and the select step to render.
    await screen.findByRole("heading", { name: "Importar contenido" });

    // The resume notice explains the file is already uploaded.
    expect(
      screen.getByText(/El archivo ya está subido en el servidor/),
    ).toBeInTheDocument();

    // The "Continuar análisis" button is present and enabled (no files
    // selected locally — sources.length === 0).
    const resumeBtn = screen.getByTestId("resume-analyze-btn");
    expect(resumeBtn).toBeEnabled();
    expect(resumeBtn).toHaveTextContent("Continuar análisis");

    // Click it — the flow should skip createImportJob and streamImportFile
    // and go straight to analyzeImportJob.
    fireEvent.click(resumeBtn);

    await screen.findByRole("heading", { name: tEs("importer.heading.review") });

    // createImportJob and streamImportFile were NEVER called — the file
    // was already on the server spool.
    expect(createImportJob).not.toHaveBeenCalled();
    expect(streamImportFile).not.toHaveBeenCalled();
    // analyzeImportJob was called with the recovered job ID and the
    // explicit enrich flag (default ON). Vision never requested (UX).
    expect(analyzeImportJob).toHaveBeenCalledWith(
      "mundo", "j-intaking", { enrich: true, vision: false },
    );
  });
});

describe("WorldImporter — structured frontmatter review (Phase 4)", () => {
  beforeEach(() => {
    (useWorlds as Mock).mockReturnValue({
      worlds: [world],
      isLoading: false,
      error: null,
      mutate: vi.fn(),
    });
    (listImportJobs as Mock).mockResolvedValue({ jobs: [], next_cursor: null });
  });

  afterEach(() => {
    window.sessionStorage.clear();
  });

  it("shows the H1-H5 authoring guide with empty-section behavior in review", async () => {
    mockAnalyzeToReview([candidate()]);
    renderImporter();
    await selectFileAndAnalyze();

    const guide = screen.getByTestId("authoring-guide");
    expect(guide).toBeInTheDocument();
    expect(
      within(guide).getByText("Guía de estructura H1–H5"),
    ).toBeInTheDocument();
    // H1 maps to a root/índice folder.
    expect(within(guide).getByText(/raíz\/índice del mundo/)).toBeInTheDocument();
    // H2–H5 map to fichas.
    expect(within(guide).getByText(/se convierte en una/)).toBeInTheDocument();
    // Empty scaffolding is preserved, never deleted.
    expect(
      within(guide).getByText(/andamiaje intencional se preserva/),
    ).toBeInTheDocument();
    // Childless text folds into the parent ficha.
    expect(
      within(guide).getByText(/texto plano de un encabezado sin hijos/),
    ).toBeInTheDocument();
  });

  it("surfaces the relation-quality report on the candidate", async () => {
    mockAnalyzeToReview([
      candidate({ relation_quality: ["standalone"] }),
    ]);
    renderImporter();
    await selectFileAndAnalyze();

    const block = screen.getByTestId("relation-quality-c1");
    expect(block).toHaveTextContent("Relación con el grafo");
    expect(block).toHaveTextContent("Sin relaciones ni menciones");
  });

  it("renders the generated frontmatter state badge and canonical identity", async () => {
    mockAnalyzeToReview([
      candidate({
        canonical_id: "Ayagares::Descripción Física::Forma Base",
        display_title: "Forma Base",
        summary:
          "La Forma Base es la morfología corporal estándar de la especie.",
        frontmatter: {
          title: "Forma Base",
          type: "lore",
          description: "Morfología corporal estándar.",
          relaciones: ["Ayagares::Especies"],
          state: "generated",
        },
      }),
    ]);
    renderImporter();
    await selectFileAndAnalyze();

    // Display title labels the row; canonical identity is shown in the body.
    // (The title appears in the row header and again in the frontmatter block.)
    expect(screen.getAllByText("Forma Base").length).toBeGreaterThan(0);
    expect(screen.getByTestId("canonical-id-c1")).toHaveTextContent(
      "Ayagares::Descripción Física::Forma Base",
    );

    // Internal metadata origin lives inside the collapsed technical details,
    // never as a competing pill in the summary row.
    expect(screen.getByTestId("frontmatter-state-c1")).toHaveTextContent(
      "Generados por el asistente",
    );
    expect(
      within(screen.getByTestId("technical-details-c1")).getByTestId(
        "frontmatter-state-c1",
      ),
    ).toBeInTheDocument();
    expect(screen.getByTestId("candidate-summary-c1")).not.toHaveTextContent(
      "Generados por el asistente",
    );

    // The reviewed frontmatter (title/type/description/relaciones) is visible.
    const fm = screen.getByTestId("frontmatter-c1");
    expect(within(fm).getByText("lore")).toBeInTheDocument();
    expect(
      within(fm).getByText("Morfología corporal estándar."),
    ).toBeInTheDocument();
    expect(
      within(fm).getByText("Ayagares::Especies"),
    ).toBeInTheDocument();

    // The dense summary is surfaced.
    expect(screen.getByTestId("summary-c1")).toHaveTextContent(
      "morfología corporal",
    );
  });

  it("labels the fallback metadata origin when enrichment failed open", async () => {
    mockAnalyzeToReview([
      candidate({
        display_title: "Manual Ficha",
        frontmatter: {
          title: "Manual Ficha",
          type: null,
          description: "",
          relaciones: [],
          state: "fallback",
        },
      }),
    ]);
    renderImporter();
    await selectFileAndAnalyze();

    expect(screen.getByTestId("frontmatter-state-c1")).toHaveTextContent(
      "De respaldo (el asistente no respondió)",
    );
  });

  it("isolates unresolved media as a non-blocking review warning", async () => {
    mockAnalyzeToReview([
      candidate({
        canonical_id: "Ayagares::Bestiario::Dragón",
        display_title: "Dragón",
        media_diagnostics: [
          {
            reference: "![][imagen1]",
            image_key: "imagen1",
            alt_text: "",
            status: "unresolved",
            target_path: "",
            target_ficha: "Ayagares::Bestiario::Dragón",
            message: "no hay definición para [imagen1]",
          },
          {
            reference: "![][mapa]",
            image_key: "mapa",
            alt_text: "",
            status: "resolved",
            target_path: "wiki/media/mapa.png",
            target_ficha: "Ayagares::Bestiario::Dragón",
            message: "",
          },
        ],
      }),
    ]);
    renderImporter();
    await selectFileAndAnalyze();

    // Header: the unresolved span is flagged for review.
    expect(screen.getByTestId("media-warning-c1")).toHaveTextContent(
      "1 imagen sin definir",
    );

    // Body: both diagnostics render; the unresolved one explains the isolation.
    const diags = screen.getByTestId("media-diagnostics-c1");
    expect(within(diags).getByText("![][imagen1]")).toBeInTheDocument();
    expect(within(diags).getByText("![][mapa]")).toBeInTheDocument();
    expect(
      within(diags).getByText(/no hay definición/),
    ).toBeInTheDocument();
    expect(within(diags).getByText("wiki/media/mapa.png")).toBeInTheDocument();
  });
});

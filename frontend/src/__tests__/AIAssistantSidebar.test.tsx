import { describe, expect, it, vi, beforeEach } from "vitest";
import { act, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import userEvent from "@testing-library/user-event";
import { AIAssistantSidebar } from "@/components/organisms/AIAssistantSidebar";
import { useAIAssistantSessions } from "@/hooks/useAIAssistantSessions";
import { useAppLanguage } from "@/hooks/useAppLanguage";
import { translate } from "@/i18n/messages";
import { tEs } from "@/__tests__/i18nTestUtils";
import { getGuidedMethods } from "@/api/methodologies";
import { getAssistantSettings } from "@/api/assistantSettings";
import {
  getAssistantRecoveryStatus,
  restartAssistant,
} from "@/api/assistantRecovery";
import type { GuidedCharacterSession } from "@/api/types";
import { fetchPendingEdits } from "@/api/assistantEdits";
import { fetchStructureProposals } from "@/api/structureProposals";

vi.mock("@/hooks/useAIAssistantSessions", () => ({
  useAIAssistantSessions: vi.fn(),
  GLOBAL_ASSISTANT_CONTEXT: "ideas-global",
}));

vi.mock("@/hooks/useAppLanguage", () => ({
  useAppLanguage: vi.fn(),
}));

vi.mock("@/api/assistantEdits", () => ({
  fetchPendingEdits: vi.fn(async () => ({ count: 0, items: [] })),
}));

vi.mock("@/api/structureProposals", () => ({
  fetchStructureProposals: vi.fn(async () => ({ count: 0, items: [] })),
}));

vi.mock("@/api/methodologies", () => ({
  getGuidedMethods: vi.fn(() =>
    Promise.resolve({ methods: [], default: null }),
  ),
}));

vi.mock("@/api/assistantRecovery", () => ({
  getAssistantRecoveryStatus: vi.fn(async () => ({
    gateway_running: false,
    state: "failed",
    cause: "exited",
    attempts: 3,
    can_restart: true,
    updated_at: null,
  })),
  restartAssistant: vi.fn(async () => ({
    action: "assistant-restart",
    accepted: true,
  })),
}));

vi.mock("@/api/assistantSettings", () => ({
  getAssistantSettings: vi.fn(async () => ({
    provider: "custom",
    base_url: "http://127.0.0.1:8642/v1",
    model: "deepseek-v4.1-flash",
    model_metadata: {
      id: "deepseek-v4.1-flash",
      label: "DeepSeek",
      capability: "text-only",
      pricing: null,
    },
    key_configured: true,
    models: [],
    active_profile: "default",
    revision: 1,
    runtime_state: "active",
    gateway_running: true,
  })),
}));

vi.mock("@/hooks/useWhisper", () => ({
  useWhisper: vi.fn(() => ({
    status: "idle",
    isRecording: false,
    isTranscribing: false,
    startRecording: vi.fn(),
    stopRecording: vi.fn(),
    error: null,
  })),
}));

const useSessionsMock = vi.mocked(useAIAssistantSessions);
const fetchPendingEditsMock = vi.mocked(fetchPendingEdits);
const fetchStructureProposalsMock = vi.mocked(fetchStructureProposals);
const getAssistantSettingsMock = vi.mocked(getAssistantSettings);
const getAssistantRecoveryStatusMock = vi.mocked(getAssistantRecoveryStatus);
const restartAssistantMock = vi.mocked(restartAssistant);
const getGuidedMethodsMock = vi.mocked(getGuidedMethods);
const useAppLanguageMock = vi.mocked(useAppLanguage);

/** The hook returns `{ language, t }` (AD-3); `t` resolves the real catalogue. */
const lang = (language: "es" | "en") => ({
  language,
  t: (key: Parameters<typeof translate>[1], params?: Parameters<typeof translate>[2]) =>
    translate(language, key, params),
});

type SessionsState = ReturnType<typeof useAIAssistantSessions>;

const createSessionsState = (
  overrides: Partial<SessionsState> = {},
): SessionsState => ({
  sessions: [],
  activeSession: {
    id: "session-42",
    title: "Revise the opening",
    messages: [
      { role: "user", content: "Revise the opening" },
      { role: "assistant", content: "I found an opportunity to clarify it." },
    ],
    createdAt: 1,
  },
  activeSessionId: "session-42",
  isSending: false,
  error: null,
  activity: {
    accepted: false,
    items: [],
    status: "neutral",
    warning: null,
    availability: "unknown",
  },
  evidence: { sources: [], warnings: [], status: "neutral" },
  createSession: vi.fn(),
  switchSession: vi.fn(),
  deleteSession: vi.fn(),
  forkSession: vi.fn(),
  sendMessage: vi.fn(),
  attachDocument: vi.fn(async () => {}),
  removeAttachment: vi.fn(),
  attaching: null,
  cancelSend: vi.fn(),
  canEditLast: true,
  rewindLastTurn: vi.fn(async () => null),
  editLastMessage: vi.fn(async () => {}),
  resolveGuidedProposal: vi.fn(),
  resolveGuidedConsent: vi.fn(),
  ...overrides,
});

describe("AIAssistantSidebar edit action", () => {
  beforeEach(() => {
    useSessionsMock.mockReturnValue(createSessionsState());
    useAppLanguageMock.mockReturnValue(lang("es"));
    fetchPendingEditsMock.mockReset();
    fetchPendingEditsMock.mockResolvedValue({ count: 0, items: [] });
  });

  it("focuses the assistant composer when the Author starts typing outside an input", async () => {
    const user = userEvent.setup();
    render(<AIAssistantSidebar mundo="Vibrantes" />);
    const composer = screen.getByPlaceholderText(tEs("assistant.composer.placeholder"));
    expect(composer).not.toHaveFocus();

    await user.keyboard("h");

    expect(composer).toHaveFocus();
  });

  it("renders a pending structural proposal card and opens it", async () => {
    const user = userEvent.setup();
    const proposal = {
      proposal_id: "org-1",
      world: "Vibrantes",
      operations: [
        { kind: "create_folder" as const, path: "lore/geografia" },
        { kind: "move" as const, from: "lore/a.md", to: "lore/geografia/a.md" },
      ],
      rationale: "Organize",
      created_at_ms: 1,
      digest: "digest",
      affected_files: 1,
      counts: { create_folders: 1, moves: 1 },
    };
    fetchStructureProposalsMock.mockResolvedValueOnce({
      count: 1,
      items: [proposal],
    });
    const onStructureProposal = vi.fn();
    render(
      <AIAssistantSidebar
        mundo="Vibrantes"
        onStructureProposal={onStructureProposal}
      />,
    );

    const open = await screen.findByRole("button", { name: "Ver propuesta" });
    await user.click(open);

    expect(onStructureProposal).toHaveBeenCalledWith(proposal);
  });

  it("hides the paused voice-input button from the composer", () => {
    render(<AIAssistantSidebar mundo="Vibrantes" />);

    expect(
      screen.queryByRole("button", { name: "Revisar y aprobar el diff del personaje" }),
    ).not.toBeInTheDocument();
  });

  it("offers a persistent draft save while the questionnaire is still open", async () => {
    const onGuidedReview = vi.fn();
    const draft = {
      proposal_id: "draft-1",
      target: "personajes/hesia.md",
      base_revision: "",
      proposed_content: "---\nstatus: draft\n---\n",
      proposed_digest: "d",
      rationale: "r",
      is_new_file: true,
      partial: true,
      status: "draft" as const,
    };
    const requestGuidedReview = vi.fn().mockResolvedValue(draft);
    useSessionsMock.mockReturnValue(createSessionsState({
      requestGuidedReview,
      activeSession: {
        id: "session-42",
        title: "Create a character",
        messages: [],
        createdAt: 1,
        guided: {
          protocol_version: "guided-character-v1",
          session_id: "guided-42",
          world: "Vibrantes",
          phase: "conversation",
          mode: "full",
          depth: "standard",
          revision: 7,
          path: "fields",
          pending_question: null,
          messages: [],
          candidate: {
            accepted_canon: { identidad: { value: { nombre: "Hesia" } } },
            proposals: { oficio: "repara Dvins" },
            unresolved_references: [],
            conflicts: [],
          },
          proposal: null,
          can_save_partial: true,
          field_progress: {
            nivel: "2º",
            index: 4,
            total: 21,
            key: "edad",
            label: "Edad",
            hint: "Los años que lleva viva.",
            examples: [],
            optional: false,
            covered: ["nombre", "deseo"],
            skipped: [],
            complete: false,
          },
        },
      },
    }));

    render(<AIAssistantSidebar mundo="Vibrantes" onGuidedReview={onGuidedReview} />);
    const save = screen.getByRole("button", { name: "Guardar lo que hay" });
    await userEvent.setup().click(save);
    expect(requestGuidedReview).toHaveBeenCalledWith(true);
    expect(onGuidedReview).toHaveBeenCalledWith(draft);
  });

  it("keeps the partial save available when the full review is also available", () => {
    // S7: the draft save is persistent whenever the session holds material,
    // independently of gate completeness. The full review appearing must not
    // hide it (regression fixed 2026-12-07).
    const onGuidedReview = vi.fn();
    const requestGuidedReview = vi.fn().mockResolvedValue(null);
    useSessionsMock.mockReturnValue(createSessionsState({
      requestGuidedReview,
      activeSession: {
        id: "session-42",
        title: "Create a character",
        messages: [],
        createdAt: 1,
        guided: {
          protocol_version: "guided-character-v1",
          session_id: "guided-42",
          world: "Vibrantes",
          phase: "conversation",
          mode: "full",
          depth: "standard",
          revision: 25,
          path: "explore",
          pending_question: "¿Lo fijamos como personaje de 1º nivel?",
          messages: [],
          candidate: {
            accepted_canon: { identidad: { value: { nombre: "Hesia" } } },
            proposals: { oficio: "repara Dvins" },
            unresolved_references: [],
            conflicts: [],
          },
          proposal: null,
          can_save_partial: true,
        },
      },
    }));

    render(<AIAssistantSidebar mundo="Vibrantes" onGuidedReview={onGuidedReview} />);

    expect(
      screen.getByRole("button", { name: tEs("guided.partialSave.action") }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: tEs("assistant.review.action") }),
    ).toBeInTheDocument();
  });

  it("does not steal focus from another input", async () => {
    const user = userEvent.setup();
    const outside = document.createElement("input");
    document.body.appendChild(outside);
    outside.focus();
    render(<AIAssistantSidebar mundo="Vibrantes" />);

    await user.keyboard("h");

    expect(outside).toHaveFocus();
    outside.remove();
  });

  it("opens the assistant's pending proposal when the turn finishes", async () => {
    const onEditProposal = vi.fn();
    fetchPendingEditsMock.mockResolvedValue({
      count: 1,
      items: [
        {
          proposal_id: "edit-1",
          target: "personajes/ganic.md",
          base_revision: "rev",
          proposed_content: "# Ganic\n",
          proposed_digest: "d".repeat(64),
          rationale: "r",
          is_new_file: false,
        },
      ],
    });

    useSessionsMock.mockReturnValue({ ...createSessionsState(), isSending: true });
    const { rerender } = render(
      <AIAssistantSidebar mundo="Vibrantes" onEditProposal={onEditProposal} />,
    );
    useSessionsMock.mockReturnValue({ ...createSessionsState(), isSending: false });
    rerender(
      <AIAssistantSidebar mundo="Vibrantes" onEditProposal={onEditProposal} />,
    );

    await waitFor(() => expect(onEditProposal).toHaveBeenCalled());
    expect(fetchPendingEditsMock).toHaveBeenCalledWith(
      "Vibrantes",
      expect.any(Number),
    );
  });

  it("does not open anything when the turn produced no proposal", async () => {
    const onEditProposal = vi.fn();
    fetchPendingEditsMock.mockResolvedValue({ count: 0, items: [] });

    useSessionsMock.mockReturnValue({ ...createSessionsState(), isSending: true });
    const { rerender } = render(
      <AIAssistantSidebar mundo="Vibrantes" onEditProposal={onEditProposal} />,
    );
    useSessionsMock.mockReturnValue({ ...createSessionsState(), isSending: false });
    rerender(
      <AIAssistantSidebar mundo="Vibrantes" onEditProposal={onEditProposal} />,
    );

    await waitFor(() => expect(fetchPendingEditsMock).toHaveBeenCalled());
    expect(onEditProposal).not.toHaveBeenCalled();
  });
});

describe("AIAssistantSidebar pending edit proposals inbox", () => {
  const proposal = {
    proposal_id: "edit-1",
    target: "personajes/ilse-farera.md",
    base_revision: "rev",
    proposed_content: "# Ilse\n",
    proposed_digest: "d".repeat(64),
    rationale: "Cambiar la edad a 28",
    is_new_file: false,
  };

  beforeEach(() => {
    useSessionsMock.mockReturnValue(createSessionsState());
    useAppLanguageMock.mockReturnValue(lang("es"));
    fetchPendingEditsMock.mockReset();
    fetchPendingEditsMock.mockResolvedValue({ count: 0, items: [] });
  });

  it("opens the full proposals screen from the header and launches the Diff on click", async () => {
    const onEditProposal = vi.fn();
    fetchPendingEditsMock.mockResolvedValue({ count: 1, items: [proposal] });
    const user = userEvent.setup();

    render(
      <AIAssistantSidebar mundo="Marescalia" onEditProposal={onEditProposal} />,
    );

    const trigger = await screen.findByTestId("proposals-trigger");
    await waitFor(() => expect(trigger).toHaveTextContent("1"));
    await user.click(trigger);

    expect(
      await screen.findByRole("heading", { name: "Propuestas pendientes" }),
    ).toBeInTheDocument();
    expect(await screen.findByTestId("pending-edit-proposals")).toHaveTextContent(
      "personajes/ilse-farera.md",
    );
    expect(screen.getByText("Cambiar la edad a 28")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Revisar" }));
    expect(onEditProposal).toHaveBeenCalledWith(proposal);
  });

  it("refreshes the inbox on window focus so proposals from other channels appear", async () => {
    let items: typeof proposal[] = [];
    fetchPendingEditsMock.mockImplementation(async () => ({
      count: items.length,
      items,
    }));
    const user = userEvent.setup();
    render(<AIAssistantSidebar mundo="Marescalia" onEditProposal={vi.fn()} />);

    await waitFor(() =>
      expect(fetchPendingEditsMock).toHaveBeenCalledWith("Marescalia", 0),
    );
    expect(screen.getByTestId("proposals-trigger")).not.toHaveTextContent("1");

    items = [proposal];
    await act(async () => {
      window.dispatchEvent(new Event("focus"));
    });
    await waitFor(() =>
      expect(fetchPendingEditsMock.mock.calls.length).toBeGreaterThanOrEqual(2),
    );

    await user.click(screen.getByTestId("proposals-trigger"));
    expect(await screen.findByTestId("pending-edit-proposals")).toHaveTextContent(
      "personajes/ilse-farera.md",
    );
  });

  it("shows an empty state on the proposals screen when nothing is pending", async () => {
    const user = userEvent.setup();
    render(<AIAssistantSidebar mundo="Marescalia" onEditProposal={vi.fn()} />);
    await user.click(screen.getByTestId("proposals-trigger"));
    expect(
      await screen.findByText("No hay propuestas pendientes."),
    ).toBeInTheDocument();
  });

  it("reports the pending count for the tab badge", async () => {
    const onPendingEditsCount = vi.fn();
    fetchPendingEditsMock.mockResolvedValue({ count: 1, items: [proposal] });
    render(
      <AIAssistantSidebar
        mundo="Marescalia"
        onEditProposal={vi.fn()}
        onPendingEditsCount={onPendingEditsCount}
      />,
    );

    await waitFor(() => expect(onPendingEditsCount).toHaveBeenCalledWith(1));
  });
});

describe("AIAssistantSidebar activity and evidence", () => {
  beforeEach(() => {
    useSessionsMock.mockReturnValue(createSessionsState());
    useAppLanguageMock.mockReturnValue(lang("es"));
  });

  it("keeps the assistant answer while the activity panel is gated", () => {
    useSessionsMock.mockReturnValue(
      createSessionsState({
        activity: {
          accepted: true,
          status: "running",
          warning: null,
          availability: "available",
          items: [
            { item_id: "search-1", operation: "Search world", status: "running" },
            {
              item_id: "read-1",
              operation: "Read world",
              status: "succeeded",
              path: "lore/confirmed.md",
            },
            {
              item_id: "failed-1",
              operation: "Read world",
              status: "failed",
              warning: "Evidence incomplete.",
            },
          ],
        },
        evidence: {
          sources: ["lore/confirmed.md", "/etc/passwd"],
          warnings: ["Evidence incomplete.", "provider secret"],
          status: "incomplete",
        },
      }),
    );

    render(<AIAssistantSidebar mundo="Vibrantes" />);

    expect(screen.getByText("I found an opportunity to clarify it.")).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Actividad y evidencia" })).not.toBeInTheDocument();
    expect(screen.queryByText("No hay fuentes del mundo confirmadas.")).not.toBeInTheDocument();
  });

  it("preserves the answer after a partial activity failure", () => {
    useSessionsMock.mockReturnValue(
      createSessionsState({
        activity: {
          accepted: true,
          status: "complete",
          warning: "Evidence incomplete.",
          availability: "available",
          items: [
            { item_id: "read-1", operation: "Read world", status: "succeeded", path: "lore/confirmed.md" },
            { item_id: "search-1", operation: "Search world", status: "failed", warning: "Evidence incomplete." },
          ],
        },
        evidence: {
          sources: ["lore/confirmed.md"],
          warnings: ["Evidence incomplete."],
          status: "incomplete",
        },
      }),
    );

    render(<AIAssistantSidebar mundo="Vibrantes" />);

    expect(screen.getByText("I found an opportunity to clarify it.")).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Actividad y evidencia" })).not.toBeInTheDocument();
  });

  it("uses neutral evidence copy for an unchanged legacy answer", () => {
    render(<AIAssistantSidebar mundo="Vibrantes" />);

    expect(screen.getByText("I found an opportunity to clarify it.")).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Actividad y evidencia" })).not.toBeInTheDocument();
  });

  it("explains unavailable activity while the legacy request is thinking", () => {
    useSessionsMock.mockReturnValue(
      createSessionsState({
        activeSession: {
          id: "session-42",
          title: "Revise the opening",
          messages: [{ role: "user", content: "Revise the opening" }],
          createdAt: 1,
        },
        isSending: true,
      }),
    );

    render(<AIAssistantSidebar mundo="Vibrantes" />);

    // The live panel owns the in-flight turn; the safe-channel copy explains
    // why no source has been confirmed yet.
    expect(
      screen.getByRole("region", { name: "Actividad y evidencia" }),
    ).toHaveTextContent(tEs("assistant.activity.safeChannel"));
  });

  it("explains when live activity is unavailable after the legacy fallback", () => {
    useSessionsMock.mockReturnValue(
      createSessionsState({
        activity: {
          accepted: false,
          items: [],
          status: "neutral",
          warning: null,
          availability: "unavailable",
          availabilityReason: "file_evidence_contract_unverified",
        },
      }),
    );

    render(<AIAssistantSidebar mundo="Vibrantes" />);

    expect(screen.queryByRole("region", { name: "Actividad y evidencia" })).not.toBeInTheDocument();
  });
});

describe("AIAssistantSidebar single conversation", () => {
  beforeEach(() => {
    useSessionsMock.mockReturnValue(createSessionsState());
    useAppLanguageMock.mockReturnValue(lang("es"));
  });

  it("keeps the normal chat surface in the personajes section", () => {
    render(<AIAssistantSidebar mundo="Vibrantes" section="personajes" />);

    expect(screen.getByText("I found an opportunity to clarify it.")).toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: "Assistant chat" })).not.toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: "Guided creation" })).not.toBeInTheDocument();
  });

  it.each([
    {
      language: "es" as const,
      prompt: "I want to create a character",
      yes: "Sí, comenzar",
      no: "No, cancelar",
      value: "sí",
      explanation: "no comenzará ninguna propuesta guiada",
    },
    {
      language: "en" as const,
      prompt: "Quiero crear un personaje",
      yes: "Yes, start",
      no: "No, cancel",
      value: "yes",
      explanation: "no guided proposal will start",
    },
  ])("uses the configured $language UI language, ignoring the $prompt prompt", async ({ language, prompt, yes, no, value, explanation }) => {
    useAppLanguageMock.mockReturnValue(lang(language));
    const sendMessage = vi.fn();
    useSessionsMock.mockReturnValue(createSessionsState({
      sendMessage,
      activeSession: {
        id: "session-42",
        title: "Create a character",
        messages: [{ role: "user", content: prompt }],
        createdAt: 1,
        guided: {
          protocol_version: "guided-character-v1",
          session_id: "guided-42",
          world: "Vibrantes",
          phase: "confirmation",
          mode: "full",
          depth: "standard",
          revision: 1,
          pending_question: "Continue?",
          messages: [],
          candidate: { accepted_canon: {}, proposals: {}, unresolved_references: [], conflicts: [] },
          proposal: null,
        },
      },
    }));

    const user = userEvent.setup();
    render(<AIAssistantSidebar mundo="Vibrantes" />);

    expect(screen.getByText(new RegExp(explanation))).toBeInTheDocument();
    expect(screen.getByRole("button", { name: yes })).toBeEnabled();
    expect(screen.getByRole("button", { name: no })).toBeEnabled();
    expect(screen.getByRole("textbox")).toBeDisabled();
    await user.click(screen.getByRole("button", { name: yes }));
    expect(sendMessage).toHaveBeenCalledWith(value, { displayText: yes });
    await user.click(screen.getByRole("button", { name: no }));
    expect(sendMessage).toHaveBeenCalledWith("no", { displayText: no });
  });

  it("does not render confirmation controls outside the confirmation phase", () => {
    render(<AIAssistantSidebar mundo="Vibrantes" />);
    expect(screen.queryByRole("button", { name: "Yes, start" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Sí, comenzar" })).not.toBeInTheDocument();
  });

  it("does not show character modes outside the personajes landing view", () => {
    render(<AIAssistantSidebar mundo="Vibrantes" section="lore" />);

    expect(screen.queryByRole("tablist", { name: "Assistant mode" })).not.toBeInTheDocument();
  });

  it("renders the pending guided question when no assistant message exists yet", () => {
    useSessionsMock.mockReturnValue(createSessionsState({
      activeSession: {
        id: "session-42",
        title: "Create a character",
        messages: [{ role: "user", content: "me gustaría crear un personaje" }],
        createdAt: 1,
        guided: {
          protocol_version: "guided-character-v1",
          session_id: "guided-42",
          world: "Vibrantes",
          phase: "conversation",
          mode: "full",
          depth: "standard",
          revision: 1,
          pending_question: "¿Cuál es el deseo que define a este personaje?",
          messages: [],
          candidate: { accepted_canon: {}, proposals: {}, unresolved_references: [], conflicts: [] },
          proposal: null,
        },
      },
    }));

    render(<AIAssistantSidebar mundo="Vibrantes" />);
    expect(
      screen.getByText("¿Cuál es el deseo que define a este personaje?"),
    ).toBeInTheDocument();
  });

  it("asks the creation path with real buttons", async () => {
    const sendMessage = vi.fn();
    useSessionsMock.mockReturnValue(createSessionsState({
      sendMessage,
      activeSession: {
        id: "session-42",
        title: "Create a character",
        messages: [{ role: "user", content: "quiero crear un personaje nuevo" }],
        createdAt: 1,
        guided: {
          protocol_version: "guided-character-v1",
          session_id: "guided-42",
          world: "Vibrantes",
          phase: "conversation",
          mode: "full",
          depth: "standard",
          revision: 1,
          path: "",
          pending_question: "Antes de empezar: ¿cómo prefieres crear esta ficha?",
          messages: [],
          candidate: { accepted_canon: {}, proposals: {}, unresolved_references: [], conflicts: [] },
          proposal: null,
          flow: {
            flow_id: "guided-character",
            entity_type: "personaje",
            target_section: "personajes",
            ui_copy_key: "character",
            structure: "structured",
          },
        },
      },
    }));

    const user = userEvent.setup();
    render(<AIAssistantSidebar mundo="Vibrantes" />);

    // The card IS the question: the stored/pending prose copy would duplicate
    // it and tell the author to type "1"/"2" instead of clicking.
    expect(screen.queryByText(/Antes de empezar/)).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: tEs("guided.path.explore") }));
    expect(sendMessage).toHaveBeenCalledWith("1", {
      displayText: tEs("guided.path.explore"),
    });
    await user.click(screen.getByRole("button", { name: tEs("guided.path.fields") }));
    expect(sendMessage).toHaveBeenCalledWith("2", {
      displayText: tEs("guided.path.fields"),
    });
  });

  it("hides the stored creation-path question and gives both paths equal weight", () => {
    const pathQuestion =
      "Antes de empezar: ¿cómo prefieres crear esta ficha? 1) Descubrirla conmigo, conversando (40/60). 2) Completarla paso a paso, campo por campo. Responde 1 o 2.";
    useSessionsMock.mockReturnValue(createSessionsState({
      activeSession: {
        id: "session-42",
        title: "Create a character",
        messages: [
          { role: "user", content: "quiero crear un personaje nuevo" },
          { role: "assistant", content: pathQuestion },
        ],
        createdAt: 1,
        guided: {
          protocol_version: "guided-character-v1",
          session_id: "guided-42",
          world: "Vibrantes",
          phase: "conversation",
          mode: "full",
          depth: "standard",
          revision: 1,
          path: "",
          pending_question: pathQuestion,
          messages: [],
          candidate: { accepted_canon: {}, proposals: {}, unresolved_references: [], conflicts: [] },
          proposal: null,
          flow: {
            flow_id: "guided-character",
            entity_type: "personaje",
            target_section: "personajes",
            ui_copy_key: "character",
            structure: "structured",
          },
        },
      },
    }));

    render(<AIAssistantSidebar mundo="Vibrantes" />);

    expect(screen.queryByText(/Antes de empezar/)).not.toBeInTheDocument();
    const explore = screen.getByRole("button", { name: tEs("guided.path.explore") });
    const fields = screen.getByRole("button", { name: tEs("guided.path.fields") });
    // Both options are equally valid paths: same button affordance, no default.
    expect(explore.className).toBe(fields.className);
    expect(explore).toHaveTextContent("Descubrirla conmigo (40/60)");
  });

  it("does not offer the creation path for a conversational entity flow", () => {
    useSessionsMock.mockReturnValue(createSessionsState({
      activeSession: {
        id: "session-entity",
        title: "Crear herramienta",
        messages: [{ role: "user", content: "creemos la herramienta" }],
        createdAt: 1,
        guided: {
          protocol_version: "guided-character-v1",
          session_id: "guided-entity",
          world: "Vibrantes",
          phase: "conversation",
          mode: "full",
          depth: "standard",
          revision: 1,
          path: "",
          pending_question: "¿Cómo se llama la herramienta?",
          messages: [],
          candidate: { accepted_canon: {}, proposals: {}, unresolved_references: [], conflicts: [] },
          proposal: null,
          flow: {
            flow_id: "guided-entity",
            entity_type: "entidad",
            target_section: "lore",
            ui_copy_key: "entity",
            structure: "conversational",
          },
        },
      },
    }));

    render(<AIAssistantSidebar mundo="Vibrantes" />);

    // Only a structured ficha has a finite field plan: an entity session must
    // never be offered "Completar paso a paso".
    expect(
      screen.queryByRole("button", { name: tEs("guided.path.explore") }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: tEs("guided.path.fields") }),
    ).not.toBeInTheDocument();
  });

  it("asks the narrative level with a card and hides the field cursor", async () => {
    const sendMessage = vi.fn();
    const levelQuestion =
      "¿Qué nivel narrativo ocupa este personaje: 1º principal, 2º secundario o 3º relleno?";
    useSessionsMock.mockReturnValue(createSessionsState({
      sendMessage,
      activeSession: {
        id: "session-42",
        title: "Create a character",
        messages: [{ role: "user", content: "Completar la ficha paso a paso" }],
        createdAt: 1,
        guided: {
          protocol_version: "guided-character-v1",
          session_id: "guided-42",
          world: "Vibrantes",
          phase: "conversation",
          mode: "full",
          depth: "standard",
          revision: 2,
          path: "fields",
          pending_kind: "level",
          level: "",
          pending_question: levelQuestion,
          messages: [],
          candidate: { accepted_canon: {}, proposals: {}, unresolved_references: [], conflicts: [] },
          proposal: null,
          field_progress: {
            nivel: "1º",
            index: 1,
            total: 36,
            key: "nombre",
            label: "Nombre",
            hint: "El nombre con el que se lo conoce en el mundo.",
            examples: [],
            optional: false,
            covered: [],
            skipped: [],
            complete: false,
          },
        },
      },
    }));

    const user = userEvent.setup();
    render(<AIAssistantSidebar mundo="Vibrantes" />);

    // The card asks the level; the prose copy and the field cursor wait.
    expect(screen.queryByText(levelQuestion)).not.toBeInTheDocument();
    expect(screen.queryByText(/Campo 1 de/)).not.toBeInTheDocument();
    const principal = screen.getByRole("button", { name: tEs("guided.level.principal") });
    const secondary = screen.getByRole("button", { name: tEs("guided.level.secondary") });
    expect(principal.className).toBe(secondary.className);
    await user.click(principal);
    expect(sendMessage).toHaveBeenCalledWith("1", {
      displayText: tEs("guided.level.principal"),
    });
  });

  it("dismisses the creation-path card while the answer is in flight", () => {
    useSessionsMock.mockReturnValue(createSessionsState({
      isSending: true,
      activeSession: {
        id: "session-42",
        title: "Create a character",
        messages: [{ role: "user", content: "quiero crear un personaje nuevo" }],
        createdAt: 1,
        guided: {
          protocol_version: "guided-character-v1",
          session_id: "guided-42",
          world: "Vibrantes",
          phase: "conversation",
          mode: "full",
          depth: "standard",
          revision: 1,
          path: "",
          pending_kind: "path",
          pending_question: "Antes de empezar: ¿cómo prefieres crear esta ficha?",
          messages: [],
          candidate: { accepted_canon: {}, proposals: {}, unresolved_references: [], conflicts: [] },
          proposal: null,
        },
      },
    }));

    render(<AIAssistantSidebar mundo="Vibrantes" />);
    expect(
      screen.queryByRole("button", { name: tEs("guided.path.explore") }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: tEs("guided.path.fields") }),
    ).not.toBeInTheDocument();
  });

  it("hides the creation-path buttons once the author chose", () => {
    useSessionsMock.mockReturnValue(createSessionsState({
      activeSession: {
        id: "session-42",
        title: "Create a character",
        messages: [{ role: "user", content: "quiero crear un personaje nuevo" }],
        createdAt: 1,
        guided: {
          protocol_version: "guided-character-v1",
          session_id: "guided-42",
          world: "Vibrantes",
          phase: "conversation",
          mode: "full",
          depth: "standard",
          revision: 2,
          path: "explore",
          pending_question: "¿Cuál es el deseo que define a este personaje?",
          messages: [],
          candidate: { accepted_canon: {}, proposals: {}, unresolved_references: [], conflicts: [] },
          proposal: null,
        },
      },
    }));

    render(<AIAssistantSidebar mundo="Vibrantes" />);
    expect(
      screen.queryByRole("button", { name: tEs("guided.path.explore") }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: tEs("guided.path.fields") }),
    ).not.toBeInTheDocument();
  });

  it("hides character review until the guided candidate is meaningful", () => {
    const onGuidedReview = vi.fn();
    useSessionsMock.mockReturnValue(createSessionsState({
      activeSession: {
        id: "session-42",
        title: "Create a character",
        messages: [],
        createdAt: 1,
        guided: {
          protocol_version: "guided-character-v1",
          session_id: "guided-42",
          world: "Vibrantes",
           phase: "conversation",
           mode: "full",
           depth: "standard",
          revision: 1,
          pending_question: "What drives them?",
          messages: [],
          candidate: { accepted_canon: {}, proposals: {}, unresolved_references: [], conflicts: [] },
          proposal: null,
        },
      },
    }));

    render(<AIAssistantSidebar mundo="Vibrantes" onGuidedReview={onGuidedReview} />);
    expect(screen.queryByRole("button", { name: "Review and approve character diff" })).not.toBeInTheDocument();
  });

  it("renders guided review as an explicit accessible action", async () => {
    const onGuidedReview = vi.fn();
    const requestGuidedReview = vi.fn().mockResolvedValue({} as never);
    useSessionsMock.mockReturnValue(createSessionsState({
      requestGuidedReview,
      activeSession: {
        id: "session-42",
        title: "Create a character",
        messages: [],
        createdAt: 1,
        guided: {
          protocol_version: "guided-character-v1",
          session_id: "guided-42",
          world: "Vibrantes",
           phase: "conversation",
           mode: "full",
           depth: "standard",
          revision: 1,
          pending_question: "What drives them?",
          messages: [],
          candidate: { accepted_canon: {}, proposals: { desire: "freedom" }, unresolved_references: [], conflicts: [] },
          proposal: null,
        },
      },
    }));

    render(<AIAssistantSidebar mundo="Vibrantes" onGuidedReview={onGuidedReview} />);
    const action = screen.getByRole("button", { name: "Revisar y aprobar el diff del personaje" });
    expect(action).toHaveAttribute("type", "button");
    await userEvent.setup().click(action);
    expect(requestGuidedReview).toHaveBeenCalled();
  });

  it("names where the guided sheet will be saved and offers to create it", async () => {
    const onGuidedReview = vi.fn();
    const requestGuidedReview = vi.fn().mockResolvedValue({} as never);
    useSessionsMock.mockReturnValue(createSessionsState({
      requestGuidedReview,
      activeSession: {
        id: "session-42",
        title: "Create a character",
        messages: [],
        createdAt: 1,
        guided: {
          protocol_version: "guided-character-v1",
          session_id: "guided-42",
          world: "Vibrantes",
          phase: "conversation",
          mode: "full",
          depth: "standard",
          revision: 7,
          pending_question: null,
          messages: [],
          candidate: {
            accepted_canon: { identidad: { value: { nombre: "Ganic" } } },
            proposals: { oficio: "repara Dvins" },
            unresolved_references: [],
            conflicts: [],
          },
          proposal: null,
          target_preview: "personajes/ganic.md",
          target_level: "2º",
        },
      },
    }));

    render(<AIAssistantSidebar mundo="Vibrantes" onGuidedReview={onGuidedReview} />);

    expect(screen.getByText("personajes/ganic.md")).toBeInTheDocument();
    expect(screen.getByText("La ficha quedará guardada en")).toBeInTheDocument();
    expect(screen.getByText("Ficha de 2º nivel")).toBeInTheDocument();
    const create = screen.getByRole("button", { name: "Crear la ficha" });
    await userEvent.setup().click(create);
    expect(requestGuidedReview).toHaveBeenCalled();
  });

  it("withholds the create offer until the guided questionnaire is complete", () => {
    const onGuidedReview = vi.fn();
    const requestGuidedReview = vi.fn().mockResolvedValue({} as never);
    const guidedBase = {
      protocol_version: "guided-character-v1",
      session_id: "guided-42",
      world: "Vibrantes",
      phase: "conversation" as const,
      mode: "full" as const,
      depth: "standard" as const,
      revision: 7,
      path: "fields" as const,
      pending_question: null,
      messages: [],
      candidate: {
        accepted_canon: { identidad: { value: { nombre: "Hesia" } } },
        proposals: { oficio: "repara Dvins" },
        unresolved_references: [],
        conflicts: [],
      },
      proposal: null,
      target_preview: "personajes/hesia.md",
      target_level: "2º",
      field_progress: {
        nivel: "2º",
        index: 4,
        total: 21,
        key: "edad",
        label: "Edad",
        hint: "Los años que lleva viva.",
        examples: [],
        optional: false,
        covered: ["nombre", "deseo"],
        skipped: [],
        complete: false,
      },
    };
    useSessionsMock.mockReturnValue(createSessionsState({
      requestGuidedReview,
      activeSession: {
        id: "session-42",
        title: "Create a character",
        messages: [],
        createdAt: 1,
        guided: guidedBase,
      },
    }));

    render(<AIAssistantSidebar mundo="Vibrantes" onGuidedReview={onGuidedReview} />);

    expect(screen.queryByRole("button", { name: "Crear la ficha" })).not.toBeInTheDocument();
    expect(screen.queryByText("personajes/hesia.md")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Revisar y aprobar el diff del personaje" }),
    ).not.toBeInTheDocument();
  });

  it("offers the create card once the questionnaire is complete", () => {
    const onGuidedReview = vi.fn();
    const requestGuidedReview = vi.fn().mockResolvedValue({} as never);
    useSessionsMock.mockReturnValue(createSessionsState({
      requestGuidedReview,
      activeSession: {
        id: "session-42",
        title: "Create a character",
        messages: [],
        createdAt: 1,
        guided: {
          protocol_version: "guided-character-v1",
          session_id: "guided-42",
          world: "Vibrantes",
          phase: "conversation",
          mode: "full",
          depth: "standard",
          revision: 7,
          path: "fields",
          pending_question: null,
          messages: [],
          candidate: {
            accepted_canon: { identidad: { value: { nombre: "Hesia" } } },
            proposals: { oficio: "repara Dvins" },
            unresolved_references: [],
            conflicts: [],
          },
          proposal: null,
          target_preview: "personajes/hesia.md",
          target_level: "2º",
          field_progress: {
            nivel: "2º",
            index: 21,
            total: 21,
            key: null,
            label: null,
            hint: null,
            examples: [],
            optional: false,
            covered: ["nombre", "deseo"],
            skipped: [],
            complete: true,
          },
        },
      },
    }));

    render(<AIAssistantSidebar mundo="Vibrantes" onGuidedReview={onGuidedReview} />);

    expect(screen.getByRole("button", { name: "Crear la ficha" })).toBeInTheDocument();
    expect(screen.getByText("personajes/hesia.md")).toBeInTheDocument();
  });

  it("shows a pending level instead of inventing one", () => {
    const onGuidedReview = vi.fn();
    const requestGuidedReview = vi.fn().mockResolvedValue({} as never);
    useSessionsMock.mockReturnValue(createSessionsState({
      requestGuidedReview,
      activeSession: {
        id: "session-42",
        title: "Create a character",
        messages: [],
        createdAt: 1,
        guided: {
          protocol_version: "guided-character-v1",
          session_id: "guided-42",
          world: "Vibrantes",
          phase: "conversation",
          mode: "full",
          depth: "standard",
          revision: 7,
          pending_question: null,
          messages: [],
          candidate: {
            accepted_canon: { identidad: { value: { nombre: "Ganic" } } },
            proposals: { oficio: "repara Dvins" },
            unresolved_references: [],
            conflicts: [],
          },
          proposal: null,
          target_preview: "personajes/ganic.md",
          target_level: null,
        },
      },
    }));

    render(<AIAssistantSidebar mundo="Vibrantes" onGuidedReview={onGuidedReview} />);

    expect(screen.getByText("Nivel a definir")).toBeInTheDocument();
    expect(screen.queryByText(/Ficha de .* nivel/)).not.toBeInTheDocument();
  });

  it("hides the create card and review action once the author is on the created sheet", () => {
    const onGuidedReview = vi.fn();
    const requestGuidedReview = vi.fn().mockResolvedValue({} as never);
    useSessionsMock.mockReturnValue(createSessionsState({
      requestGuidedReview,
      activeSession: {
        id: "session-42",
        title: "Create a character",
        messages: [],
        createdAt: 1,
        guided: {
          protocol_version: "guided-character-v1",
          session_id: "guided-42",
          world: "Vibrantes",
          phase: "conversation",
          mode: "full",
          depth: "standard",
          revision: 7,
          pending_question: null,
          messages: [],
          candidate: {
            accepted_canon: { identidad: { value: { nombre: "Ganic" } } },
            proposals: { oficio: "repara Dvins" },
            unresolved_references: [],
            conflicts: [],
          },
          proposal: null,
          target_preview: "personajes/ganic.md",
          target_level: "1º",
        },
      },
    }));

    render(
      <AIAssistantSidebar
        mundo="Vibrantes"
        section="personajes"
        filePath="ganic.md"
        onGuidedReview={onGuidedReview}
      />,
    );

    expect(screen.queryByText("Crear la ficha")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Revisar y aprobar el diff del personaje" }),
    ).not.toBeInTheDocument();
  });

  it("does not surface a legacy session-metadata entry as a suggested detail", () => {
    useSessionsMock.mockReturnValue(createSessionsState({
      activeSession: {
        id: "session-42",
        title: "Create a character",
        messages: [],
        createdAt: 1,
        guided: {
          protocol_version: "guided-character-v1",
          session_id: "guided-42",
          world: "Vibrantes",
          phase: "conversation",
          mode: "full",
          depth: "standard",
          revision: 1,
          pending_question: "¿Qué es lo primero que ya tienes?",
          messages: [],
          candidate: { accepted_canon: {}, proposals: {}, unresolved_references: [], conflicts: [] },
          proposal: { key: "intencion", label: "Intencion", value: "crear un personaje nuevo" },
        },
      },
    }));

    render(<AIAssistantSidebar mundo="Vibrantes" />);
    expect(screen.queryByText(/Intencion/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Detalle sugerido/)).not.toBeInTheDocument();
  });

  it("hides the guided review action outside the proposal target section", () => {
    const onGuidedReview = vi.fn();
    useSessionsMock.mockReturnValue(createSessionsState({
      activeSession: {
        id: "session-42",
        title: "Create a character",
        messages: [],
        createdAt: 1,
        guided: {
          protocol_version: "guided-character-v1",
          session_id: "guided-42",
          world: "Vibrantes",
          phase: "conversation",
          mode: "full",
          depth: "standard",
          revision: 1,
          pending_question: "What drives them?",
          messages: [],
          candidate: { accepted_canon: {}, proposals: { desire: "freedom" }, unresolved_references: [], conflicts: [] },
          proposal: null,
          flow: {
            flow_id: "guided-character",
            entity_type: "personaje",
            target_section: "personajes",
            ui_copy_key: "character",
          },
        },
      },
    }));

    render(<AIAssistantSidebar mundo="Vibrantes" section="lore" onGuidedReview={onGuidedReview} />);
    expect(
      screen.queryByRole("button", { name: "Revisar y aprobar el diff del personaje" }),
    ).not.toBeInTheDocument();
  });

  it("hides the previous guided question while the next turn is sending", () => {
    useAppLanguageMock.mockReturnValue(lang("es"));
    useSessionsMock.mockReturnValue(createSessionsState({
      isSending: true,
      activeSession: {
        id: "session-42",
        title: "Create a character",
        messages: [{ role: "user", content: "Estoy en frío" }],
        createdAt: 1,
        guided: {
          protocol_version: "guided-character-v1",
          session_id: "guided-42",
          world: "Vibrantes",
          phase: "conversation",
          mode: "full",
          depth: "standard",
          revision: 3,
          pending_question: "¿Pregunta vieja?",
          messages: [],
          candidate: {
            accepted_canon: {},
            proposals: {},
            unresolved_references: [],
            conflicts: [],
          },
          proposal: null,
        },
      },
    }));

    render(<AIAssistantSidebar mundo="Vibrantes" />);
    expect(screen.queryByText("¿Pregunta vieja?")).not.toBeInTheDocument();
  });

  it("reports the server-owned corrected fields of the last guided turn", () => {
    useAppLanguageMock.mockReturnValue(lang("es"));
    useSessionsMock.mockReturnValue(createSessionsState({
      activeSession: {
        id: "session-42",
        title: "Create a character",
        messages: [{ role: "user", content: "edita eso como fortalezas" }],
        createdAt: 1,
        guided: {
          protocol_version: "guided-character-v1",
          session_id: "guided-42",
          world: "Vibrantes",
          phase: "conversation",
          mode: "full",
          depth: "standard",
          revision: 4,
          path: "fields",
          pending_question: "¿Y sus debilidades?",
          messages: [],
          candidate: {
            accepted_canon: { identidad: { value: { nombre: "Ganic" } } },
            proposals: { fortalezas: "repara Dvins", debilidades: "no confía" },
            unresolved_references: [],
            conflicts: [],
          },
          proposal: null,
          field_progress: {
            nivel: "2º",
            index: 5,
            total: 21,
            key: "debilidades",
            label: "Debilidades",
            hint: null,
            examples: [],
            optional: false,
            covered: ["nombre", "fortalezas"],
            skipped: [],
            complete: false,
          },
          corrected_fields: [
            { key: "fortalezas", label: "Fortalezas" },
          ],
        },
      },
    }));

    render(<AIAssistantSidebar mundo="Vibrantes" />);

    expect(screen.getByText("Ajustado: Fortalezas")).toBeInTheDocument();
  });

  it("joins several corrected field labels in one server-owned line", () => {
    useAppLanguageMock.mockReturnValue(lang("es"));
    useSessionsMock.mockReturnValue(createSessionsState({
      activeSession: {
        id: "session-42",
        title: "Create a character",
        messages: [],
        createdAt: 1,
        guided: {
          protocol_version: "guided-character-v1",
          session_id: "guided-42",
          world: "Vibrantes",
          phase: "conversation",
          mode: "full",
          depth: "standard",
          revision: 4,
          path: "fields",
          pending_question: null,
          messages: [],
          candidate: {
            accepted_canon: {},
            proposals: {},
            unresolved_references: [],
            conflicts: [],
          },
          proposal: null,
          corrected_fields: [
            { key: "fortalezas", label: "Fortalezas" },
            { key: "debilidades", label: "Debilidades" },
          ],
        },
      },
    }));

    render(<AIAssistantSidebar mundo="Vibrantes" />);

    expect(screen.getByText("Ajustado: Fortalezas, Debilidades")).toBeInTheDocument();
  });

  it("localizes the corrected fields line in English", () => {
    useAppLanguageMock.mockReturnValue(lang("en"));
    useSessionsMock.mockReturnValue(createSessionsState({
      activeSession: {
        id: "session-42",
        title: "Create a character",
        messages: [],
        createdAt: 1,
        guided: {
          protocol_version: "guided-character-v1",
          session_id: "guided-42",
          world: "Vibrantes",
          phase: "conversation",
          mode: "full",
          depth: "standard",
          revision: 4,
          path: "fields",
          pending_question: null,
          messages: [],
          candidate: {
            accepted_canon: {},
            proposals: {},
            unresolved_references: [],
            conflicts: [],
          },
          proposal: null,
          corrected_fields: [{ key: "fortalezas", label: "Fortalezas" }],
        },
      },
    }));

    render(<AIAssistantSidebar mundo="Vibrantes" />);

    expect(screen.getByText("Updated: Fortalezas")).toBeInTheDocument();
  });

  it("renders no corrected fields line when the guided session carries none", () => {
    useAppLanguageMock.mockReturnValue(lang("es"));
    useSessionsMock.mockReturnValue(createSessionsState({
      activeSession: {
        id: "session-42",
        title: "Create a character",
        messages: [],
        createdAt: 1,
        guided: {
          protocol_version: "guided-character-v1",
          session_id: "guided-42",
          world: "Vibrantes",
          phase: "conversation",
          mode: "full",
          depth: "standard",
          revision: 4,
          path: "fields",
          pending_question: null,
          messages: [],
          candidate: {
            accepted_canon: {},
            proposals: {},
            unresolved_references: [],
            conflicts: [],
          },
          proposal: null,
        },
      },
    }));

    render(<AIAssistantSidebar mundo="Vibrantes" />);

    expect(screen.queryByText(/^Ajustado:/)).not.toBeInTheDocument();
    expect(screen.queryByText(/^Updated:/)).not.toBeInTheDocument();
  });

  it("renders no corrected fields line when the reported list is empty", () => {
    useAppLanguageMock.mockReturnValue(lang("es"));
    useSessionsMock.mockReturnValue(createSessionsState({
      activeSession: {
        id: "session-42",
        title: "Create a character",
        messages: [],
        createdAt: 1,
        guided: {
          protocol_version: "guided-character-v1",
          session_id: "guided-42",
          world: "Vibrantes",
          phase: "conversation",
          mode: "full",
          depth: "standard",
          revision: 4,
          path: "fields",
          pending_question: null,
          messages: [],
          candidate: {
            accepted_canon: {},
            proposals: {},
            unresolved_references: [],
            conflicts: [],
          },
          proposal: null,
          corrected_fields: [],
        },
      },
    }));

    render(<AIAssistantSidebar mundo="Vibrantes" />);

    expect(screen.queryByText(/^Ajustado:/)).not.toBeInTheDocument();
    expect(screen.queryByText(/^Updated:/)).not.toBeInTheDocument();
  });

  it("hides the corrected fields line while the next turn is sending", () => {
    useAppLanguageMock.mockReturnValue(lang("es"));
    useSessionsMock.mockReturnValue(createSessionsState({
      isSending: true,
      activeSession: {
        id: "session-42",
        title: "Create a character",
        messages: [{ role: "user", content: "y también eso" }],
        createdAt: 1,
        guided: {
          protocol_version: "guided-character-v1",
          session_id: "guided-42",
          world: "Vibrantes",
          phase: "conversation",
          mode: "full",
          depth: "standard",
          revision: 4,
          path: "fields",
          pending_question: null,
          messages: [],
          candidate: {
            accepted_canon: {},
            proposals: {},
            unresolved_references: [],
            conflicts: [],
          },
          proposal: null,
          corrected_fields: [{ key: "fortalezas", label: "Fortalezas" }],
        },
      },
    }));

    render(<AIAssistantSidebar mundo="Vibrantes" />);

    expect(screen.queryByText(/^Ajustado:/)).not.toBeInTheDocument();
  });

  it("localizes the proposal detail actions and review button in the configured language", () => {
    const onGuidedReview = vi.fn();
    useAppLanguageMock.mockReturnValue(lang("es"));
    useSessionsMock.mockReturnValue(createSessionsState({
      activeSession: {
        id: "session-42",
        title: "Create a character",
        messages: [],
        createdAt: 1,
        guided: {
          protocol_version: "guided-character-v1",
          session_id: "guided-42",
          world: "Vibrantes",
          phase: "review",
          mode: "full",
          depth: "standard",
          revision: 1,
          pending_question: null,
          messages: [],
          candidate: { accepted_canon: {}, proposals: {}, unresolved_references: [], conflicts: [] },
          proposal: {
            key: "desire",
            label: "Desire",
            value: "freedom",
            rationale: "A starting point",
          },
          detail_progress: { index: 2, total: 6, slot: "desire", complete: false },
        },
      },
    }));

    render(<AIAssistantSidebar mundo="Vibrantes" onGuidedReview={onGuidedReview} />);
    expect(screen.getByText("Detalle sugerido · 2 de 6")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Rechazar" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Aceptar" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Revisar y aprobar el diff del personaje" })).toBeInTheDocument();
    expect(screen.queryByText("Suggested detail")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Review and approve character diff" })).not.toBeInTheDocument();
  });

  it("keeps English copy for the guided review surface when configured en", () => {
    useAppLanguageMock.mockReturnValue(lang("en"));
    useSessionsMock.mockReturnValue(createSessionsState({
      activeSession: {
        id: "session-42",
        title: "Create a character",
        messages: [],
        createdAt: 1,
        guided: {
          protocol_version: "guided-character-v1",
          session_id: "guided-42",
          world: "Vibrantes",
          phase: "review",
          mode: "full",
          depth: "standard",
          revision: 1,
          pending_question: null,
          messages: [],
          candidate: { accepted_canon: {}, proposals: {}, unresolved_references: [], conflicts: [] },
          proposal: {
            key: "desire",
            label: "Desire",
            value: "freedom",
          },
        },
      },
    }));

    render(<AIAssistantSidebar mundo="Vibrantes" onGuidedReview={vi.fn()} />);
    expect(screen.getByText("Suggested detail")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reject" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Accept" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Review and approve character diff" })).toBeInTheDocument();
  });

  it("renders Spanish confirmation actions and disables competing composer input", async () => {
    const sendMessage = vi.fn();
    useSessionsMock.mockReturnValue(createSessionsState({
      sendMessage,
      isSending: false,
      activeSession: {
        id: "session-42",
        title: "Crear personaje",
        messages: [
          { role: "user", content: "Quiero crear la esposa de Rhyz" },
          { role: "assistant", content: "¿Quieres comenzar?" },
        ],
        createdAt: 1,
        guided: {
          protocol_version: "guided-character-v1",
          session_id: "guided-42",
          world: "Vibrantes",
          phase: "confirmation",
          mode: "full",
          depth: "standard",
          revision: 1,
          pending_question: null,
          messages: [],
          candidate: { accepted_canon: {}, proposals: {}, unresolved_references: [], conflicts: [] },
          proposal: null,
        },
      },
    }));

    render(<AIAssistantSidebar mundo="Vibrantes" />);

    expect(screen.getByRole("region", { name: "Confirmación necesaria" })).toHaveTextContent(
      "no comenzará ninguna propuesta guiada",
    );
    expect(screen.getByRole("button", { name: "Sí, comenzar" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "No, cancelar" })).toBeEnabled();
    expect(
      screen.getByPlaceholderText(tEs("assistant.composer.placeholder")),
    ).toBeDisabled();

    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Sí, comenzar" }));
    await user.click(screen.getByRole("button", { name: "No, cancelar" }));
    expect(sendMessage).toHaveBeenNthCalledWith(1, "sí", {
      displayText: "Sí, comenzar",
    });
    expect(sendMessage).toHaveBeenNthCalledWith(2, "no", {
      displayText: "No, cancelar",
    });
  });

  it("uses Spanish confirmation labels from the configured language, not the prompt", () => {
    useAppLanguageMock.mockReturnValue(lang("es"));
    useSessionsMock.mockReturnValue(createSessionsState({
      activeSession: {
        id: "session-42",
        title: "Create character",
        messages: [
          { role: "user", content: "I want to create Rhyz's wife" },
          { role: "assistant", content: "Would you like to start?" },
        ],
        createdAt: 1,
        guided: {
          protocol_version: "guided-character-v1",
          session_id: "guided-42",
          world: "Vibrantes",
          phase: "confirmation",
          mode: "full",
          depth: "standard",
          revision: 1,
          pending_question: null,
          messages: [],
          candidate: { accepted_canon: {}, proposals: {}, unresolved_references: [], conflicts: [] },
          proposal: null,
        },
      },
    }));

    render(<AIAssistantSidebar mundo="Vibrantes" />);

    expect(screen.getByRole("button", { name: "Sí, comenzar" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "No, cancelar" })).toBeInTheDocument();
    expect(screen.getByText(/no comenzará ninguna propuesta guiada/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Yes, start" })).not.toBeInTheDocument();
  });
});

describe("AIAssistantSidebar null-mundo (global context)", () => {
  beforeEach(() => {
    useSessionsMock.mockReturnValue(
      createSessionsState({
        activeSession: {
          id: "session-42",
          title: "Nueva sesión",
          messages: [],
          createdAt: 1,
        },
      }),
    );
    useAppLanguageMock.mockReturnValue(lang("es"));
  });

  it("renders a world-agnostic context without a mundo prop", () => {
    render(<AIAssistantSidebar />);

    expect(screen.getByText("Banco global de ideas")).toBeInTheDocument();
    expect(screen.getByText(tEs("assistant.empty.globalTitle"))).toBeInTheDocument();
    expect(
      screen.getByRole("button", {
        name: tEs("assistant.suggestion.global.character"),
      }),
    ).toBeInTheDocument();
  });

  it("forwards no world context to the sessions hook", () => {
    render(<AIAssistantSidebar />);

    expect(useSessionsMock).toHaveBeenCalledWith(undefined, undefined, undefined);
  });
});

describe("AIAssistantSidebar semantic decision UX", () => {
  beforeEach(() => {
    useSessionsMock.mockReturnValue(createSessionsState());
    useAppLanguageMock.mockReturnValue(lang("es"));
  });

  it("surfaces a server-owned proposal_ready review as an explicit action", async () => {
    const onGuidedReview = vi.fn();
    const requestGuidedReview = vi.fn();
    const proposal = {
      proposal_id: "guided-proposal-1",
      target: "personajes/rhyz-s-wife.md",
      base_revision: "1",
      proposed_content: "# Rhyz's Wife\n",
      proposed_digest: "abc123",
      rationale: "Review the guided character before creating the file.",
      is_new_file: true,
    };
    useSessionsMock.mockReturnValue(createSessionsState({
      requestGuidedReview,
      activeSession: {
        id: "session-42",
        title: "Semantic proposal",
        messages: [{ role: "user", content: "Propose a character" }],
        createdAt: 1,
        pendingReview: proposal,
      },
    }));

    const user = userEvent.setup();
    render(<AIAssistantSidebar mundo="Vibrantes" onGuidedReview={onGuidedReview} />);

    const action = screen.getByRole("button", { name: "Revisar y aprobar el diff del personaje" });
    await user.click(action);

    expect(onGuidedReview).toHaveBeenCalledWith(proposal);
    expect(requestGuidedReview).not.toHaveBeenCalled();
  });

  it("renders a blocked-safe message without inferring permission", () => {
    useSessionsMock.mockReturnValue(createSessionsState({
      activeSession: {
        id: "session-42",
        title: "Blocked",
        messages: [
          { role: "user", content: "Vuelca esto al canon" },
          { role: "assistant", content: "I cannot safely act on this request right now. No canon, proposal, or write was made." },
        ],
        createdAt: 1,
      },
    }));

    render(<AIAssistantSidebar mundo="Vibrantes" onGuidedReview={vi.fn()} />);

    expect(screen.getByText(/cannot safely act on this request/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Revisar y aprobar el diff del personaje" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Sí, comenzar" })).not.toBeInTheDocument();
  });

  it("renders a localized fail-closed alert without provider terms", () => {
    useSessionsMock.mockReturnValue(createSessionsState({
      activity: {
        accepted: true,
        items: [],
        status: "complete",
        warning: null,
        availability: "unavailable",
        blocked: true,
      },
    }));

    render(<AIAssistantSidebar mundo="Vibrantes" onGuidedReview={vi.fn()} />);

    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent(
      "El Asistente IA no pudo completar la solicitud en este momento. No se realizó ninguna acción ni escritura.",
    );
    expect(screen.queryByText(/hermes|provider|gateway|http|timeout|quota|credential|model|internal/i)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Revisar y aprobar el diff del personaje" })).not.toBeInTheDocument();
  });

  it("renders the specific failure copy with a retry action", async () => {
    const retryLastTurn = vi.fn(async () => {});
    useSessionsMock.mockReturnValue(createSessionsState({
      activity: {
        accepted: true,
        items: [],
        status: "complete",
        warning: null,
        availability: "unavailable",
        blocked: true,
        blockedText: "El servicio de IA del asistente tardó demasiado en responder. No se realizó ninguna acción ni escritura. Inténtalo de nuevo.",
        retryPrompt: "sigo con la historia",
      },
      retryLastTurn,
    }));
    const user = userEvent.setup();

    render(<AIAssistantSidebar mundo="Vibrantes" onGuidedReview={vi.fn()} />);

    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent(
      "El servicio de IA del asistente tardó demasiado en responder. No se realizó ninguna acción ni escritura. Inténtalo de nuevo.",
    );
    await user.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(retryLastTurn).toHaveBeenCalledTimes(1);
  });

  it("hides the fail-closed alert while the assistant is sending", () => {
    useSessionsMock.mockReturnValue(createSessionsState({
      isSending: true,
      activity: {
        accepted: true,
        items: [],
        status: "running",
        warning: null,
        availability: "unknown",
        blocked: true,
      },
    }));

    render(<AIAssistantSidebar mundo="Vibrantes" />);

    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("shows a live elapsed timer beside the processing spinner", async () => {
    vi.useFakeTimers();
    try {
      useSessionsMock.mockReturnValue(createSessionsState({ isSending: true }));

      render(<AIAssistantSidebar mundo="Vibrantes" />);
      await act(async () => {});

      expect(screen.getByRole("timer")).toHaveTextContent("0:00");

      act(() => {
        vi.advanceTimersByTime(3000);
      });
      expect(screen.getByRole("timer")).toHaveTextContent("0:03");

      act(() => {
        vi.advanceTimersByTime(62000);
      });
      expect(screen.getByRole("timer")).toHaveTextContent("1:05");
    } finally {
      vi.useRealTimers();
    }
  });

  it("hides the elapsed timer when the turn finishes", () => {
    useSessionsMock.mockReturnValue(createSessionsState({ isSending: true }));
    const { rerender } = render(<AIAssistantSidebar mundo="Vibrantes" />);
    expect(screen.getByRole("timer")).toBeInTheDocument();

    useSessionsMock.mockReturnValue(createSessionsState({ isSending: false }));
    rerender(<AIAssistantSidebar mundo="Vibrantes" />);

    expect(screen.queryByRole("timer")).not.toBeInTheDocument();
  });
});

describe("AIAssistantSidebar new conversation", () => {
  beforeEach(() => {
    useAppLanguageMock.mockReturnValue(lang("es"));
  });

  it("creates a new session from the chat header button", async () => {
    const createSession = vi.fn();
    useSessionsMock.mockReturnValue(createSessionsState({ createSession }));
    const user = userEvent.setup();

    render(<AIAssistantSidebar mundo="Vibrantes" />);

    await user.click(screen.getByRole("button", { name: "Nueva conversación" }));

    expect(createSession).toHaveBeenCalledTimes(1);
  });

  it("is disabled while a guided confirmation is pending", () => {
    const guided = {
      protocol_version: "1",
      session_id: "g-1",
      world: "Vibrantes",
      phase: "confirmation",
      mode: "full",
      depth: "standard",
      revision: 1,
      pending_question: null,
      messages: [],
      candidate: { proposals: {}, accepted_canon: {} },
      proposal: null,
    } as unknown as GuidedCharacterSession;

    useSessionsMock.mockReturnValue(createSessionsState({
      activeSession: {
        id: "session-42",
        title: "Nueva sesión",
        messages: [],
        createdAt: 1,
        guided,
      },
    }));

    render(<AIAssistantSidebar mundo="Vibrantes" />);

    expect(
      screen.getByRole("button", { name: "Nueva conversación" }),
    ).toBeDisabled();
  });
});

describe("AIAssistantSidebar guided consent suggestion", () => {
  beforeEach(() => {
    useAppLanguageMock.mockReturnValue(lang("es"));
  });

  it("renders the in-chat consent card with the composer enabled", () => {
    useSessionsMock.mockReturnValue(createSessionsState({
      activeSession: {
        id: "session-42",
        title: "Crear personaje",
        messages: [{ role: "user", content: "Quiero crear un personaje" }],
        createdAt: 1,
        consentToken: "ct-1",
      },
    }));

    render(<AIAssistantSidebar mundo="Vibrantes" />);

    expect(screen.getByText(tEs("assistant.consent.body"))).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sí, empecemos" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Seguir charlando" })).toBeEnabled();
    // The suggestion creates no guided session: the composer stays enabled.
    expect(
      screen.getByPlaceholderText(tEs("assistant.composer.placeholder")),
    ).toBeEnabled();
  });

  it("wires accept and decline through the sessions hook", async () => {
    const resolveGuidedConsent = vi.fn();
    useSessionsMock.mockReturnValue(createSessionsState({
      resolveGuidedConsent,
      activeSession: {
        id: "session-42",
        title: "Crear personaje",
        messages: [{ role: "user", content: "Quiero crear un personaje" }],
        createdAt: 1,
        consentToken: "ct-1",
      },
    }));

    const user = userEvent.setup();
    render(<AIAssistantSidebar mundo="Vibrantes" />);

    await user.click(screen.getByRole("button", { name: "Sí, empecemos" }));
    expect(resolveGuidedConsent).toHaveBeenCalledWith(true, {
      skill_id: "factory",
    }, "explore");
    await user.click(screen.getByRole("button", { name: "Seguir charlando" }));
    expect(resolveGuidedConsent).toHaveBeenCalledWith(false);
  });

  it("lets the author choose the field-by-field path on the consent card", async () => {
    const resolveGuidedConsent = vi.fn();
    useSessionsMock.mockReturnValue(createSessionsState({
      resolveGuidedConsent,
      activeSession: {
        id: "session-42",
        title: "Crear personaje",
        messages: [{ role: "user", content: "Quiero crear un personaje" }],
        createdAt: 1,
        consentToken: "ct-1",
      },
    }));

    const user = userEvent.setup();
    render(<AIAssistantSidebar mundo="Vibrantes" />);

    await user.click(
      screen.getByRole("radio", { name: "Completar la ficha paso a paso" }),
    );
    await user.click(screen.getByRole("button", { name: "Sí, empecemos" }));
    expect(resolveGuidedConsent).toHaveBeenCalledWith(
      true,
      { skill_id: "factory" },
      "fields",
    );
  });

  it("shows the questionnaire progress and skips the current field", async () => {
    const sendMessage = vi.fn();
    useSessionsMock.mockReturnValue(createSessionsState({
      sendMessage,
      activeSession: {
        id: "session-42",
        title: "Crear personaje",
        messages: [],
        createdAt: 1,
        guided: {
          protocol_version: "guided-character-v1",
          session_id: "guided-42",
          world: "Vibrantes",
          phase: "conversation",
          mode: "full",
          depth: "standard",
          revision: 3,
          pending_question: null,
          messages: [],
          candidate: {
            accepted_canon: { identidad: { value: { nombre: "Ganic" } } },
            proposals: {},
            unresolved_references: [],
            conflicts: [],
          },
          proposal: null,
          path: "fields",
          field_progress: {
            nivel: "1º",
            index: 2,
            total: 30,
            key: "apodo",
            label: "Apodo",
            hint: "Un sobrenombre que diga algo de cómo lo ve el mundo.",
            examples: [],
            optional: false,
            covered: ["nombre"],
            skipped: [],
            complete: false,
          },
        },
      },
    }));

    const user = userEvent.setup();
    render(<AIAssistantSidebar mundo="Vibrantes" />);

    expect(screen.getByText("Campo 2 de 30")).toBeInTheDocument();
    expect(screen.getByText("Apodo")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Saltar campo" }));
    expect(sendMessage).toHaveBeenCalledWith("Saltar este campo", {
      displayText: "Saltar campo",
    });
  });

  it("preselects the published foundational character method and hides the factory option (S6)", async () => {
    const resolveGuidedConsent = vi.fn();
    getGuidedMethodsMock.mockResolvedValueOnce({
      methods: [
        {
          skill_id: "narrative-character-creation",
          version: "1.3",
          name: "Creación de Personajes",
        },
      ],
      default: { skill_id: "narrative-character-creation", version: "1.3" },
      flow: "guided-character",
    });
    useSessionsMock.mockReturnValue(createSessionsState({
      resolveGuidedConsent,
      activeSession: {
        id: "session-42",
        title: "Crear personaje",
        messages: [{ role: "user", content: "Quiero crear un personaje" }],
        createdAt: 1,
        consentToken: "ct-char",
      },
    }));

    const user = userEvent.setup();
    render(<AIAssistantSidebar mundo="Vibrantes" />);

    const select = await screen.findByRole("combobox", {
      name: "Método de esta sesión",
    });
    expect(select).toHaveValue("narrative-character-creation");
    expect(
      screen.queryByRole("option", { name: /Predeterminado/ }),
    ).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Sí, empecemos" }));
    expect(resolveGuidedConsent).toHaveBeenCalledWith(true, {
      skill_id: "narrative-character-creation",
      version: "1.3",
    }, "explore");
  });

  it("renders flow-specific copy and methods for a declared flow (S3)", async () => {
    const resolveGuidedConsent = vi.fn();
    getGuidedMethodsMock.mockResolvedValueOnce({
      methods: [
        {
          skill_id: "narrative-system-creation",
          version: "1.1",
          name: "Creación de Sistemas",
        },
      ],
      default: { skill_id: "narrative-system-creation", version: "1.1" },
      flow: "guided-system",
    });
    useSessionsMock.mockReturnValue(createSessionsState({
      resolveGuidedConsent,
      activeSession: {
        id: "session-42",
        title: "Crear sistema",
        messages: [{ role: "user", content: "Quiero crear un sistema" }],
        createdAt: 1,
        consentToken: "ct-sys",
        consentFlow: {
          flow_id: "guided-system",
          entity_type: "sistema",
          target_section: "lore",
          ui_copy_key: "system",
        },
      },
    }));

    const user = userEvent.setup();
    render(<AIAssistantSidebar mundo="Vibrantes" />);

    expect(
      await screen.findByText(tEs("assistant.consent.body.system")),
    ).toBeInTheDocument();
    const select = await screen.findByRole("combobox", {
      name: "Método de esta sesión",
    });
    expect(select).toHaveValue("narrative-system-creation");
    // A declared flow has no builtin factory contract.
    expect(
      screen.queryByRole("option", { name: /De fábrica/ }),
    ).not.toBeInTheDocument();
    expect(getGuidedMethodsMock).toHaveBeenLastCalledWith(
      "Vibrantes", "guided-system",
    );

    await user.click(screen.getByRole("button", { name: "Sí, empecemos" }));
    expect(resolveGuidedConsent).toHaveBeenCalledWith(true, {
      skill_id: "narrative-system-creation",
      version: "1.1",
    }, "explore");
  });

  it("renders chronology copy and methods for the chronology flow (S3)", async () => {
    const resolveGuidedConsent = vi.fn();
    getGuidedMethodsMock.mockResolvedValueOnce({
      methods: [
        {
          skill_id: "narrative-chronology-creation",
          version: "1.1",
          name: "Creación de Cronologías",
        },
      ],
      default: { skill_id: "narrative-chronology-creation", version: "1.1" },
      flow: "guided-chronology",
    });
    useSessionsMock.mockReturnValue(createSessionsState({
      resolveGuidedConsent,
      activeSession: {
        id: "session-42",
        title: "Crear cronología",
        messages: [{ role: "user", content: "Quiero crear una cronología" }],
        createdAt: 1,
        consentToken: "ct-chron",
        consentFlow: {
          flow_id: "guided-chronology",
          entity_type: "cronologia",
          target_section: "lore",
          ui_copy_key: "chronology",
        },
      },
    }));

    const user = userEvent.setup();
    render(<AIAssistantSidebar mundo="Vibrantes" />);

    expect(
      await screen.findByText(tEs("assistant.consent.body.chronology")),
    ).toBeInTheDocument();
    const select = await screen.findByRole("combobox", {
      name: "Método de esta sesión",
    });
    expect(select).toHaveValue("narrative-chronology-creation");
    expect(
      screen.queryByRole("option", { name: /De fábrica/ }),
    ).not.toBeInTheDocument();
    expect(getGuidedMethodsMock).toHaveBeenLastCalledWith(
      "Vibrantes", "guided-chronology",
    );

    await user.click(screen.getByRole("button", { name: "Sí, empecemos" }));
    expect(resolveGuidedConsent).toHaveBeenCalledWith(true, {
      skill_id: "narrative-chronology-creation",
      version: "1.1",
    }, "explore");
  });

  it("renders entity copy and methods for the entity flow (S3)", async () => {
    const resolveGuidedConsent = vi.fn();
    getGuidedMethodsMock.mockResolvedValueOnce({
      methods: [
        {
          skill_id: "narrative-entity-creation",
          version: "1.0",
          name: "Creación de Entidades",
        },
      ],
      default: { skill_id: "narrative-entity-creation", version: "1.0" },
      flow: "guided-entity",
    });
    useSessionsMock.mockReturnValue(createSessionsState({
      resolveGuidedConsent,
      activeSession: {
        id: "session-entity",
        title: "Crear entidad",
        messages: [{ role: "user", content: "Quiero crear un lugar" }],
        createdAt: 1,
        consentToken: "ct-entity",
        consentFlow: {
          flow_id: "guided-entity",
          entity_type: "entidad",
          target_section: "lore",
          ui_copy_key: "entity",
        },
      },
    }));

    const user = userEvent.setup();
    render(<AIAssistantSidebar mundo="Vibrantes" />);

    expect(
      await screen.findByText(tEs("assistant.consent.body.entity")),
    ).toBeInTheDocument();
    const select = await screen.findByRole("combobox", {
      name: "Método de esta sesión",
    });
    expect(select).toHaveValue("narrative-entity-creation");
    expect(
      screen.queryByRole("option", { name: /De fábrica/ }),
    ).not.toBeInTheDocument();
    expect(getGuidedMethodsMock).toHaveBeenLastCalledWith(
      "Vibrantes", "guided-entity",
    );

    await user.click(screen.getByRole("button", { name: "Sí, empecemos" }));
    expect(resolveGuidedConsent).toHaveBeenCalledWith(true, {
      skill_id: "narrative-entity-creation",
      version: "1.0",
    }, "explore");
  });

  it("sends the method chosen on the consent card (S6)", async () => {
    const resolveGuidedConsent = vi.fn();
    getGuidedMethodsMock.mockResolvedValueOnce({
      methods: [
        {
          skill_id: "narrative-character-creation",
          version: "1.2",
          name: "Creación de Personajes",
        },
      ],
      default: null,
    });
    useSessionsMock.mockReturnValue(createSessionsState({
      resolveGuidedConsent,
      activeSession: {
        id: "session-42",
        title: "Crear personaje",
        messages: [{ role: "user", content: "Quiero crear un personaje" }],
        createdAt: 1,
        consentToken: "ct-1",
      },
    }));

    const user = userEvent.setup();
    render(<AIAssistantSidebar mundo="Vibrantes" />);

    const select = await screen.findByRole("combobox", {
      name: "Método de esta sesión",
    });
    await user.selectOptions(select, "narrative-character-creation");
    await user.click(screen.getByRole("button", { name: "Sí, empecemos" }));

    expect(resolveGuidedConsent).toHaveBeenCalledWith(true, {
      skill_id: "narrative-character-creation",
      version: "1.2",
    }, "explore");
  });

  it("shows the pinned method while a guided session runs (S1)", () => {
    useSessionsMock.mockReturnValue(createSessionsState({
      activeSession: {
        id: "session-42",
        title: "Crear personaje",
        createdAt: 1,
        messages: [{ role: "user", content: "Quiero crear un personaje" }],
        guided: {
          protocol_version: "guided-character-v1",
          session_id: "guided-42",
          world: "Vibrantes",
          phase: "confirmation",
          mode: "full",
          depth: "standard",
          revision: 1,
          pending_question: "Continue?",
          messages: [],
          candidate: {
            accepted_canon: {},
            proposals: {},
            unresolved_references: [],
            conflicts: [],
          },
          proposal: null,
          methodology: {
            skill_id: "narrative-character-creation",
            skill_version: "1.2",
            flow_type: "guided-character",
            factory: false,
          },
        },
      },
    }));

    render(<AIAssistantSidebar mundo="Vibrantes" />);
    // S6: the pinned version is visible, so activating a newer methodology is
    // distinguishable from "nothing happened".
    expect(
      screen.getByText("Método: narrative-character-creation v1.2"),
    ).toBeInTheDocument();
  });

  it("does not render the six-slot progress on the fields path (S5)", () => {
    useSessionsMock.mockReturnValue(createSessionsState({
      activeSession: {
        id: "session-42",
        title: "Crear personaje",
        createdAt: 1,
        messages: [],
        guided: {
          protocol_version: "guided-character-v1",
          session_id: "guided-42",
          world: "Vibrantes",
          phase: "review",
          mode: "full",
          depth: "standard",
          revision: 1,
          pending_question: null,
          messages: [],
          candidate: { accepted_canon: {}, proposals: {}, unresolved_references: [], conflicts: [] },
          proposal: { key: "desire", label: "Desire", value: "freedom" },
          detail_progress: { index: 2, total: 6, slot: "desire", complete: false },
          path: "fields",
        },
      },
    }));

    render(<AIAssistantSidebar mundo="Vibrantes" />);
    expect(screen.queryByText(/Detalle sugerido · 2 de 6/)).not.toBeInTheDocument();
    expect(screen.getByText("Detalle sugerido")).toBeInTheDocument();
  });

  it("shows the factory method while a factory guided session runs (S1)", () => {
    useSessionsMock.mockReturnValue(createSessionsState({
      activeSession: {
        id: "session-42",
        title: "Crear personaje",
        createdAt: 1,
        messages: [{ role: "user", content: "Quiero crear un personaje" }],
        guided: {
          protocol_version: "guided-character-v1",
          session_id: "guided-42",
          world: "Vibrantes",
          phase: "conversation",
          mode: "full",
          depth: "standard",
          revision: 1,
          pending_question: null,
          messages: [],
          candidate: {
            accepted_canon: {},
            proposals: {},
            unresolved_references: [],
            conflicts: [],
          },
          proposal: null,
          methodology: {
            skill_id: "guided-character-v1",
            skill_version: "builtin",
            flow_type: "guided-character",
            factory: true,
          },
        },
      },
    }));

    render(<AIAssistantSidebar mundo="Vibrantes" />);
    expect(
      screen.getByText("Método: Predeterminado (Creación de Personajes)"),
    ).toBeInTheDocument();
  });

  it("renders no consent card without a pending token", () => {
    useSessionsMock.mockReturnValue(createSessionsState());

    render(<AIAssistantSidebar mundo="Vibrantes" />);

    expect(screen.queryByRole("button", { name: "Sí, empecemos" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Seguir charlando" })).not.toBeInTheDocument();
  });
});

describe("AIAssistantSidebar malformed guided session", () => {
  beforeEach(() => {
    useAppLanguageMock.mockReturnValue(lang("es"));
  });

  it("renders the normal chat UI when guided lacks candidate", () => {
    const malformedGuided = {
      protocol_version: "guided-character-v1",
      session_id: "guided-42",
      world: "Vibrantes",
      phase: "conversation",
      mode: "full",
      depth: "standard",
      revision: 1,
      pending_question: null,
      messages: [],
      proposal: null,
    } as unknown as GuidedCharacterSession;

    useSessionsMock.mockReturnValue(createSessionsState({
      activeSession: {
        id: "session-42",
        title: "Create a character",
        messages: [
          { role: "user", content: "Quiero crear un personaje" },
          { role: "assistant", content: "I found an opportunity to clarify it." },
        ],
        createdAt: 1,
        guided: malformedGuided,
      },
    }));

    expect(() =>
      render(<AIAssistantSidebar mundo="Vibrantes" onGuidedReview={vi.fn()} />),
    ).not.toThrow();

    // The malformed handle is ignored: the normal chat surface still renders.
    expect(screen.getByText("I found an opportunity to clarify it.")).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Revisar y aprobar el diff del personaje" }),
    ).not.toBeInTheDocument();
  });
});

describe("AIAssistantSidebar document attachments", () => {
  const attachment = {
    id: "att-1",
    name: "Personaje.docx",
    kind: "docx" as const,
    chars: 1200,
    truncated: false,
  };

  beforeEach(() => {
    useAppLanguageMock.mockReturnValue(lang("es"));
  });

  it("renders the attach action and uploads the chosen file", async () => {
    const attachDocument = vi.fn(async () => {});
    useSessionsMock.mockReturnValue(createSessionsState({ attachDocument }));
    const user = userEvent.setup();
    const { container } = render(<AIAssistantSidebar mundo="Vibrantes" />);

    expect(
      screen.getByRole("button", { name: tEs("assistant.attach.aria") }),
    ).toBeInTheDocument();

    const input = container.querySelector(
      'input[type="file"]',
    ) as HTMLInputElement;
    expect(input.accept).toBe(".docx,.pdf,.png,.jpg,.jpeg,.webp,.gif");
    const file = new File(["contenido"], "Personaje.docx");
    await user.upload(input, file);

    expect(attachDocument).toHaveBeenCalledWith(file);
  });

  it("shows one chip per attachment and removes it", async () => {
    const removeAttachment = vi.fn();
    useSessionsMock.mockReturnValue(
      createSessionsState({
        removeAttachment,
        activeSession: {
          id: "session-42",
          title: "Revise the opening",
          messages: [],
          createdAt: 1,
          attachments: [attachment],
        },
      }),
    );
    const user = userEvent.setup();
    render(<AIAssistantSidebar mundo="Vibrantes" />);

    expect(
      screen.getByRole("list", { name: tEs("assistant.attach.list.aria") }),
    ).toHaveTextContent("Personaje.docx");

    await user.click(
      screen.getByRole("button", {
        name: tEs("assistant.attach.remove.aria", { name: "Personaje.docx" }),
      }),
    );
    expect(removeAttachment).toHaveBeenCalledWith("att-1");
  });

  it("sends the default summary prompt when only an attachment is present", async () => {
    const sendMessage = vi.fn();
    useSessionsMock.mockReturnValue(
      createSessionsState({
        sendMessage,
        activeSession: {
          id: "session-42",
          title: "Revise the opening",
          messages: [],
          createdAt: 1,
          attachments: [attachment],
        },
      }),
    );
    const user = userEvent.setup();
    render(<AIAssistantSidebar mundo="Vibrantes" />);

    const send = screen.getByRole("button", { name: tEs("assistant.send.aria") });
    expect(send).toBeEnabled();
    await user.click(send);

    expect(sendMessage).toHaveBeenCalledWith(tEs("assistant.attach.defaultPrompt"));
  });

  it("keeps the send action disabled with neither text nor attachments", () => {
    useSessionsMock.mockReturnValue(createSessionsState());
    render(<AIAssistantSidebar mundo="Vibrantes" />);
    expect(
      screen.getByRole("button", { name: tEs("assistant.send.aria") }),
    ).toBeDisabled();
  });

  it("disables the attach action while a turn is in flight", () => {
    useSessionsMock.mockReturnValue(createSessionsState({ isSending: true }));
    render(<AIAssistantSidebar mundo="Vibrantes" />);
    expect(
      screen.getByRole("button", { name: tEs("assistant.attach.aria") }),
    ).toBeDisabled();
  });
});

describe("AIAssistantSidebar cancel in-flight turn", () => {
  beforeEach(() => {
    useAppLanguageMock.mockReturnValue(lang("es"));
  });

  it("swaps the send action for a stop action while a turn is in flight", async () => {
    const cancelSend = vi.fn();
    useSessionsMock.mockReturnValue(
      createSessionsState({ isSending: true, cancelSend }),
    );
    const user = userEvent.setup();
    render(<AIAssistantSidebar mundo="Vibrantes" />);

    expect(
      screen.queryByRole("button", { name: tEs("assistant.send.aria") }),
    ).not.toBeInTheDocument();

    await user.click(
      screen.getByRole("button", { name: tEs("assistant.stop.aria") }),
    );

    expect(cancelSend).toHaveBeenCalledTimes(1);
  });

  it("offers the send action again once the turn finishes", () => {
    useSessionsMock.mockReturnValue(createSessionsState({ isSending: false }));
    render(<AIAssistantSidebar mundo="Vibrantes" />);

    expect(
      screen.getByRole("button", { name: tEs("assistant.send.aria") }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: tEs("assistant.stop.aria") }),
    ).not.toBeInTheDocument();
  });
});

describe("AIAssistantSidebar sent attachments", () => {
  const attachment = {
    id: "att-1",
    name: "meme.png",
    kind: "image" as const,
    chars: 1242,
    truncated: false,
  };

  beforeEach(() => {
    useAppLanguageMock.mockReturnValue(lang("es"));
  });

  it("shows the sent attachment inside the message, not only in the tray", () => {
    useSessionsMock.mockReturnValue(
      createSessionsState({
        activeSession: {
          id: "session-42",
          title: "Revise the opening",
          createdAt: 1,
          messages: [
            { role: "user", content: "me puedes describir esta imagen?", attachments: [attachment] },
            { role: "assistant", content: "Es un meme con Bob Esponja." },
          ],
        },
      }),
    );
    render(<AIAssistantSidebar mundo="Vibrantes" />);

    const sent = screen.getByRole("list", {
      name: tEs("assistant.attach.sent.aria"),
    });
    expect(sent).toHaveTextContent("meme.png");
    // The attachment was sent once: nothing stays queued in the composer.
    expect(
      screen.queryByRole("list", { name: tEs("assistant.attach.list.aria") }),
    ).not.toBeInTheDocument();
  });

  it("keeps the full chip in the composer for an attachment not sent yet", () => {
    useSessionsMock.mockReturnValue(
      createSessionsState({
        activeSession: {
          id: "session-42",
          title: "Revise the opening",
          createdAt: 1,
          attachments: [attachment],
          messages: [{ role: "user", content: "hola" }],
        },
      }),
    );
    render(<AIAssistantSidebar mundo="Vibrantes" />);

    expect(
      screen.getByRole("list", { name: tEs("assistant.attach.list.aria") }),
    ).toHaveTextContent("meme.png");
    expect(
      screen.queryByRole("list", { name: tEs("assistant.attach.sent.aria") }),
    ).not.toBeInTheDocument();
  });
});

describe("AIAssistantSidebar attachment chip", () => {
  it("shows the extracted character count next to the name", () => {
    useAppLanguageMock.mockReturnValue(lang("es"));
    useSessionsMock.mockReturnValue(
      createSessionsState({
        activeSession: {
          id: "session-42",
          title: "Revise the opening",
          messages: [],
          createdAt: 1,
          attachments: [
            {
              id: "att-1",
              name: "Personaje.docx",
              kind: "docx",
              chars: 1200,
              truncated: false,
            },
          ],
        },
      }),
    );
    render(<AIAssistantSidebar mundo="Vibrantes" />);

    const list = screen.getByRole("list", {
      name: tEs("assistant.attach.list.aria"),
    });
    expect(list).toHaveTextContent("Personaje.docx");
    expect(list).toHaveTextContent("1200");
  });
});

describe("AIAssistantSidebar image attachments", () => {
  const image = {
    id: "img-1",
    name: "faro.png",
    kind: "image" as const,
    chars: 240,
    truncated: false,
  };

  beforeEach(() => {
    useAppLanguageMock.mockReturnValue(lang("es"));
  });

  it("accepts images in the attach action", () => {
    useSessionsMock.mockReturnValue(createSessionsState());
    const { container } = render(<AIAssistantSidebar mundo="Vibrantes" />);
    const input = container.querySelector(
      'input[type="file"]',
    ) as HTMLInputElement;
    expect(input.accept).toBe(".docx,.pdf,.png,.jpg,.jpeg,.webp,.gif");
  });

  it("sends the image question when only an image is attached", async () => {
    const sendMessage = vi.fn();
    useSessionsMock.mockReturnValue(
      createSessionsState({
        sendMessage,
        activeSession: {
          id: "session-42",
          title: "Look",
          messages: [],
          createdAt: 1,
          attachments: [image],
        },
      }),
    );
    const user = userEvent.setup();
    render(<AIAssistantSidebar mundo="Vibrantes" />);

    await user.click(
      screen.getByRole("button", { name: tEs("assistant.send.aria") }),
    );

    expect(sendMessage).toHaveBeenCalledWith(
      tEs("assistant.attach.defaultPromptImage"),
    );
  });

  it("keeps the document summary prompt when a document is also attached", async () => {
    const sendMessage = vi.fn();
    useSessionsMock.mockReturnValue(
      createSessionsState({
        sendMessage,
        activeSession: {
          id: "session-42",
          title: "Mixed",
          messages: [],
          createdAt: 1,
          attachments: [
            image,
            {
              id: "doc-1",
              name: "Personaje.docx",
              kind: "docx",
              chars: 1200,
              truncated: false,
            },
          ],
        },
      }),
    );
    const user = userEvent.setup();
    render(<AIAssistantSidebar mundo="Vibrantes" />);

    await user.click(
      screen.getByRole("button", { name: tEs("assistant.send.aria") }),
    );

    expect(sendMessage).toHaveBeenCalledWith(tEs("assistant.attach.defaultPrompt"));
  });
});

describe("AIAssistantSidebar attachment previews", () => {
  beforeEach(() => {
    useAppLanguageMock.mockReturnValue(lang("es"));
  });

  const baseSession = {
    id: "session-42",
    title: "Preview",
    messages: [],
    createdAt: 1,
  };

  it("renders the thumbnail image for an image attachment", () => {
    useSessionsMock.mockReturnValue(
      createSessionsState({
        activeSession: {
          ...baseSession,
          attachments: [
            {
              id: "img-1",
              name: "faro.png",
              kind: "image",
              chars: 240,
              truncated: false,
            },
          ],
        },
      }),
    );
    const { container } = render(<AIAssistantSidebar mundo="Vibrantes" />);
    const image = container.querySelector('img[src*="/thumbnail"]') as HTMLImageElement;
    expect(image).not.toBeNull();
    expect(image.getAttribute("src")).toBe(
      "/api/Vibrantes/ai/attachments/img-1/thumbnail",
    );
  });

  it("renders the type badge for a document attachment", () => {
    useSessionsMock.mockReturnValue(
      createSessionsState({
        activeSession: {
          ...baseSession,
          attachments: [
            {
              id: "doc-1",
              name: "Personaje.docx",
              kind: "docx",
              chars: 1200,
              truncated: false,
            },
          ],
        },
      }),
    );
    render(<AIAssistantSidebar mundo="Vibrantes" />);
    const list = screen.getByRole("list", {
      name: tEs("assistant.attach.list.aria"),
    });
    expect(list).toHaveTextContent("docx");
    expect(list.querySelector("img")).toBeNull();
  });

  it("uses the global context for thumbnails without a world", () => {
    useSessionsMock.mockReturnValue(
      createSessionsState({
        activeSession: {
          ...baseSession,
          attachments: [
            {
              id: "img-2",
              name: "idea.png",
              kind: "image",
              chars: 90,
              truncated: false,
            },
          ],
        },
      }),
    );
    const { container } = render(<AIAssistantSidebar />);
    const image = container.querySelector('img[src*="/thumbnail"]') as HTMLImageElement;
    expect(image.getAttribute("src")).toBe(
      "/api/ideas-global/ai/attachments/img-2/thumbnail",
    );
  });
});


describe("AIAssistantSidebar attachment progress", () => {
  beforeEach(() => {
    useAppLanguageMock.mockReturnValue(lang("es"));
  });

  it("names the accepted file types on the attach button", () => {
    useSessionsMock.mockReturnValue(createSessionsState());
    render(<AIAssistantSidebar mundo="Vibrantes" />);

    const button = screen.getByRole("button", { name: tEs("assistant.attach.aria") });
    const hint = button.getAttribute("title") ?? "";
    for (const extension of [".docx", ".pdf", ".png", ".jpg", ".jpeg", ".webp", ".gif"]) {
      expect(hint).toContain(extension);
    }
  });

  it("shows an indeterminate progress chip while an image is analyzed", () => {
    useSessionsMock.mockReturnValue(
      createSessionsState({ attaching: { name: "faro.png", kind: "image" } }),
    );
    render(<AIAssistantSidebar mundo="Vibrantes" />);

    const status = screen.getByRole("status");
    expect(status).toHaveTextContent("faro.png");
    expect(status).toHaveTextContent(tEs("assistant.attach.analyzingImage"));
    expect(
      screen.getByRole("button", { name: tEs("assistant.attach.aria") }),
    ).toBeDisabled();
  });

  it("shows the extraction copy for a document", () => {
    useSessionsMock.mockReturnValue(
      createSessionsState({ attaching: { name: "Personaje.docx", kind: "document" } }),
    );
    render(<AIAssistantSidebar mundo="Vibrantes" />);

    expect(screen.getByRole("status")).toHaveTextContent(
      tEs("assistant.attach.extracting"),
    );
  });

  it("blocks sending while a file is still processing", () => {
    useSessionsMock.mockReturnValue(
      createSessionsState({
        attaching: { name: "faro.png", kind: "image" },
        activeSession: {
          id: "session-42",
          title: "Busy",
          messages: [],
          createdAt: 1,
          attachments: [
            {
              id: "att-1",
              name: "Personaje.docx",
              kind: "docx",
              chars: 10,
              truncated: false,
            },
          ],
        },
      }),
    );
    render(<AIAssistantSidebar mundo="Vibrantes" />);

    expect(
      screen.getByRole("button", { name: tEs("assistant.send.aria") }),
    ).toBeDisabled();
  });
});

describe("AIAssistantSidebar assistant health", () => {
  const healthy = {
    provider: "custom",
    base_url: "http://127.0.0.1:8642/v1",
    model: "deepseek-v4.1-flash",
    model_metadata: {
      id: "deepseek-v4.1-flash",
      label: "DeepSeek",
      capability: "text-only" as const,
      pricing: null,
    },
    key_configured: true,
    models: [],
    active_profile: "default",
    revision: 1,
    runtime_state: "active" as const,
    gateway_running: true,
  };

  beforeEach(() => {
    useSessionsMock.mockReturnValue(createSessionsState());
    useAppLanguageMock.mockReturnValue(lang("es"));
    getAssistantSettingsMock.mockReset();
    getAssistantSettingsMock.mockResolvedValue(healthy);
    getAssistantRecoveryStatusMock.mockClear();
    restartAssistantMock.mockClear();
  });

  it("warns before the turn when the assistant service is not running", async () => {
    getAssistantSettingsMock.mockResolvedValue({
      ...healthy,
      gateway_running: false,
    });

    render(<AIAssistantSidebar mundo="Vibrantes" />);

    const banner = await screen.findByTestId("assistant-health-banner");
    expect(banner).toHaveTextContent(
      "El servicio del asistente no está en marcha",
    );
  });

  it("clears the banner on its own when the gateway comes back", async () => {
    getAssistantSettingsMock.mockClear();
    getAssistantSettingsMock
      .mockResolvedValueOnce({ ...healthy, gateway_running: false })
      .mockResolvedValue(healthy);

    vi.useFakeTimers();
    try {
      render(<AIAssistantSidebar mundo="Vibrantes" />);
      await act(async () => {});

      expect(
        screen.getByTestId("assistant-health-banner"),
      ).toHaveTextContent("El servicio del asistente no está en marcha");

      await act(async () => {
        await vi.advanceTimersByTimeAsync(10_000);
      });

      expect(
        screen.queryByTestId("assistant-health-banner"),
      ).not.toBeInTheDocument();
      expect(getAssistantSettingsMock).toHaveBeenCalledTimes(2);
    } finally {
      vi.useRealTimers();
    }
  });

  it("does not poll while the assistant is healthy", async () => {
    getAssistantSettingsMock.mockClear();
    vi.useFakeTimers();
    try {
      render(<AIAssistantSidebar mundo="Vibrantes" />);
      await act(async () => {});

      await act(async () => {
        await vi.advanceTimersByTimeAsync(30_000);
      });

      expect(getAssistantSettingsMock).toHaveBeenCalledTimes(1);
    } finally {
      vi.useRealTimers();
    }
  });

  it("re-checks when the window regains focus", async () => {
    getAssistantSettingsMock.mockClear();
    getAssistantSettingsMock
      .mockResolvedValueOnce({ ...healthy, gateway_running: false })
      .mockResolvedValue(healthy);

    render(<AIAssistantSidebar mundo="Vibrantes" />);

    expect(
      await screen.findByTestId("assistant-health-banner"),
    ).toBeInTheDocument();

    act(() => {
      window.dispatchEvent(new Event("focus"));
    });

    await waitFor(() =>
      expect(
        screen.queryByTestId("assistant-health-banner"),
      ).not.toBeInTheDocument(),
    );
    expect(getAssistantSettingsMock).toHaveBeenCalledTimes(2);
  });

  it("warns when the saved configuration still needs a restart", async () => {
    getAssistantSettingsMock.mockResolvedValue({
      ...healthy,
      runtime_state: "saved-not-active",
    });

    render(<AIAssistantSidebar mundo="Vibrantes" />);

    expect(await screen.findByTestId("assistant-health-banner")).toHaveTextContent(
      "La configuración del asistente cambió",
    );
  });

  it("stays silent when the assistant is healthy", async () => {
    render(<AIAssistantSidebar mundo="Vibrantes" />);

    await screen.findByRole("textbox");
    expect(screen.queryByTestId("assistant-health-banner")).not.toBeInTheDocument();
  });

  it("never invents a warning when the status read fails", async () => {
    getAssistantSettingsMock.mockRejectedValue(new Error("unauthorized"));

    render(<AIAssistantSidebar mundo="Vibrantes" />);

    await screen.findByRole("textbox");
    expect(screen.queryByTestId("assistant-health-banner")).not.toBeInTheDocument();
  });

  it("restarts only the assistant from the banner", async () => {
    getAssistantSettingsMock.mockResolvedValue({
      ...healthy,
      gateway_running: false,
    });

    render(<AIAssistantSidebar mundo="Vibrantes" />);

    const button = await screen.findByRole("button", {
      name: "Reiniciar asistente",
    });
    await userEvent.click(button);

    expect(restartAssistantMock).toHaveBeenCalledTimes(1);
    expect(getAssistantRecoveryStatusMock).toHaveBeenCalled();
  });

  it("offers the assistant restart for a saved configuration awaiting activation", async () => {
    getAssistantSettingsMock.mockResolvedValue({
      ...healthy,
      runtime_state: "pending-reload",
    });

    render(<AIAssistantSidebar mundo="Vibrantes" />);

    const button = await screen.findByRole("button", {
      name: "Reiniciar asistente",
    });
    await userEvent.click(button);

    expect(restartAssistantMock).toHaveBeenCalledTimes(1);
  });

  it("reports an invalid configuration with its remedy and no restart action", async () => {
    getAssistantSettingsMock.mockResolvedValue({
      ...healthy,
      gateway_running: false,
    });
    getAssistantRecoveryStatusMock.mockResolvedValueOnce({
      gateway_running: false,
      state: "failed",
      cause: "config_invalid",
      attempts: 1,
      can_restart: false,
      updated_at: null,
    });

    render(<AIAssistantSidebar mundo="Vibrantes" />);

    const banner = await screen.findByTestId("assistant-health-banner");
    await waitFor(() =>
      expect(banner).toHaveTextContent("La configuración del asistente no es válida"),
    );
    expect(
      screen.queryByRole("button", { name: "Reiniciar asistente" }),
    ).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reintentar" })).toBeInTheDocument();
  });

  it("sends an unconfigured assistant to Profile instead of restarting", async () => {
    getAssistantSettingsMock.mockResolvedValue({
      ...healthy,
      key_configured: false,
      gateway_running: false,
    });

    render(<AIAssistantSidebar mundo="Vibrantes" />);

    const banner = await screen.findByTestId("assistant-health-banner");
    expect(banner).toHaveTextContent("El asistente no está configurado");
    expect(
      screen.queryByRole("button", { name: "Reiniciar asistente" }),
    ).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reintentar" })).toBeInTheDocument();
    expect(restartAssistantMock).not.toHaveBeenCalled();
  });

  it("does not offer a restart the server says cannot help", async () => {
    getAssistantSettingsMock.mockResolvedValue({
      ...healthy,
      gateway_running: false,
    });
    getAssistantRecoveryStatusMock.mockResolvedValueOnce({
      gateway_running: false,
      state: "failed",
      cause: "not_started",
      attempts: 0,
      can_restart: false,
      updated_at: null,
    });

    render(<AIAssistantSidebar mundo="Vibrantes" />);

    const banner = await screen.findByTestId("assistant-health-banner");
    await waitFor(() =>
      expect(banner).toHaveTextContent(
        "El asistente no está disponible en esta instalación",
      ),
    );
    expect(
      screen.queryByRole("button", { name: "Reiniciar asistente" }),
    ).not.toBeInTheDocument();
  });

  it("shows a failure line when the restart dispatch is rejected", async () => {
    getAssistantSettingsMock.mockResolvedValue({
      ...healthy,
      gateway_running: false,
    });
    restartAssistantMock.mockRejectedValueOnce(new Error("launcher failed"));

    render(<AIAssistantSidebar mundo="Vibrantes" />);

    const button = await screen.findByRole("button", {
      name: "Reiniciar asistente",
    });
    await userEvent.click(button);

    expect(
      await screen.findByTestId("assistant-health-restart-failed"),
    ).toHaveTextContent("No se pudo reiniciar el asistente");
  });
});

describe("AIAssistantSidebar per-response turn details", () => {
  const turn = {
    durationMs: 27_400,
    items: [
      {
        item_id: "i1",
        operation: "Read world" as const,
        status: "succeeded" as const,
        path: "personajes/rhyz.md",
      },
    ],
    sources: ["personajes/rhyz.md", "lore/canon.md"],
    warnings: [],
  };

  const withTurn = (overrides: Partial<SessionsState> = {}) =>
    createSessionsState({
      activeSession: {
        id: "session-42",
        title: "¿Cuándo nació Rhyz?",
        messages: [
          { role: "user", content: "¿Cuándo nació Rhyz?" },
          { role: "assistant", content: "Rhyz nació en 1400.", turn },
        ],
        createdAt: 1,
      },
      ...overrides,
    });

  beforeEach(() => {
    useAppLanguageMock.mockReturnValue(lang("es"));
  });

  it("keeps the block collapsed and summarises duration and sources", async () => {
    useSessionsMock.mockReturnValue(withTurn());
    const user = userEvent.setup();

    render(<AIAssistantSidebar mundo="Vibrantes" />);

    const toggle = screen.getByRole("button", {
      name: "Tardó 27 s · 1 consulta en vivo",
    });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(
      screen.queryByRole("list", { name: tEs("assistant.turn.itemsAria") }),
    ).not.toBeInTheDocument();

    await user.click(toggle);

    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(
      screen.getByRole("list", { name: tEs("assistant.turn.itemsAria") }),
    ).toBeInTheDocument();
    expect(screen.getByText("Leer del mundo")).toBeInTheDocument();
    // A tool call never carries a path (Hermes does not expose the result), so
    // no file is claimed for it — each mechanism is explained on its own line.
    expect(screen.getByText(tEs("assistant.turn.explainLive"))).toBeInTheDocument();
    expect(screen.getByText(tEs("assistant.turn.explainContext"))).toBeInTheDocument();
    expect(screen.queryByText("personajes/rhyz.md")).not.toBeInTheDocument();
  });

  it("labels injected fichas as world context, not as a tool call", async () => {
    useSessionsMock.mockReturnValue(
      withTurn({
        activeSession: {
          id: "session-42",
          title: "¿Cuándo nació Rhyz?",
          messages: [
            { role: "user", content: "¿Cuándo nació Rhyz?" },
            {
              role: "assistant",
              content: "Rhyz nació en 1400.",
              turn: {
                durationMs: 27_400,
                items: [
                  {
                    item_id: "context-1",
                    operation: "World context" as const,
                    status: "succeeded" as const,
                    path: "lore/ayagar.md",
                  },
                ],
                sources: ["lore/ayagar.md"],
                warnings: [],
              },
            },
          ],
          createdAt: 1,
        },
      }),
    );

    render(<AIAssistantSidebar mundo="Vibrantes" />);

    const user = userEvent.setup();
    const toggle = screen.getByRole("button", {
      name: "Tardó 27 s · Sin consultas en vivo · Contexto: 1 ficha inyectada",
    });
    await user.click(toggle);

    // An injected ficha is listed as context, never as an operation the model
    // performed: no "Contexto del mundo — Confirmado" row.
    expect(screen.queryByText("Contexto del mundo")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Contexto inyectado (1)" }));
    expect(screen.getByText("lore/ayagar.md")).toBeInTheDocument();
    // And it is never advertised as something the model read.
    expect(
      screen.queryByRole("button", { name: /Fuentes confirmadas/ }),
    ).not.toBeInTheDocument();
  });

  it("says so when the turn consulted no sources", () => {
    useSessionsMock.mockReturnValue(
      withTurn({
        activeSession: {
          id: "session-42",
          title: "¿Cuándo nació Rhyz?",
          messages: [
            { role: "user", content: "¿Cuándo nació Rhyz?" },
            {
              role: "assistant",
              content: "Rhyz nació en 1400.",
              turn: { ...turn, sources: [], items: [] },
            },
          ],
          createdAt: 1,
        },
      }),
    );

    render(<AIAssistantSidebar mundo="Vibrantes" />);

    expect(
      screen.getByRole("button", { name: "Tardó 27 s · Sin consultas en vivo" }),
    ).toBeInTheDocument();
  });

  it("renders nothing extra for a legacy message without turn metadata", () => {
    useSessionsMock.mockReturnValue(createSessionsState());

    render(<AIAssistantSidebar mundo="Vibrantes" />);

    expect(screen.queryByText(/Tardó/)).not.toBeInTheDocument();
  });

  it("shows the live panel only while the turn is running", () => {
    useSessionsMock.mockReturnValue(withTurn());
    const closed = render(<AIAssistantSidebar mundo="Vibrantes" />);
    expect(
      screen.queryByRole("region", { name: tEs("assistant.activity.sectionAria") }),
    ).not.toBeInTheDocument();
    closed.unmount();

    useSessionsMock.mockReturnValue(withTurn({ isSending: true }));
    render(<AIAssistantSidebar mundo="Vibrantes" />);
    expect(
      screen.getByRole("region", { name: tEs("assistant.activity.sectionAria") }),
    ).toBeInTheDocument();
  });
});

describe("AIAssistantSidebar guided fork", () => {
  const guidedSession = (
    overrides: Partial<GuidedCharacterSession> = {},
  ): GuidedCharacterSession => ({
    protocol_version: "guided-character-v1",
    session_id: "guided-42",
    world: "Vibrantes",
    phase: "conversation",
    mode: "full",
    depth: "standard",
    revision: 1,
    pending_question: "¿Cuál es el deseo?",
    messages: [],
    candidate: { accepted_canon: {}, proposals: {}, unresolved_references: [], conflicts: [] },
    proposal: null,
    path: "fields",
    field_progress: {
      nivel: "1º",
      index: 4,
      total: 12,
      key: "desire",
      label: "Deseo",
      hint: null,
      examples: [],
      optional: false,
      covered: [],
      skipped: [],
      complete: false,
    },
    ...overrides,
  });

  beforeEach(() => {
    useSessionsMock.mockReturnValue(createSessionsState());
    useAppLanguageMock.mockReturnValue(lang("es"));
  });

  async function openHistory(
    user: ReturnType<typeof userEvent.setup>,
  ): Promise<void> {
    render(<AIAssistantSidebar mundo="Vibrantes" />);
    await user.click(
      screen.getByRole("button", { name: tEs("assistant.header.history") }),
    );
  }

  it("offers the options menu only for conversations that carry a guided draft", async () => {
    useSessionsMock.mockReturnValue(
      createSessionsState({
        sessions: [
          {
            id: "g1",
            title: "Hesia",
            messages: [],
            createdAt: 1,
            guided: guidedSession(),
          },
          { id: "p1", title: "Charla suelta", messages: [], createdAt: 1 },
        ],
      }),
    );
    const user = userEvent.setup();
    await openHistory(user);

    expect(
      screen.getAllByRole("button", { name: tEs("assistant.history.menuAria") }),
    ).toHaveLength(1);
  });

  it("opens the confirmation sheet with the exact copy and no fork wording", async () => {
    useSessionsMock.mockReturnValue(
      createSessionsState({
        sessions: [
          {
            id: "g1",
            title: "Hesia",
            messages: [],
            createdAt: 1,
            guided: guidedSession(),
          },
        ],
      }),
    );
    const user = userEvent.setup();
    await openHistory(user);

    await user.click(
      screen.getByRole("button", { name: tEs("assistant.history.menuAria") }),
    );
    await user.click(
      screen.getByRole("menuitem", { name: tEs("assistant.fork.menuItem") }),
    );

    const dialog = screen.getByRole("dialog");
    expect(dialog).toBeInTheDocument();
    expect(screen.getByText(tEs("assistant.fork.title"))).toBeInTheDocument();
    expect(screen.getByText(tEs("assistant.fork.body"))).toBeInTheDocument();
    expect(screen.getByText(tEs("assistant.fork.help"))).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: tEs("assistant.fork.confirm") }),
    ).toBeInTheDocument();
    expect(document.body.textContent ?? "").not.toMatch(/fork/i);
  });

  it("runs the fork and opens the chat when a new conversation is created", async () => {
    const forkSession = vi.fn(async () => "new-session");
    useSessionsMock.mockReturnValue(
      createSessionsState({
        forkSession,
        sessions: [
          {
            id: "g1",
            title: "Hesia",
            messages: [],
            createdAt: 1,
            guided: guidedSession(),
          },
        ],
      }),
    );
    const user = userEvent.setup();
    await openHistory(user);

    await user.click(
      screen.getByRole("button", { name: tEs("assistant.history.menuAria") }),
    );
    await user.click(
      screen.getByRole("menuitem", { name: tEs("assistant.fork.menuItem") }),
    );
    await user.click(
      screen.getByRole("button", { name: tEs("assistant.fork.confirm") }),
    );

    await waitFor(() => expect(forkSession).toHaveBeenCalledWith("g1"));
    expect(
      screen.getByPlaceholderText(tEs("assistant.composer.placeholder")),
    ).toBeInTheDocument();
  });

  it("stays in the history when the fork returns no session", async () => {
    const forkSession = vi.fn(async () => null);
    useSessionsMock.mockReturnValue(
      createSessionsState({
        forkSession,
        sessions: [
          {
            id: "g1",
            title: "Hesia",
            messages: [],
            createdAt: 1,
            guided: guidedSession(),
          },
        ],
      }),
    );
    const user = userEvent.setup();
    await openHistory(user);

    await user.click(
      screen.getByRole("button", { name: tEs("assistant.history.menuAria") }),
    );
    await user.click(
      screen.getByRole("menuitem", { name: tEs("assistant.fork.menuItem") }),
    );
    await user.click(
      screen.getByRole("button", { name: tEs("assistant.fork.confirm") }),
    );

    await waitFor(() => expect(forkSession).toHaveBeenCalledWith("g1"));
    expect(screen.getByText(tEs("assistant.history.title"))).toBeInTheDocument();
  });

  it("shows the lineage subtitle under the title", async () => {
    useSessionsMock.mockReturnValue(
      createSessionsState({
        sessions: [
          {
            id: "g1",
            title: "Hesia — alternativa 1",
            messages: [],
            createdAt: 1,
            guided: guidedSession(),
            forkedFrom: "Hesia",
          },
        ],
      }),
    );
    const user = userEvent.setup();
    await openHistory(user);

    expect(
      screen.getByText(tEs("assistant.fork.from", { name: "Hesia" })),
    ).toBeInTheDocument();
  });

  it("shows the method notice only when the server reports a newer version", () => {
    useSessionsMock.mockReturnValue(
      createSessionsState({
        activeSession: {
          id: "session-42",
          title: "Hesia",
          messages: [{ role: "user", content: "Quiero crear un personaje" }],
          createdAt: 1,
          guided: guidedSession({
            methodology: {
              skill_id: "narrative-character-creation",
              skill_version: "1.2",
              flow_type: "guided-character",
              factory: false,
            },
            methodology_update: { active_version: "1.5" },
          }),
        },
      }),
    );

    render(<AIAssistantSidebar mundo="Vibrantes" />);

    expect(
      screen.getByText(tEs("assistant.fork.noticeTitle", { version: "1.5" })),
    ).toBeInTheDocument();
    expect(screen.getByText(tEs("assistant.fork.noticeBody"))).toBeInTheDocument();
    expect(document.body.textContent ?? "").not.toMatch(/fork/i);
  });

  it("renders no notice when the server reports no newer method", () => {
    useSessionsMock.mockReturnValue(
      createSessionsState({
        activeSession: {
          id: "session-42",
          title: "Hesia",
          messages: [],
          createdAt: 1,
          guided: guidedSession({
            methodology: {
              skill_id: "narrative-character-creation",
              skill_version: "1.2",
              flow_type: "guided-character",
              factory: false,
            },
          }),
        },
      }),
    );

    render(<AIAssistantSidebar mundo="Vibrantes" />);

    expect(
      screen.queryByRole("button", { name: tEs("assistant.fork.noticeAction") }),
    ).not.toBeInTheDocument();
  });

  it("reuses the same confirmation and fork action from the method notice", async () => {
    const forkSession = vi.fn(async () => "new-session");
    useSessionsMock.mockReturnValue(
      createSessionsState({
        forkSession,
        activeSession: {
          id: "session-42",
          title: "Hesia",
          messages: [{ role: "user", content: "Quiero crear un personaje" }],
          createdAt: 1,
          guided: guidedSession({
            methodology: {
              skill_id: "narrative-character-creation",
              skill_version: "1.2",
              flow_type: "guided-character",
              factory: false,
            },
            methodology_update: { active_version: "1.5" },
          }),
        },
      }),
    );
    const user = userEvent.setup();
    render(<AIAssistantSidebar mundo="Vibrantes" />);

    await user.click(
      screen.getByRole("button", { name: tEs("assistant.fork.noticeAction") }),
    );

    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(screen.getByText(tEs("assistant.fork.title"))).toBeInTheDocument();

    await user.click(
      screen.getByRole("button", { name: tEs("assistant.fork.confirm") }),
    );

    await waitFor(() =>
      expect(forkSession).toHaveBeenCalledWith("session-42"),
    );
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});

describe("AIAssistantSidebar citation links", () => {
  beforeEach(() => {
    useAppLanguageMock.mockReturnValue(lang("es"));
  });

  it("renders the Fuentes path as a link to the central editor", () => {
    useSessionsMock.mockReturnValue(
      createSessionsState({
        activeSession: {
          id: "session-42",
          title: "¿Cuál es la pasión de Hesia?",
          messages: [
            { role: "user", content: "¿Cuál es la pasión de Hesia?" },
            {
              role: "assistant",
              content:
                "Hesia tiene una pasión por la cartografía.\n\nFuentes: `personajes/hesia-vitri.md`",
            },
          ],
          createdAt: 1,
        },
      }),
    );

    render(
      <MemoryRouter>
        <AIAssistantSidebar mundo="Vibrantes" />
      </MemoryRouter>,
    );

    const link = screen.getByRole("link", { name: "personajes/hesia-vitri.md" });
    expect(link).toHaveAttribute(
      "href",
      "/wiki/Vibrantes/personajes/hesia-vitri.md",
    );
  });
});

describe("AIAssistantSidebar scroll anchoring", () => {
  beforeEach(() => {
    useAppLanguageMock.mockReturnValue(lang("es"));
  });

  it("aligns the latest user bubble to the top when the response arrives", () => {
    const base = createSessionsState();
    useSessionsMock.mockReturnValue(base);
    const { rerender } = render(<AIAssistantSidebar mundo="Vibrantes" />);

    const anchor =
      (screen
        .getAllByText("Revise the opening")
        .map((el) => el.closest(".justify-end"))
        .find(Boolean) as HTMLElement | null) ?? null;
    const container = anchor?.closest(
      ".overflow-y-auto",
    ) as HTMLElement | null;
    expect(anchor).not.toBeNull();
    expect(container).not.toBeNull();
    if (!anchor || !container) return;

    // Simulate layout: the question bubble sits 500px below the viewport top.
    vi.spyOn(container, "getBoundingClientRect").mockReturnValue({
      top: 100,
    } as DOMRect);
    vi.spyOn(anchor, "getBoundingClientRect").mockReturnValue({
      top: 600,
    } as DOMRect);
    container.scrollTop = 40;

    useSessionsMock.mockReturnValue(
      createSessionsState({
        activeSession: {
          ...base.activeSession!,
          messages: [
            ...base.activeSession!.messages,
            {
              role: "assistant",
              content: "Una respuesta muy larga ".repeat(200),
            },
          ],
        },
        isSending: false,
      }),
    );
    rerender(<AIAssistantSidebar mundo="Vibrantes" />);

    // scrollTop (40) + delta (600 - 100) - 12px breathing margin.
    expect(container.scrollTop).toBe(528);
  });
});

describe("AIAssistantSidebar conversation header", () => {
  beforeEach(() => {
    useAppLanguageMock.mockReturnValue(lang("es"));
  });

  it("shows the conversation title and the current ficha context", () => {
    useSessionsMock.mockReturnValue(createSessionsState());
    render(
      <AIAssistantSidebar
        mundo="Vibrantes"
        section="personajes"
        filePath="ilse-farera.md"
      />,
    );

    expect(
      screen.getByRole("heading", { name: "Revise the opening" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Vibrantes · ilse-farera.md")).toBeInTheDocument();
    expect(
      screen.queryByText(tEs("assistant.header.title")),
    ).not.toBeInTheDocument();
  });

  it("shows guided creation as the live context during a guided session", () => {
    useSessionsMock.mockReturnValue(
      createSessionsState({
        activeSession: {
          id: "session-42",
          title: "Create a character",
          messages: [],
          createdAt: 1,
          guided: {
            protocol_version: "guided-character-v1",
            session_id: "guided-42",
            world: "Vibrantes",
            phase: "conversation",
            mode: "full",
            depth: "standard",
            revision: 7,
            path: "fields",
            pending_question: null,
            messages: [],
            candidate: {
              accepted_canon: { identidad: { value: { nombre: "Hesia" } } },
              proposals: { oficio: "repara Dvins" },
              unresolved_references: [],
              conflicts: [],
            },
            proposal: null,
            can_save_partial: true,
            field_progress: {
              nivel: "2º",
              index: 4,
              total: 21,
              key: "edad",
              label: "Edad",
              hint: "Los años que lleva viva.",
              examples: [],
              optional: false,
              covered: ["nombre", "deseo"],
              skipped: [],
              complete: false,
            },
          },
        },
      }),
    );

    render(<AIAssistantSidebar mundo="Vibrantes" />);

    expect(
      screen.getByText(tEs("assistant.header.guidedContext")),
    ).toBeInTheDocument();
  });

  it("shows the live query status while a turn is in flight", () => {
    useSessionsMock.mockReturnValue(createSessionsState({ isSending: true }));
    render(<AIAssistantSidebar mundo="Vibrantes" />);

    expect(
      screen.getByText(tEs("assistant.activity.queryingSources")),
    ).toBeInTheDocument();
  });
});

describe("AIAssistantSidebar edit-last affordance (S2-S5)", () => {
  beforeEach(() => {
    useSessionsMock.mockReturnValue(createSessionsState());
    useAppLanguageMock.mockReturnValue(lang("es"));
  });

  it("shows the edit affordance only on the last user message", () => {
    render(<AIAssistantSidebar mundo="Vibrantes" />);

    expect(
      screen.getAllByRole("button", { name: tEs("assistant.edit.aria") }),
    ).toHaveLength(1);
  });

  it("enters composer edit mode with the last message prefilled", async () => {
    const user = userEvent.setup();
    render(<AIAssistantSidebar mundo="Vibrantes" />);

    await user.click(
      screen.getByRole("button", { name: tEs("assistant.edit.aria") }),
    );

    const composer = screen.getByPlaceholderText(
      tEs("assistant.edit.banner"),
    ) as HTMLTextAreaElement;
    expect(composer.value).toBe("Revise the opening");
    expect(
      screen.getByRole("button", { name: tEs("assistant.edit.send") }),
    ).toBeInTheDocument();

    await user.click(
      screen.getByRole("button", { name: tEs("assistant.edit.cancel") }),
    );
    expect(
      screen.queryByRole("button", { name: tEs("assistant.edit.send") }),
    ).not.toBeInTheDocument();
  });

  it("reopens the guided choice card through 'Cambiar elección'", async () => {
    const user = userEvent.setup();
    const rewindLastTurn = vi.fn(async () => ({ wasFirst: false, wasChoice: true, displayAttachments: [] }));
    const guided = {
      protocol_version: "1",
      session_id: "guided-1",
      world: "Vibrantes",
      phase: "conversation",
      mode: "full",
      depth: "standard",
      revision: 2,
      pending_question: "¿Qué nivel narrativo ocupa este personaje?",
      messages: [],
      candidate: {
        accepted_canon: {},
        proposals: {},
        unresolved_references: [],
        conflicts: [],
      },
      proposal: null,
      path: "explore",
      level: "",
      pending_kind: "level",
      methodology: null,
      flow: null,
      target_preview: null,
      target_level: null,
      level_is_flow_owned: false,
    } as GuidedCharacterSession;
    useSessionsMock.mockReturnValue(
      createSessionsState({
        rewindLastTurn,
        activeSession: {
          id: "session-42",
          title: "Sesión",
          createdAt: 1,
          guided,
          messages: [
            { role: "user", content: "hola" },
            { role: "assistant", content: "¿Cómo prefieres crear la ficha?" },
            { role: "user", content: tEs("guided.path.explore") },
            {
              role: "assistant",
              content: "¿Qué nivel narrativo ocupa este personaje?",
            },
          ],
        },
      }),
    );

    render(<AIAssistantSidebar mundo="Vibrantes" />);

    await user.click(
      screen.getByRole("button", { name: tEs("assistant.edit.changeChoice") }),
    );

    expect(rewindLastTurn).toHaveBeenCalled();
  });
});

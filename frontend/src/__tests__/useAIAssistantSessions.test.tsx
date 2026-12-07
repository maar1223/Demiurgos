import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, renderHook, waitFor } from "@testing-library/react";
import {
  useAIAssistantSessions,
  GLOBAL_ASSISTANT_CONTEXT,
  type Session,
} from "@/hooks/useAIAssistantSessions";
import { AssistantActivityUnavailable, streamAssistantActivity } from "@/api/assistantActivity";
import {
  acceptGuidedConsent,
  declineGuidedConsent,
  forkGuidedCharacter,
  recoverGuidedCharacter,
} from "@/api/guidedCharacter";
import { askAssistant, rewindLastTurn } from "@/api/wiki";
import { uploadChatAttachment } from "@/api/chatAttachments";
import { CATALOGUE, translate } from "@/i18n/messages";
import { ApiError } from "@/api/types";
import type { AppLanguage, GuidedCharacterSession, SemanticDecisionEnvelope } from "@/api/types";

const mockUseAppLanguage = vi.fn();
vi.mock("@/hooks/useAppLanguage", () => ({
  useAppLanguage: () => mockUseAppLanguage(),
}));

/** Real catalogue-backed `t` so default titles are the actual localized copy. */
function mockLanguage(language: AppLanguage): void {
  mockUseAppLanguage.mockReturnValue({
    language,
    t: (
      key: string,
      params?: Parameters<typeof translate>[2],
    ) => translate(language, key as Parameters<typeof translate>[1], params),
  });
}

vi.mock("@/api/assistantActivity", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/api/assistantActivity")>();
  return { ...actual, streamAssistantActivity: vi.fn() };
});

vi.mock("@/api/wiki", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/api/wiki")>();
  return { ...actual, askAssistant: vi.fn(), rewindLastTurn: vi.fn() };
});

vi.mock("@/api/guidedCharacter", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/api/guidedCharacter")>();
  return {
    ...actual,
    acceptGuidedConsent: vi.fn(),
    declineGuidedConsent: vi.fn(),
    forkGuidedCharacter: vi.fn(),
    // Default: a rejected revalidation, so tests that do not care keep the
    // cached handle (the hook swallows the failure by contract).
    recoverGuidedCharacter: vi.fn(() =>
      Promise.reject(new Error("unmocked revalidation")),
    ),
  };
});

vi.mock("@/api/chatAttachments", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/api/chatAttachments")>();
  return { ...actual, uploadChatAttachment: vi.fn() };
});

const SESSIONS_KEY = "demiurgos-ai-sessions";
const ACTIVE_KEY = "demiurgos-ai-sessions-active";

beforeEach(() => {
  mockLanguage("es");
});

function makeSession(id: string, title = "Session title"): Session {
  return { id, title, messages: [], createdAt: Date.now() };
}

function seedSessions(sessions: Session[]): void {
  window.localStorage.setItem(SESSIONS_KEY, JSON.stringify(sessions));
}

describe("useAIAssistantSessions active session persistence", () => {
  it("persists the active session id and restores it on a fresh mount", () => {
    seedSessions([makeSession("s1"), makeSession("s2")]);

    const first = renderHook(() => useAIAssistantSessions("mundo"));
    expect(first.result.current.activeSessionId).toBeNull();

    act(() => {
      first.result.current.switchSession("s2");
    });
    expect(first.result.current.activeSessionId).toBe("s2");

    const stored = window.localStorage.getItem(ACTIVE_KEY);
    expect(stored).toBe(JSON.stringify("s2"));

    first.unmount();

    // Fresh mount — simulates the sidebar remounting after a tab switch
    const second = renderHook(() => useAIAssistantSessions("mundo"));
    expect(second.result.current.activeSessionId).toBe("s2");
    expect(second.result.current.activeSession?.id).toBe("s2");
  });

  it("falls back to null when the persisted id no longer exists", () => {
    seedSessions([makeSession("s1")]);
    window.localStorage.setItem(ACTIVE_KEY, JSON.stringify("ghost-id"));

    const { result } = renderHook(() => useAIAssistantSessions("mundo"));
    expect(result.current.activeSessionId).toBeNull();
    expect(result.current.activeSession).toBeNull();
  });

  it("does not auto-select a session when nothing was active", () => {
    seedSessions([makeSession("s1"), makeSession("s2")]);

    const { result } = renderHook(() => useAIAssistantSessions("mundo"));
    expect(result.current.activeSessionId).toBeNull();
    expect(result.current.activeSession).toBeNull();
  });

  it("clears the persisted id when the active session is deleted", () => {
    seedSessions([makeSession("s1"), makeSession("s2")]);

    const { result } = renderHook(() => useAIAssistantSessions("mundo"));
    act(() => {
      result.current.switchSession("s2");
    });
    expect(result.current.activeSessionId).toBe("s2");

    act(() => {
      result.current.deleteSession("s2");
    });
    expect(result.current.activeSessionId).toBeNull();
    expect(window.localStorage.getItem(ACTIVE_KEY)).toBeNull();
  });

  it("persists a newly created session as active", () => {
    seedSessions([makeSession("s1")]);

    const { result } = renderHook(() => useAIAssistantSessions("mundo"));
    act(() => {
      result.current.createSession();
    });

    const createdId = result.current.activeSessionId;
    expect(createdId).not.toBeNull();
    expect(window.localStorage.getItem(ACTIVE_KEY)).toBe(JSON.stringify(createdId));

    // A fresh mount restores the newly created session
    const second = renderHook(() => useAIAssistantSessions("mundo"));
    expect(second.result.current.activeSessionId).toBe(createdId);
  });
});

describe("useAIAssistantSessions empty-draft reuse", () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  it("does not stack an empty draft when the active session is already empty", () => {
    seedSessions([makeSession("s1"), makeSession("s2")]);
    window.localStorage.setItem(ACTIVE_KEY, JSON.stringify("s1"));

    const { result } = renderHook(() => useAIAssistantSessions("mundo"));
    expect(result.current.sessions).toHaveLength(2);

    act(() => {
      result.current.createSession();
    });

    // The active empty draft is reused and the other empty draft is pruned.
    expect(result.current.sessions).toHaveLength(1);
    expect(result.current.sessions[0].id).toBe("s1");
    expect(result.current.activeSessionId).toBe("s1");
  });

  it("reuses an existing empty draft instead of creating another empty one", () => {
    const withMessages: Session = {
      id: "real",
      title: "Real chat",
      messages: [{ role: "user", content: "Hola" }],
      createdAt: Date.now(),
    };
    seedSessions([withMessages, makeSession("empty")]);

    const { result } = renderHook(() => useAIAssistantSessions("mundo"));
    expect(result.current.sessions).toHaveLength(2);

    act(() => {
      result.current.createSession();
    });

    // No new session was added: the existing empty draft is focused and the
    // conversation with messages is preserved.
    expect(result.current.sessions).toHaveLength(2);
    expect(result.current.activeSessionId).toBe("empty");
    expect(result.current.sessions.map((s) => s.id).sort()).toEqual(["empty", "real"]);
  });
});

describe("useAIAssistantSessions edit-last (S4/S8)", () => {
  const streamMock = vi.mocked(streamAssistantActivity);
  const askMock = vi.mocked(askAssistant);
  const rewindMock = vi.mocked(rewindLastTurn);

  const allowedDecision = {
    accepted: true,
    events: [],
    answer: "Respuesta nueva",
    terminalStatus: "succeeded" as const,
    semanticDecision: {
      kind: "semantic_decision" as const,
      request_id: "r1",
      state: "allow" as const,
      action: "answer" as const,
      unavailable: false,
      continuation: null,
    },
  };

  beforeEach(() => {
    streamMock.mockReset();
    askMock.mockReset();
    rewindMock.mockReset();
    window.localStorage.clear();
  });

  function seedConversation(): void {
    seedSessions([
      {
        id: "s1",
        title: "Sesión",
        createdAt: 1,
        messages: [
          { role: "user", content: "primer mensaje" },
          { role: "assistant", content: "primera respuesta" },
          { role: "user", content: "mensaje a editar" },
          { role: "assistant", content: "respuesta a reemplazar" },
        ],
      },
    ]);
  }

  it("rewinds the last turn on the server and removes it locally", async () => {
    seedConversation();
    rewindMock.mockResolvedValue({ ok: true });

    const { result } = renderHook(() => useAIAssistantSessions("vibrantes"));
    act(() => result.current.switchSession("s1"));

    await act(async () => {
      await result.current.rewindLastTurn();
    });

    expect(rewindMock).toHaveBeenCalledWith(
      "vibrantes",
      expect.objectContaining({ session_id: "s1", prompt: "mensaje a editar" }),
    );
    expect(result.current.activeSession?.messages.map((m) => m.content)).toEqual([
      "primer mensaje",
      "primera respuesta",
    ]);
  });

  it("resends the edited text through the restored guided revision", async () => {
    seedSessions([
      {
        id: "s1",
        title: "Sesión",
        createdAt: 1,
        guided: {
          protocol_version: "1",
          session_id: "guided-1",
          world: "vibrantes",
          phase: "conversation",
          mode: "full",
          depth: "standard",
          revision: 2,
          pending_question: "¿Y ahora?",
          messages: [],
          candidate: { accepted_canon: {}, proposals: {}, unresolved_references: [], conflicts: [] },
          proposal: null,
          path: "explore",
          level: "",
          pending_kind: "",
          methodology: null,
          flow: null,
          target_preview: null,
          target_level: null,
          level_is_flow_owned: false,
        } as GuidedCharacterSession,
        messages: [
          { role: "user", content: "primer mensaje" },
          { role: "assistant", content: "primera respuesta" },
          { role: "user", content: "mensaje a editar" },
          { role: "assistant", content: "respuesta a reemplazar" },
        ],
      },
    ]);
    rewindMock.mockResolvedValue({
      ok: true,
      guided_state: {
        protocol_version: "1",
        session_id: "guided-1",
        world: "vibrantes",
        phase: "conversation",
        mode: "full",
        depth: "standard",
        revision: 1,
        pending_question: null,
        messages: [],
        candidate: { accepted_canon: {}, proposals: {}, unresolved_references: [], conflicts: [] },
        proposal: null,
        path: "explore",
        level: "",
        pending_kind: "",
        methodology: null,
        flow: null,
        target_preview: null,
        target_level: null,
        level_is_flow_owned: false,
      } as GuidedCharacterSession,
    });
    streamMock.mockResolvedValue(allowedDecision);

    const { result } = renderHook(() => useAIAssistantSessions("vibrantes"));
    act(() => result.current.switchSession("s1"));

    await act(async () => {
      await result.current.editLastMessage("mensaje corregido");
    });

    expect(streamMock).toHaveBeenCalled();
    const body = streamMock.mock.calls[0][1] as unknown as Record<string, unknown>;
    expect(body.prompt).toBe("mensaje corregido");
    expect(body.guided_session_id).toBe("guided-1");
    expect(body.guided_revision).toBe(1);
    expect(body.attachment_ids).toBeUndefined();
    expect(result.current.activeSession?.messages.map((m) => m.content)).toEqual([
      "primer mensaje",
      "primera respuesta",
      "mensaje corregido",
      "Respuesta nueva",
    ]);
  });
});

describe("useAIAssistantSessions null-mundo (global context)", () => {
  const streamMock = vi.mocked(streamAssistantActivity);
  const askMock = vi.mocked(askAssistant);

  const allowedDecision = {
    accepted: true,
    events: [],
    answer: "Hola",
    terminalStatus: "succeeded" as const,
    semanticDecision: {
      kind: "semantic_decision" as const,
      request_id: "r1",
      state: "allow" as const,
      action: "answer" as const,
      unavailable: false,
      continuation: null,
    },
  };

  beforeEach(() => {
    streamMock.mockReset();
    askMock.mockReset();
    window.localStorage.clear();
  });

  it("exposes the stable ideas-global context key", () => {
    expect(GLOBAL_ASSISTANT_CONTEXT).toBe("ideas-global");
  });

  it("uses the stable ideas-global key when mundo is null/undefined", async () => {
    streamMock.mockResolvedValue(allowedDecision);

    const { result } = renderHook(() =>
      useAIAssistantSessions(undefined, undefined, undefined),
    );

    await act(async () => {
      await result.current.sendMessage("Dame una idea de personaje");
    });

    expect(streamMock).toHaveBeenCalledWith(
      "ideas-global",
      expect.objectContaining({ prompt: "Dame una idea de personaje" }),
      expect.any(Object),
    );
    // World-scoped context fields are omitted in the global context.
    const body = streamMock.mock.calls[0][1] as unknown as Record<string, unknown>;
    expect(body.section).toBeUndefined();
    expect(body.file_path).toBeUndefined();
    // The assistant answer is appended to the session.
    expect(result.current.activeSession?.messages).toContainEqual(
      expect.objectContaining({ role: "assistant", content: "Hola" }),
    );
  });

  it("keeps mundo-scoped sessions using the world key and world context", async () => {
    streamMock.mockResolvedValue(allowedDecision);

    const { result } = renderHook(() =>
      useAIAssistantSessions("vibrantes", "lore", "cap1.md"),
    );

    await act(async () => {
      await result.current.sendMessage("¿Quién es Rhyz?");
    });

    expect(streamMock).toHaveBeenCalledWith(
      "vibrantes",
      expect.objectContaining({
        prompt: "¿Quién es Rhyz?",
        section: "lore",
        file_path: "cap1.md",
      }),
      expect.any(Object),
    );
  });

  it("tolerates null-mundo for the session persistence flows", () => {
    seedSessions([makeSession("s1")]);

    const { result } = renderHook(() => useAIAssistantSessions(null as unknown as string));

    expect(result.current.activeSessionId).toBeNull();
    act(() => {
      result.current.switchSession("s1");
    });
    expect(result.current.activeSessionId).toBe("s1");

    act(() => {
      result.current.deleteSession("s1");
    });
    expect(result.current.activeSessionId).toBeNull();
  });
});

describe("useAIAssistantSessions guided consent wiring", () => {
  const streamMock = vi.mocked(streamAssistantActivity);
  const askMock = vi.mocked(askAssistant);
  const acceptMock = vi.mocked(acceptGuidedConsent);
  const declineMock = vi.mocked(declineGuidedConsent);

  const suggestionEnvelope: SemanticDecisionEnvelope = {
    state: "require_confirmation",
    action: "request_confirmation",
    response: "Parece que quieres crear un personaje. ¿Abrimos el flujo guiado?",
    request_id: "r1",
    attempts: 1,
    guided: true,
    consent: "required",
    consent_token: "ct-1",
  };

  const guidedSession: GuidedCharacterSession = {
    protocol_version: "guided-character-v1",
    session_id: "guided-42",
    world: "Vibrantes",
    phase: "confirmation",
    mode: "full",
    depth: "standard",
    revision: 1,
    pending_question: "¿Creo este personaje?",
    messages: [],
    candidate: { accepted_canon: {}, proposals: {}, unresolved_references: [], conflicts: [] },
    proposal: null,
  };

  /**
   * The real `/consent/accept` response: a semantic decision envelope whose
   * bare session lives in `guided_state`. Mocking the bare session directly
   * (the old shape) masked the unwrap bug.
   */
  const consentAcceptEnvelope: SemanticDecisionEnvelope = {
    state: "require_confirmation",
    action: "request_confirmation",
    response: "¿Creo este personaje?",
    request_id: "r-consent",
    attempts: 1,
    fallback: false,
    guided: true,
    guided_explicitness: "imperative",
    session_id: "guided-42",
    guided_session_id: "guided-42",
    guided_revision: 1,
    guided_state: guidedSession,
  };

  beforeEach(() => {
    streamMock.mockReset();
    askMock.mockReset();
    acceptMock.mockReset();
    declineMock.mockReset();
    window.localStorage.clear();
  });

  it("persists the consent token from a musing suggestion", async () => {
    streamMock.mockRejectedValue(new AssistantActivityUnavailable(503, "guided_handoff"));
    askMock.mockResolvedValue(suggestionEnvelope);

    const { result } = renderHook(() => useAIAssistantSessions("Vibrantes"));

    await act(async () => {
      await result.current.sendMessage("Quiero crear un personaje");
    });

    expect(result.current.activeSession?.consentToken).toBe("ct-1");
    expect(result.current.activeSession?.guided).toBeUndefined();
  });

  it("does not persist a server-owned intake question as a chat message", async () => {
    const levelQuestion =
      "¿Qué nivel narrativo ocupa este personaje: 1º principal, 2º secundario o 3º relleno?";
    streamMock.mockRejectedValue(new AssistantActivityUnavailable(503, "guided_handoff"));
    askMock.mockResolvedValue({
      response: levelQuestion,
      guided_state: {
        ...guidedSession,
        phase: "conversation",
        path: "fields",
        pending_kind: "level",
        level: "",
        pending_question: levelQuestion,
      },
    });

    const { result } = renderHook(() => useAIAssistantSessions("Vibrantes"));

    await act(async () => {
      await result.current.sendMessage("quiero crear un personaje nuevo");
    });

    const messages = result.current.activeSession?.messages ?? [];
    expect(messages.some((message) => message.content === levelQuestion)).toBe(false);
    expect(result.current.activeSession?.guided?.pending_kind).toBe("level");
  });

  it("replays the guided handoff ticket on the legacy fallback", async () => {
    streamMock.mockRejectedValue(
      new AssistantActivityUnavailable(503, "guided_handoff", "ght-abc123"),
    );
    askMock.mockResolvedValue(consentAcceptEnvelope);

    const { result } = renderHook(() => useAIAssistantSessions("Vibrantes"));

    await act(async () => {
      await result.current.sendMessage("quiero crear un personaje nuevo");
    });

    const [, request] = askMock.mock.calls[0];
    expect(request).toMatchObject({
      prompt: "quiero crear un personaje nuevo",
      guided_handoff_token: "ght-abc123",
    });
  });

  it("shows the clicked path label while sending the canonical answer", async () => {
    streamMock.mockRejectedValue(
      new AssistantActivityUnavailable(503, "guided_handoff", "ght-1"),
    );
    askMock.mockResolvedValue(consentAcceptEnvelope);

    const { result } = renderHook(() => useAIAssistantSessions("Vibrantes"));

    await act(async () => {
      await result.current.sendMessage("1", {
        displayText: "Descubrirla conmigo (40/60)",
      });
    });

    const messages = result.current.activeSession?.messages ?? [];
    expect(messages[messages.length - 2]).toMatchObject({
      role: "user",
      content: "Descubrirla conmigo (40/60)",
    });
    expect(askMock.mock.calls[0][1]).toMatchObject({ prompt: "1" });
  });

  it("opens the guided flow on accept and clears the suggestion", async () => {
    streamMock.mockRejectedValue(new AssistantActivityUnavailable(503, "guided_handoff"));
    askMock.mockResolvedValue(suggestionEnvelope);
    acceptMock.mockResolvedValue(consentAcceptEnvelope);

    const { result } = renderHook(() => useAIAssistantSessions("Vibrantes"));

    await act(async () => {
      await result.current.sendMessage("Quiero crear un personaje");
    });
    await act(async () => {
      await result.current.resolveGuidedConsent(true);
    });

    expect(acceptMock).toHaveBeenCalledWith("Vibrantes", "ct-1", undefined, undefined, undefined);
    expect(result.current.activeSession?.guided).toEqual(guidedSession);
    expect(result.current.activeSession?.consentToken).toBeUndefined();
  });

  it("appends the first guided question when consent opens a conversation session", async () => {
    streamMock.mockRejectedValue(new AssistantActivityUnavailable(503, "guided_handoff"));
    askMock.mockResolvedValue(suggestionEnvelope);
    acceptMock.mockResolvedValue({
      ...consentAcceptEnvelope,
      guided_state: {
        ...guidedSession,
        phase: "conversation" as const,
        pending_question: "¿Cuál es el deseo que define a este personaje?",
      },
    });

    const { result } = renderHook(() => useAIAssistantSessions("Vibrantes"));

    await act(async () => {
      await result.current.sendMessage("Quiero crear un personaje");
    });
    await act(async () => {
      await result.current.resolveGuidedConsent(true);
    });

    const messages = result.current.activeSession?.messages ?? [];
    expect(messages[messages.length - 1]).toEqual({
      role: "assistant",
      content: "¿Cuál es el deseo que define a este personaje?",
    });
  });

  it("clears an expired consent suggestion and explains it", async () => {
    streamMock.mockRejectedValue(new AssistantActivityUnavailable(503, "guided_handoff"));
    askMock.mockResolvedValue(suggestionEnvelope);
    acceptMock.mockRejectedValue(new ApiError(422, "invalid", "invalid", "invalid_input"));

    const { result } = renderHook(() => useAIAssistantSessions("Vibrantes"));

    await act(async () => {
      await result.current.sendMessage("Quiero crear un personaje");
    });
    await act(async () => {
      await result.current.resolveGuidedConsent(true);
    });

    expect(result.current.activeSession?.consentToken).toBeUndefined();
    expect(result.current.error).toBe(CATALOGUE.es["assistant.consent.expired"]);
  });

  it("unwraps a real consent envelope into a usable bare guided session", async () => {
    streamMock.mockRejectedValue(new AssistantActivityUnavailable(503, "guided_handoff"));
    askMock.mockResolvedValue(suggestionEnvelope);
    acceptMock.mockResolvedValue(consentAcceptEnvelope);

    const { result } = renderHook(() => useAIAssistantSessions("Vibrantes"));

    await act(async () => {
      await result.current.sendMessage("Quiero crear un personaje");
    });
    await act(async () => {
      await result.current.resolveGuidedConsent(true);
    });

    const guided = result.current.activeSession?.guided;
    // The stored value is the bare session, never the envelope wrapper.
    expect(guided).not.toHaveProperty("guided_state");
    expect(guided?.candidate).toBeDefined();
    expect(guided?.candidate?.proposals).toEqual(expect.any(Object));
    expect(guided?.candidate?.accepted_canon).toEqual(expect.any(Object));
    expect(guided?.phase).toBe("confirmation");
    expect(guided?.revision).toBe(1);
  });

  it("drops a present but malformed guided_state instead of storing it", async () => {
    streamMock.mockRejectedValue(new AssistantActivityUnavailable(503, "guided_handoff"));
    askMock.mockResolvedValue(suggestionEnvelope);
    acceptMock.mockResolvedValue({
      ...consentAcceptEnvelope,
      guided_state: {
        session_id: "guided-42",
        revision: 1,
        phase: "confirmation",
      } as GuidedCharacterSession,
    });

    const { result } = renderHook(() => useAIAssistantSessions("Vibrantes"));

    await act(async () => {
      await result.current.sendMessage("Quiero crear un personaje");
    });
    await act(async () => {
      await result.current.resolveGuidedConsent(true);
    });

    // A handle without a candidate would crash the sidebar, so the boundary
    // drops it; the session itself survives with the consent token cleared.
    expect(result.current.activeSession?.guided).toBeUndefined();
    expect(result.current.activeSession?.consentToken).toBeUndefined();
  });

  it("dismisses the suggestion on decline without opening the flow", async () => {
    streamMock.mockRejectedValue(new AssistantActivityUnavailable(503, "guided_handoff"));
    askMock.mockResolvedValue(suggestionEnvelope);
    declineMock.mockResolvedValue({ consent: "declined" });

    const { result } = renderHook(() => useAIAssistantSessions("Vibrantes"));

    await act(async () => {
      await result.current.sendMessage("Quiero crear un personaje");
    });
    await act(async () => {
      await result.current.resolveGuidedConsent(false);
    });

    expect(declineMock).toHaveBeenCalledWith("Vibrantes", "ct-1");
    expect(result.current.activeSession?.consentToken).toBeUndefined();
    expect(result.current.activeSession?.guided).toBeUndefined();
  });

  it("dismisses a pending suggestion when the user keeps chatting", async () => {
    streamMock.mockRejectedValue(new AssistantActivityUnavailable(503, "guided_handoff"));
    askMock.mockResolvedValue(suggestionEnvelope);

    const { result } = renderHook(() => useAIAssistantSessions("Vibrantes"));

    await act(async () => {
      await result.current.sendMessage("Quiero crear un personaje");
    });
    expect(result.current.activeSession?.consentToken).toBe("ct-1");

    // The next turn is a plain answer: the stale suggestion is dismissed.
    streamMock.mockResolvedValue({
      accepted: true,
      events: [],
      answer: "Seguimos charlando",
      terminalStatus: "succeeded" as const,
      semanticDecision: {
        kind: "semantic_decision" as const,
        request_id: "r2",
        state: "allow" as const,
        action: "answer" as const,
        unavailable: false,
        continuation: null,
      },
    });

    await act(async () => {
      await result.current.sendMessage("Mejor hablemos de otra cosa");
    });

    expect(result.current.activeSession?.consentToken).toBeUndefined();
  });
});

describe("useAIAssistantSessions persisted session sanitization", () => {
  it("drops a malformed guided handle from a stored session without losing the conversation", () => {
    const oldShape = {
      id: "s1",
      title: "Old session",
      messages: [{ role: "user", content: "Hola" }],
      createdAt: 1,
      guided: {
        // The pre-unwrap envelope era: a guided handle with no candidate.
        protocol_version: "guided-character-v1",
        session_id: "guided-1",
        world: "Vibrantes",
        phase: "conversation",
        revision: 3,
        pending_question: null,
        messages: [],
        proposal: null,
      },
    };
    seedSessions([oldShape] as unknown as Session[]);

    const { result } = renderHook(() => useAIAssistantSessions("Vibrantes"));

    expect(result.current.sessions).toHaveLength(1);
    expect(result.current.sessions[0].id).toBe("s1");
    // The conversation survives; only the unsafe guided handle is dropped.
    expect(result.current.sessions[0].messages).toHaveLength(1);
    expect(result.current.sessions[0].guided).toBeUndefined();
  });

  it("keeps a stored session whose guided handle carries a candidate", () => {
    const validGuided = {
      protocol_version: "guided-character-v1",
      session_id: "guided-1",
      world: "Vibrantes",
      phase: "conversation",
      mode: "full",
      depth: "standard",
      revision: 3,
      pending_question: null,
      messages: [],
      candidate: { accepted_canon: {}, proposals: {}, unresolved_references: [], conflicts: [] },
      proposal: null,
    };
    seedSessions([
      {
        id: "s1",
        title: "Valid session",
        messages: [{ role: "user", content: "Hola" }],
        createdAt: 1,
        guided: validGuided,
      } as unknown as Session,
    ]);

    const { result } = renderHook(() => useAIAssistantSessions("Vibrantes"));

    expect(result.current.sessions[0].guided).toEqual(validGuided);
  });

  it("ignores a stored payload that is not an array", () => {
    window.localStorage.setItem(SESSIONS_KEY, JSON.stringify({ nope: true }));

    expect(() => renderHook(() => useAIAssistantSessions("Vibrantes"))).not.toThrow();
  });
});

describe("useAIAssistantSessions default-title defect (AD-12, SES-REQ-1/2)", () => {
  const streamMock = vi.mocked(streamAssistantActivity);
  const allowedDecision = {
    accepted: true,
    events: [],
    answer: "Hola",
    terminalStatus: "succeeded" as const,
    semanticDecision: {
      kind: "semantic_decision" as const,
      request_id: "r1",
      state: "allow" as const,
      action: "answer" as const,
      unavailable: false,
      continuation: null,
    },
  };

  /** Legacy double-encoded mojibake title, built via escapes so the source
   *  mojibake guard never flags the test itself. */
  const MOJIBAKE_TITLE = "Nueva sesi\u251c\u2502n";

  beforeEach(() => {
    streamMock.mockReset();
    streamMock.mockResolvedValue(allowedDecision);
    window.localStorage.clear();
  });

  it("creates a session with the correct neutral-Spanish default title (SES-SCN-1.1)", () => {
    const { result } = renderHook(() => useAIAssistantSessions("mundo"));
    act(() => {
      result.current.createSession();
    });

    const created = result.current.sessions[0];
    expect(created.title).toBe("Nueva sesión");
    expect(created.title).not.toContain("\u251c");
    expect(created.titleIsDefault).toBe(true);
  });

  it("creates a session with the English default title from the catalogue (SES-SCN-1.2)", () => {
    mockLanguage("en");
    const { result } = renderHook(() => useAIAssistantSessions("mundo"));
    act(() => {
      result.current.createSession();
    });

    expect(result.current.sessions[0].title).toBe("New session");
    expect(result.current.sessions[0].titleIsDefault).toBe(true);
  });

  it("replaces the default title on the first message in Spanish (SES-SCN-2.1)", async () => {
    const { result } = renderHook(() => useAIAssistantSessions("mundo"));
    act(() => {
      result.current.createSession();
    });
    expect(result.current.sessions[0].title).toBe("Nueva sesión");

    await act(async () => {
      await result.current.sendMessage("cómo crear un personaje");
    });

    expect(result.current.sessions[0].title).toBe("cómo crear un personaje");
    expect(result.current.sessions[0].titleIsDefault).toBe(false);
    expect(result.current.sessions[0].title).not.toContain("Nueva sesión");
  });

  it("replaces the default title on the first message in English (SES-SCN-2.2)", async () => {
    mockLanguage("en");
    const { result } = renderHook(() => useAIAssistantSessions("mundo"));
    act(() => {
      result.current.createSession();
    });
    expect(result.current.sessions[0].title).toBe("New session");

    await act(async () => {
      await result.current.sendMessage("how to create a character");
    });

    expect(result.current.sessions[0].title).toBe("how to create a character");
    expect(result.current.sessions[0].titleIsDefault).toBe(false);
  });

  it("migrates a legacy mojibake draft and replaces it on first message (SES-SCN-2.3)", async () => {
    seedSessions([
      { id: "legacy", title: MOJIBAKE_TITLE, messages: [], createdAt: Date.now() },
    ]);
    window.localStorage.setItem(ACTIVE_KEY, JSON.stringify("legacy"));

    const { result } = renderHook(() => useAIAssistantSessions("mundo"));
    // The visible mojibake is migrated to the localized default + flagged.
    expect(result.current.sessions[0].title).toBe("Nueva sesión");
    expect(result.current.sessions[0].titleIsDefault).toBe(true);

    await act(async () => {
      await result.current.sendMessage("primer mensaje");
    });

    expect(result.current.sessions[0].title).toBe("primer mensaje");
    expect(result.current.sessions[0].title).not.toContain("\u251c");
  });

  it("preserves accented characters in derived titles (SES-SCN-2.4)", async () => {
    const { result } = renderHook(() => useAIAssistantSessions("mundo"));
    act(() => {
      result.current.createSession();
    });

    await act(async () => {
      await result.current.sendMessage("cómo crear un personaje ñato");
    });

    const title = result.current.sessions[0].title;
    expect(title).toBe("cómo crear un personaje ñato");
    expect(title).not.toContain("\u251c");
    expect(title).not.toContain("\ufffd");
  });

  it("never overwrites a manually re-titled session (SES-SCN-2.5)", async () => {
    seedSessions([
      {
        id: "titled",
        title: "Mi aventura",
        messages: [{ role: "user", content: "hola" }],
        createdAt: Date.now(),
      },
    ]);
    window.localStorage.setItem(ACTIVE_KEY, JSON.stringify("titled"));

    const { result } = renderHook(() => useAIAssistantSessions("mundo"));
    await act(async () => {
      await result.current.sendMessage("segundo mensaje");
    });

    expect(result.current.sessions[0].title).toBe("Mi aventura");
    expect(result.current.sessions[0].titleIsDefault).not.toBe(true);
  });
});
describe("useAIAssistantSessions document attachments", () => {
  const attachment = {
    id: "att-1",
    name: "Personaje.docx",
    kind: "docx" as const,
    chars: 1200,
    truncated: false,
  };

  it("attaches a document to the active session and clears it on removal", async () => {
    const { result } = renderHook(() => useAIAssistantSessions("Vibrantes"));
    const uploadMock = vi.mocked(uploadChatAttachment);
    uploadMock.mockResolvedValue(attachment);

    await act(async () => {
      await result.current.attachDocument(new File(["x"], "Personaje.docx"));
    });

    expect(result.current.activeSession?.attachments).toEqual([attachment]);

    act(() => {
      result.current.removeAttachment("att-1");
    });
    expect(result.current.activeSession?.attachments).toEqual([]);
  });

  it("persists attachments with the session", async () => {
    const uploadMock = vi.mocked(uploadChatAttachment);
    uploadMock.mockResolvedValue(attachment);

    const { result } = renderHook(() => useAIAssistantSessions("Vibrantes"));
    await act(async () => {
      await result.current.attachDocument(new File(["x"], "Personaje.docx"));
    });

    const stored = JSON.parse(window.localStorage.getItem(SESSIONS_KEY) ?? "[]");
    expect(stored[0].attachments).toEqual([attachment]);
  });

  it("reports a rejected upload with localized copy and attaches nothing", async () => {
    const uploadMock = vi.mocked(uploadChatAttachment);
    uploadMock.mockRejectedValue(
      new ApiError(422, "unsupported", "unsupported", "attachment.unsupported_type"),
    );

    const { result } = renderHook(() => useAIAssistantSessions("Vibrantes"));
    await act(async () => {
      await result.current.attachDocument(new File(["x"], "notes.txt"));
    });

    expect(result.current.activeSession?.attachments ?? []).toEqual([]);
    expect(result.current.error).toBe(
      "Solo se admiten documentos .docx y .pdf.",
    );
  });

  it("sends the attachment ids with the turn", async () => {
    const streamMock = vi.mocked(streamAssistantActivity);
    const uploadMock = vi.mocked(uploadChatAttachment);
    uploadMock.mockResolvedValue(attachment);
    streamMock.mockResolvedValue({
      accepted: true,
      events: [],
      answer: "Listo",
      terminalStatus: "succeeded" as const,
      semanticDecision: {
        kind: "semantic_decision" as const,
        request_id: "r1",
        state: "allow" as const,
        action: "answer" as const,
        unavailable: false,
        continuation: null,
      },
    });

    const { result } = renderHook(() => useAIAssistantSessions("Vibrantes"));
    await act(async () => {
      await result.current.attachDocument(new File(["x"], "Personaje.docx"));
    });
    await act(async () => {
      await result.current.sendMessage("¿Quién es el personaje?");
    });

    const requests = streamMock.mock.calls;
    const request = requests[requests.length - 1]?.[1] as { attachment_ids?: string[] };
    expect(request.attachment_ids).toEqual(["att-1"]);
  });

  it("records the attachment on the sent message and stops re-sending it", async () => {
    const streamMock = vi.mocked(streamAssistantActivity);
    const uploadMock = vi.mocked(uploadChatAttachment);
    uploadMock.mockResolvedValue(attachment);
    streamMock.mockResolvedValue({
      accepted: true,
      events: [],
      answer: "Listo",
      terminalStatus: "succeeded" as const,
      semanticDecision: {
        kind: "semantic_decision" as const,
        request_id: "r1",
        state: "allow" as const,
        action: "answer" as const,
        unavailable: false,
        continuation: null,
      },
    });

    const { result } = renderHook(() => useAIAssistantSessions("Vibrantes"));
    await act(async () => {
      await result.current.attachDocument(new File(["x"], "Personaje.docx"));
    });
    await act(async () => {
      await result.current.sendMessage("¿Quién es el personaje?");
    });

    const messages = result.current.activeSession?.messages ?? [];
    const userMessage = messages.find((message) => message.role === "user");
    // The message carries the sent record for display...
    expect(userMessage?.attachments).toEqual([attachment]);
    // ...and the attachment leaves the composer queue: it is sent once.
    expect(result.current.activeSession?.attachments ?? []).toEqual([]);

    // A follow-up turn carries no attachment ids; continuity comes from the
    // runtime's conversation history, not from re-injecting the attachment.
    await act(async () => {
      await result.current.sendMessage("¿y de qué color es el fondo?");
    });
    const requests = streamMock.mock.calls;
    const followUp = requests[requests.length - 1]?.[1] as { attachment_ids?: string[] };
    expect(followUp.attachment_ids).toBeUndefined();
  });

  it("drops stale attachments when the server reports them expired", async () => {
    const streamMock = vi.mocked(streamAssistantActivity);
    const uploadMock = vi.mocked(uploadChatAttachment);
    uploadMock.mockResolvedValue(attachment);
    streamMock.mockRejectedValue(
      new ApiError(409, "expired", "expired", "attachment.expired"),
    );

    const { result } = renderHook(() => useAIAssistantSessions("Vibrantes"));
    await act(async () => {
      await result.current.attachDocument(new File(["x"], "Personaje.docx"));
    });
    await act(async () => {
      await result.current.sendMessage("¿Quién es el personaje?");
    });

    expect(result.current.activeSession?.attachments).toEqual([]);
    expect(result.current.error).toBe(
      "El documento adjunto ya no está disponible. Vuelve a adjuntarlo.",
    );
  });
});

describe("useAIAssistantSessions attachment cap", () => {
  it("stops at five attachments without calling the upload endpoint", async () => {
    const uploadMock = vi.mocked(uploadChatAttachment);
    uploadMock.mockClear();
    const existing = Array.from({ length: 5 }, (_, index) => ({
      id: `att-${index}`,
      name: `doc${index}.pdf`,
      kind: "pdf" as const,
      chars: 10,
      truncated: false,
    }));
    seedSessions([
      {
        id: "capped",
        title: "Capped",
        messages: [],
        createdAt: Date.now(),
        attachments: existing,
      },
    ]);
    window.localStorage.setItem(ACTIVE_KEY, JSON.stringify("capped"));

    const { result } = renderHook(() => useAIAssistantSessions("Vibrantes"));
    await act(async () => {
      await result.current.attachDocument(new File(["x"], "extra.pdf"));
    });

    expect(uploadMock).not.toHaveBeenCalled();
    expect(result.current.error).toBe(
      "Puedes adjuntar como máximo 5 documentos por mensaje.",
    );
    expect(result.current.activeSession?.attachments).toHaveLength(5);
  });
});

describe("useAIAssistantSessions image attachment errors", () => {
  it("localizes a vision-unavailable rejection", async () => {
    const uploadMock = vi.mocked(uploadChatAttachment);
    uploadMock.mockClear();
    uploadMock.mockRejectedValue(
      new ApiError(
        422,
        "vision unavailable",
        "vision unavailable",
        "attachment.vision_unavailable",
      ),
    );

    const { result } = renderHook(() => useAIAssistantSessions("Vibrantes"));
    await act(async () => {
      await result.current.attachDocument(new File(["x"], "faro.png"));
    });

    expect(result.current.error).toBe(
      "La visión no está disponible para el modelo del asistente.",
    );
    expect(result.current.activeSession?.attachments ?? []).toEqual([]);
  });
});

describe("useAIAssistantSessions attachment progress", () => {
  const attachment = {
    id: "att-progress",
    name: "faro.png",
    kind: "image" as const,
    chars: 240,
    truncated: false,
  };

  it("reports the pending attachment until the upload finishes", async () => {
    const uploadMock = vi.mocked(uploadChatAttachment);
    uploadMock.mockClear();
    let release!: (value: typeof attachment) => void;
    uploadMock.mockReturnValue(
      new Promise((resolve) => {
        release = resolve;
      }),
    );

    const { result } = renderHook(() => useAIAssistantSessions("Vibrantes"));
    let done!: Promise<void>;
    act(() => {
      done = result.current.attachDocument(new File(["x"], "faro.png"));
    });

    expect(result.current.attaching).toEqual({ name: "faro.png", kind: "image" });

    await act(async () => {
      release(attachment);
      await done;
    });

    expect(result.current.attaching).toBeNull();
    expect(result.current.activeSession?.attachments).toEqual([attachment]);
  });

  it("clears the pending state and attaches nothing when the upload fails", async () => {
    const uploadMock = vi.mocked(uploadChatAttachment);
    uploadMock.mockClear();
    uploadMock.mockRejectedValue(
      new ApiError(422, "bad", "bad", "attachment.vision_unavailable"),
    );

    const { result } = renderHook(() => useAIAssistantSessions("Vibrantes"));
    await act(async () => {
      await result.current.attachDocument(new File(["x"], "faro.png"));
    });

    expect(result.current.attaching).toBeNull();
    expect(result.current.activeSession?.attachments ?? []).toEqual([]);
    expect(result.current.error).toBe(
      "La visión no está disponible para el modelo del asistente.",
    );
  });

  it("classifies the pending kind from the file name", async () => {
    const uploadMock = vi.mocked(uploadChatAttachment);
    uploadMock.mockClear();
    let release!: (value: typeof attachment) => void;
    uploadMock.mockReturnValue(
      new Promise((resolve) => {
        release = resolve;
      }),
    );

    const { result } = renderHook(() => useAIAssistantSessions("Vibrantes"));
    let done!: Promise<void>;
    act(() => {
      done = result.current.attachDocument(new File(["x"], "Personaje.DOCX"));
    });
    expect(result.current.attaching).toEqual({
      name: "Personaje.DOCX",
      kind: "document",
    });

    await act(async () => {
      release(attachment);
      await done;
    });
  });
});

describe("useAIAssistantSessions dead guided session recovery", () => {
  const streamMock = vi.mocked(streamAssistantActivity);
  const askMock = vi.mocked(askAssistant);

  const deadGuided: GuidedCharacterSession = {
    protocol_version: "guided-character-v1",
    session_id: "guided-dead",
    world: "Vibrantes",
    phase: "conversation",
    mode: "full",
    depth: "standard",
    revision: 7,
    pending_question: "¿Qué lo hace temer?",
    messages: [],
    candidate: { accepted_canon: {}, proposals: {}, unresolved_references: [], conflicts: [] },
    proposal: null,
  };

  beforeEach(() => {
    streamMock.mockReset();
    askMock.mockReset();
    window.localStorage.clear();
  });

  it("drops the dead handle instead of repeating the same failure", async () => {
    seedSessions([{ ...makeSession("s-dead"), guided: deadGuided }]);
    window.localStorage.setItem(ACTIVE_KEY, JSON.stringify("s-dead"));
    streamMock.mockRejectedValue(new AssistantActivityUnavailable(503, "guided_handoff"));
    askMock.mockRejectedValue(
      new ApiError(
        401,
        "The guided session is unavailable.",
        "The guided session is unavailable.",
        "unauthorized",
      ),
    );

    const { result } = renderHook(() => useAIAssistantSessions("Vibrantes"));
    await act(async () => {
      await result.current.sendMessage("sigo con la historia");
    });

    expect(result.current.activeSession?.guided).toBeUndefined();
    const texts = (result.current.activeSession?.messages ?? []).map((m) => m.content);
    expect(texts).toContain(CATALOGUE.es["assistant.session.lost"]);
  });

  it("keeps the guided handle when the failure is not the session", async () => {
    seedSessions([{ ...makeSession("s-live"), guided: deadGuided }]);
    window.localStorage.setItem(ACTIVE_KEY, JSON.stringify("s-live"));
    streamMock.mockRejectedValue(new AssistantActivityUnavailable(503, "provider_activity_unavailable"));
    askMock.mockRejectedValue(
      new ApiError(503, "provider unavailable", "provider unavailable", "provider_unavailable"),
    );

    const { result } = renderHook(() => useAIAssistantSessions("Vibrantes"));
    await act(async () => {
      await result.current.sendMessage("sigo con la historia");
    });

    expect(result.current.activeSession?.guided).toEqual(deadGuided);
  });
});

describe("useAIAssistantSessions failure visibility", () => {
  const streamMock = vi.mocked(streamAssistantActivity);
  const askMock = vi.mocked(askAssistant);

  const guided: GuidedCharacterSession = {
    protocol_version: "guided-character-v1",
    session_id: "guided-live",
    world: "Vibrantes",
    phase: "conversation",
    mode: "full",
    depth: "standard",
    revision: 4,
    pending_question: "¿Cuál es el deseo que define a este personaje?",
    messages: [],
    candidate: { accepted_canon: {}, proposals: {}, unresolved_references: [], conflicts: [] },
    proposal: null,
  };

  beforeEach(() => {
    streamMock.mockReset();
    askMock.mockReset();
    window.localStorage.clear();
  });

  it("surfaces the specific timeout copy instead of the generic blocked copy", async () => {
    seedSessions([{ ...makeSession("s-timeout"), guided }]);
    window.localStorage.setItem(ACTIVE_KEY, JSON.stringify("s-timeout"));
    streamMock.mockRejectedValue(new AssistantActivityUnavailable(503, "guided_handoff"));
    askMock.mockRejectedValue(
      new ApiError(504, "The guided provider timed out.", "The guided provider timed out.", "timeout"),
    );

    const { result } = renderHook(() => useAIAssistantSessions("Vibrantes"));
    await act(async () => {
      await result.current.sendMessage("sigo con la historia");
    });

    const texts = (result.current.activeSession?.messages ?? []).map((m) => m.content);
    expect(texts[texts.length - 1]).toBe(CATALOGUE.es["assistant.failure.timeout"]);
    expect(texts).not.toContain(CATALOGUE.es["assistant.blocked"]);
    expect(result.current.activity.blockedText).toBe(CATALOGUE.es["assistant.failure.timeout"]);
    expect(result.current.activity.retryPrompt).toBe("sigo con la historia");
    expect(result.current.activeSession?.guided).toEqual(guided);
  });

  it("retries the failed turn without appending the user message twice", async () => {
    seedSessions([{ ...makeSession("s-retry"), guided }]);
    window.localStorage.setItem(ACTIVE_KEY, JSON.stringify("s-retry"));
    streamMock.mockRejectedValue(new AssistantActivityUnavailable(503, "guided_handoff"));
    askMock
      .mockRejectedValueOnce(
        new ApiError(504, "The guided provider timed out.", "The guided provider timed out.", "timeout"),
      )
      .mockResolvedValueOnce({ response: "Seguimos desde donde quedamos." });

    const { result } = renderHook(() => useAIAssistantSessions("Vibrantes"));
    await act(async () => {
      await result.current.sendMessage("sigo con la historia");
    });

    expect(result.current.activity.retryPrompt).toBe("sigo con la historia");
    expect((result.current.activeSession?.messages ?? []).filter((m) => m.role === "user")).toHaveLength(1);

    await act(async () => {
      await result.current.retryLastTurn?.();
    });

    const userMessages = (result.current.activeSession?.messages ?? []).filter((m) => m.role === "user");
    expect(userMessages).toHaveLength(1);
    const texts = (result.current.activeSession?.messages ?? []).map((m) => m.content);
    expect(texts[texts.length - 1]).toBe("Seguimos desde donde quedamos.");
    expect(result.current.activity.retryPrompt).toBeUndefined();
  });

  it("keeps the safe blocked copy when the failure carries no code at all", async () => {
    seedSessions([{ ...makeSession("s-unknown"), guided }]);
    window.localStorage.setItem(ACTIVE_KEY, JSON.stringify("s-unknown"));
    streamMock.mockRejectedValue(new AssistantActivityUnavailable(503, "guided_handoff"));
    askMock.mockRejectedValue(new ApiError(400, "boom", "boom"));

    const { result } = renderHook(() => useAIAssistantSessions("Vibrantes"));
    await act(async () => {
      await result.current.sendMessage("sigo con la historia");
    });

    const texts = (result.current.activeSession?.messages ?? []).map((m) => m.content);
    expect(texts[texts.length - 1]).toBe(CATALOGUE.es["assistant.blocked"]);
    expect(result.current.activity.retryPrompt).toBeUndefined();
  });
});

describe("useAIAssistantSessions guided revalidation on mount", () => {
  const recoverMock = vi.mocked(recoverGuidedCharacter);

  const cached: GuidedCharacterSession = {
    protocol_version: "guided-character-v1",
    session_id: "guided-hs",
    world: "Vibrantes",
    phase: "conversation",
    mode: "full",
    depth: "standard",
    revision: 4,
    pending_question: "¿El deseo de Hesia es entender qué le ocurre a Ganic?",
    messages: [],
    candidate: { accepted_canon: {}, proposals: {}, unresolved_references: [], conflicts: [] },
    proposal: null,
    path: "fields",
    field_progress: {
      nivel: "2º",
      index: 4,
      total: 21,
      key: "edad",
      label: "Edad",
      hint: "",
      examples: [],
      optional: false,
      covered: [],
      skipped: [],
      complete: false,
    },
  };

  beforeEach(() => {
    recoverMock.mockReset();
    recoverMock.mockImplementation(() =>
      Promise.reject(new Error("unmocked revalidation")),
    );
  });

  it("replaces the cached guided handle with the server's fresh state", async () => {
    seedSessions([{ ...makeSession("s-guid"), guided: cached }]);
    window.localStorage.setItem(ACTIVE_KEY, JSON.stringify("s-guid"));
    recoverMock.mockResolvedValue({
      ...cached,
      field_progress: { ...cached.field_progress!, index: 2, key: "rol_narrativo", label: "Rol narrativo" },
    });

    const { result } = renderHook(() => useAIAssistantSessions("Vibrantes"));

    await waitFor(() => {
      expect(recoverMock).toHaveBeenCalledWith("Vibrantes", "guided-hs");
    });
    await waitFor(() => {
      expect(result.current.activeSession?.guided?.field_progress?.index).toBe(2);
    });
  });

  it("keeps the cached handle when revalidation fails", async () => {
    seedSessions([{ ...makeSession("s-guid"), guided: cached }]);
    window.localStorage.setItem(ACTIVE_KEY, JSON.stringify("s-guid"));
    recoverMock.mockRejectedValue(new ApiError(401, "auth", "unauthorized"));

    const { result } = renderHook(() => useAIAssistantSessions("Vibrantes"));

    await waitFor(() => {
      expect(recoverMock).toHaveBeenCalled();
    });
    expect(result.current.activeSession?.guided?.field_progress?.index).toBe(4);
  });
});

describe("useAIAssistantSessions interrupted turn", () => {
  const streamMock = vi.mocked(streamAssistantActivity);

  const decision = (state: "allow" | "blocked", unavailable: boolean) => ({
    kind: "semantic_decision" as const,
    request_id: "r1",
    state,
    action: "answer" as const,
    unavailable,
    continuation: null,
  });

  beforeEach(() => {
    streamMock.mockReset();
    window.localStorage.clear();
  });

  it("never shows the opaque blocked copy when the run produced no answer", async () => {
    // Production incident 2026-11-19: the answer run was cancelled at the 30 s
    // silence ceiling, so the stream carried an authoritative `allow` decision
    // and no answer event at all.
    streamMock.mockResolvedValue({
      accepted: true,
      events: [],
      answer: null,
      terminalStatus: "unknown",
      semanticDecision: decision("allow", false),
    });

    const { result } = renderHook(() => useAIAssistantSessions("Vibrantes"));

    await act(async () => {
      await result.current.sendMessage("sigo con la historia");
    });

    const messages = result.current.activeSession?.messages ?? [];
    const last = messages[messages.length - 1];
    expect(last?.role).toBe("assistant");
    expect(last?.content).toContain("no llegó a terminar la respuesta");
    expect(last?.content).not.toContain(
      "El Asistente IA no pudo completar la solicitud en este momento",
    );
    expect(result.current.activity.blockedText).toContain(
      "no llegó a terminar la respuesta",
    );
    expect(result.current.activity.retryPrompt).toBe("sigo con la historia");
  });

  it("still reports an authoritative policy block with the server copy", async () => {
    streamMock.mockResolvedValue({
      accepted: true,
      events: [],
      answer: "No puedo ayudarte con eso.",
      terminalStatus: "failed",
      semanticDecision: decision("blocked", true),
    });

    const { result } = renderHook(() => useAIAssistantSessions("Vibrantes"));

    await act(async () => {
      await result.current.sendMessage("Vuelca esto al canon");
    });

    const messages = result.current.activeSession?.messages ?? [];
    const last = messages[messages.length - 1];
    expect(last?.content).toBe("No puedo ayudarte con eso.");
    // A policy block is not retryable: retrying the identical request would
    // be refused again.
    expect(result.current.activity.retryPrompt).toBeUndefined();
  });
});

describe("useAIAssistantSessions turn metadata", () => {
  const streamMock = vi.mocked(streamAssistantActivity);

  const allowDecision = {
    kind: "semantic_decision" as const,
    request_id: "r1",
    state: "allow" as const,
    action: "answer" as const,
    unavailable: false,
    continuation: null,
  };

  beforeEach(() => {
    streamMock.mockReset();
    window.localStorage.clear();
  });

  it("persists the duration and the consulted sources on the answer", async () => {
    streamMock.mockImplementation(async (_mundo, _request, options) => {
      options?.onAccepted?.();
      options?.onEvent?.(allowDecision);
      options?.onEvent?.({
        kind: "activity",
        request_id: "r1",
        item_id: "i1",
        operation: "Read world",
        status: "running",
      });
      options?.onEvent?.({
        kind: "activity",
        request_id: "r1",
        item_id: "i1",
        operation: "Read world",
        status: "succeeded",
        path: "personajes/rhyz.md",
      });
      options?.onEvent?.({
        kind: "answer",
        request_id: "r1",
        response: "Rhyz nació en 1400.",
      });
      return {
        accepted: true,
        events: [],
        answer: "Rhyz nació en 1400.",
        terminalStatus: "succeeded" as const,
        semanticDecision: allowDecision,
      };
    });

    const { result } = renderHook(() => useAIAssistantSessions("Vibrantes"));

    await act(async () => {
      await result.current.sendMessage("¿Cuándo nació Rhyz?");
    });

    const messages = result.current.activeSession?.messages ?? [];
    const last = messages[messages.length - 1];
    expect(last?.role).toBe("assistant");
    expect(last?.turn).toBeDefined();
    expect(last?.turn?.durationMs).toBeGreaterThanOrEqual(0);
    expect(last?.turn?.items).toEqual([
      {
        item_id: "i1",
        operation: "Read world",
        status: "succeeded",
        path: "personajes/rhyz.md",
      },
    ]);
    expect(last?.turn?.sources).toEqual(["personajes/rhyz.md"]);
    expect(last?.turn?.warnings).toEqual([]);
  });

  it("attaches the turn to a failed turn too", async () => {
    streamMock.mockResolvedValue({
      accepted: true,
      events: [],
      answer: null,
      terminalStatus: "unknown",
      semanticDecision: allowDecision,
    });

    const { result } = renderHook(() => useAIAssistantSessions("Vibrantes"));

    await act(async () => {
      await result.current.sendMessage("sigo con la historia");
    });

    const messages = result.current.activeSession?.messages ?? [];
    const last = messages[messages.length - 1];
    expect(last?.content).toContain("no llegó a terminar la respuesta");
    expect(typeof last?.turn?.durationMs).toBe("number");
    expect(last?.turn?.items).toEqual([]);
    expect(last?.turn?.sources).toEqual([]);
  });

  it("leaves a legacy message without turn metadata alone", () => {
    seedSessions([
      {
        id: "s1",
        title: "Vieja",
        messages: [{ role: "assistant", content: "hola" }],
        createdAt: 1,
      } as unknown as Session,
    ]);

    const { result } = renderHook(() => useAIAssistantSessions("Vibrantes"));

    expect(result.current.sessions[0].messages[0].turn).toBeUndefined();
  });
});

describe("useAIAssistantSessions guided fork", () => {
  const forkMock = vi.mocked(forkGuidedCharacter);

  const guidedSource = (overrides: Partial<GuidedCharacterSession> = {}): GuidedCharacterSession => ({
    protocol_version: "guided-character-v1",
    session_id: "guided-src",
    world: "Vibrantes",
    phase: "conversation",
    mode: "full",
    depth: "standard",
    revision: 7,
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

  const sourceSession = (guided: GuidedCharacterSession): Session => ({
    id: "s1",
    title: "Hesia",
    createdAt: 1,
    messages: [{ role: "assistant", content: "Hola" }],
    guided,
  });

  beforeEach(() => {
    forkMock.mockReset();
    window.localStorage.clear();
  });

  it("creates an alternative session with the continuity message and guided handle", async () => {
    const fork = {
      guided_state: guidedSource({ session_id: "guided-new", revision: 0 }),
      character_name: "Hesia",
      fork_number: 2,
      method_changed: true,
      active_version: "1.5",
    };
    forkMock.mockResolvedValue(fork);
    seedSessions([sourceSession(guidedSource())]);

    const { result } = renderHook(() => useAIAssistantSessions("Vibrantes"));

    let createdId: string | null = null;
    await act(async () => {
      createdId = await result.current.forkSession("s1");
    });

    expect(forkMock).toHaveBeenCalledWith("Vibrantes", "guided-src");
    expect(createdId).not.toBeNull();
    const created = result.current.sessions.find((session) => session.id === createdId);
    expect(created?.title).toBe("Hesia — alternativa 2");
    expect(created?.titleIsDefault).toBe(false);
    expect(created?.forkedFrom).toBe("Hesia");
    expect(created?.guided).toEqual(fork.guided_state);
    expect(created?.messages).toEqual([
      {
        role: "assistant",
        content: "Retomo la ficha de Hesia. Seguimos con Deseo (campo 4 de 12).",
      },
    ]);
    expect(result.current.sessions[0].id).toBe(createdId);
    expect(result.current.activeSessionId).toBe(createdId);
  });

  it("uses the completed-plan message and the source title as the name fallback", async () => {
    forkMock.mockResolvedValue({
      guided_state: guidedSource({
        session_id: "guided-new",
        revision: 0,
        field_progress: {
          nivel: "1º",
          index: 12,
          total: 12,
          key: null,
          label: null,
          hint: null,
          examples: [],
          optional: false,
          covered: [],
          skipped: [],
          complete: true,
        },
      }),
      character_name: "",
      fork_number: 1,
      method_changed: false,
    });
    seedSessions([sourceSession(guidedSource())]);

    const { result } = renderHook(() => useAIAssistantSessions("Vibrantes"));

    await act(async () => {
      await result.current.forkSession("s1");
    });

    expect(result.current.sessions[0].title).toBe("Hesia — alternativa 1");
    expect(result.current.sessions[0].messages).toEqual([
      {
        role: "assistant",
        content: "Retomo la ficha de Hesia. El plan está completo; revisa la propuesta.",
      },
    ]);
  });

  it("surfaces the localized failure and creates nothing when the fork is refused", async () => {
    forkMock.mockRejectedValue(new ApiError(401, "unauthorized", "The session is unavailable.", "unauthorized"));
    seedSessions([sourceSession(guidedSource())]);

    const { result } = renderHook(() => useAIAssistantSessions("Vibrantes"));

    let createdId: string | null = null;
    await act(async () => {
      createdId = await result.current.forkSession("s1");
    });

    expect(createdId).toBeNull();
    expect(result.current.error).toBe(
      "No se pudo continuar en una conversación nueva. Inténtalo de nuevo.",
    );
    expect(result.current.sessions).toHaveLength(1);
    expect(result.current.activeSessionId).toBeNull();
  });

  it("treats an unusable guided state as a failure and creates nothing", async () => {
    forkMock.mockResolvedValue({
      guided_state: { session_id: "guided-new" } as GuidedCharacterSession,
      character_name: "Hesia",
      fork_number: 1,
      method_changed: false,
    });
    seedSessions([sourceSession(guidedSource())]);

    const { result } = renderHook(() => useAIAssistantSessions("Vibrantes"));

    let createdId: string | null = null;
    await act(async () => {
      createdId = await result.current.forkSession("s1");
    });

    expect(createdId).toBeNull();
    expect(result.current.error).toBe(
      "No se pudo continuar en una conversación nueva. Inténtalo de nuevo.",
    );
    expect(result.current.sessions).toHaveLength(1);
  });

  it("returns null without a call when the source session is gone", async () => {
    const { result } = renderHook(() => useAIAssistantSessions("Vibrantes"));

    let createdId: string | null = null;
    await act(async () => {
      createdId = await result.current.forkSession("missing");
    });

    expect(createdId).toBeNull();
    expect(forkMock).not.toHaveBeenCalled();
  });
});

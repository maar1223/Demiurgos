import { useCallback, useEffect, useRef, useState } from "react";
import {
  AssistantActivityUnavailable,
  type AssistantActivityUnavailableReason,
  INCOMPLETE_EVIDENCE_WARNING,
  streamAssistantActivity,
} from "@/api/assistantActivity";
import type {
  AssistantActivityEvent,
  AssistantActivityEvidence,
  AssistantActivityItem,
  ChatAttachment,
  EditProposal,
  GuidedFlowEcho,
  GuidedCharacterSession,
  SemanticDecisionEvent,
} from "@/api/types";
import { ApiError } from "@/api/types";
import {
  acceptGuidedCharacterProposal,
  acceptGuidedConsent,
  declineGuidedConsent,
  forkGuidedCharacter,
  recoverGuidedCharacter,
  rejectGuidedCharacterProposal,
  serializeGuidedCharacter,
} from "@/api/guidedCharacter";
import type { GuidedMethodChoice } from "@/api/guidedCharacter";
import { askAssistant, rewindLastTurn as requestRewindLastTurn } from "@/api/wiki";
import { attachmentKindFromName, uploadChatAttachment } from "@/api/chatAttachments";
import { MAX_ATTACHMENTS_PER_TURN } from "@/api/chatAttachments";
import { localizeApiError } from "@/i18n/errors";
import {
  assistantFailureText,
  isRetryableAssistantFailure,
  mapSemanticDecision,
  semanticBlockedText,
  isUsableGuidedSession,
} from "@/lib/semanticIntent";
import { useAppLanguage } from "@/hooks/useAppLanguage";

/**
 * What a completed turn cost and consulted, persisted with the answer it
 * produced. ``undefined`` on messages written before this metadata existed, so
 * old conversations render no extra block and need no migration.
 */
export interface AssistantTurnMetadata {
  /** Wall-clock duration of the turn, on the same clock as the visible timer. */
  durationMs: number;
  /** Every tool operation the turn reported, in first-seen order. */
  items: AssistantActivityItem[];
  /** Paths the turn confirmed it read, already filtered by the event parser. */
  sources: string[];
  /** Sanitized warnings attached to this turn. */
  warnings: string[];
}

export interface Message {
  role: "user" | "assistant";
  content: string;
  /** Duration and consulted sources of the turn that produced this answer. */
  turn?: AssistantTurnMetadata;
  /**
   * Snapshot of the attachments sent WITH this user turn, kept for display in
   * the message. The conversation-level ``Session.attachments`` stays the
   * active set that is re-sent on follow-up turns (S1/S7); this record is
   * historical and survives removing the attachment from the active set.
   */
  attachments?: ChatAttachment[];
}

export interface PendingAttachment {
  name: string;
  kind: "image" | "document";
}

export interface Session {
  id: string;
  title: string;
  /**
   * Structural marker that the title is the localized default (AD-12): set on
   * creation, cleared when a derived title replaces it. Replaces the brittle
   * string-identity comparison (`title === "Nueva sesión"`) so automatic
   * replacement fires for ANY language and for legacy mojibake drafts.
   */
  titleIsDefault?: boolean;
  messages: Message[];
  createdAt: number;
  guided?: GuidedCharacterSession;
  pendingReview?: EditProposal;
  /**
   * One-shot token for a musing consent suggestion (REQ-GFC-08). Present only
   * while the user has neither accepted nor declined; sending another message
   * counts as "keep chatting" and dismisses it.
   */
  consentToken?: string;
  /** Server-resolved flow for the pending consent card (S1). */
  consentFlow?: GuidedFlowEcho;
  /** Documents attached to this conversation; re-sent until removed (S1/S7). */
  attachments?: ChatAttachment[];
  /**
   * Title of the conversation this one was continued from (S2). Additive and
   * local-only: legacy rows have no `forkedFrom` and render no lineage.
   */
  forkedFrom?: string;
}

const STORAGE_KEY = "demiurgos-ai-sessions";
const ACTIVE_SESSION_STORAGE_KEY = "demiurgos-ai-sessions-active";
const MAX_SESSION_TITLE_LENGTH = 40;

/**
 * Stable context key for world-agnostic assistant sessions (null-mundo, e.g.
 * the Taller de Ideas). The backend AI routes are mundo-scoped
 * (`/api/{mundo}/ai/ask`); this key is the frontend-side stable identity for
 * the global context and is sent as the mundo segment of those URLs.
 */
export const GLOBAL_ASSISTANT_CONTEXT = "ideas-global";

export interface AssistantActivityState {
  accepted: boolean;
  items: AssistantActivityItem[];
  status: "neutral" | "running" | "complete";
  warning: string | null;
  availability: "unknown" | "available" | "unavailable";
  availabilityReason?: AssistantActivityUnavailableReason;
  /** Fail-closed turn: the semantic decision was blocked, missing, or malformed. */
  blocked?: boolean;
  /** Specific localized copy for the blocked/alert banner, when known. */
  blockedText?: string;
  /** The prompt of a failed turn that can be safely retried without duplicating it. */
  retryPrompt?: string;
}

export interface AIAssistantSessionsResult {
  sessions: Session[];
  activeSession: Session | null;
  activeSessionId: string | null;
  isSending: boolean;
  error: string | null;
  activity: AssistantActivityState;
  evidence: AssistantActivityEvidence;
  createSession: () => void;
  switchSession: (id: string) => void;
  deleteSession: (id: string) => void;
  /** Continue a guided draft in a NEW conversation (S3/S4). Returns the new
   *  session id, or null when the source is gone or the server refused. */
  forkSession: (sessionId: string) => Promise<string | null>;
  sendMessage: (
    prompt: string,
    options?: {
      appendUser?: boolean;
      displayText?: string;
      guidedOverride?: GuidedCharacterSession;
      attachmentsOverride?: ChatAttachment[];
      displayAttachments?: ChatAttachment[];
      forceRetitle?: boolean;
    },
  ) => Promise<void>;
  /** True when the last user turn exists and no turn is in flight (S2). */
  canEditLast: boolean;
  /** Rewind the last turn on the server and remove it locally (S4/S8). */
  rewindLastTurn: () => Promise<{
    guided?: GuidedCharacterSession;
    wasFirst: boolean;
    wasChoice: boolean;
    displayAttachments: ChatAttachment[];
  } | null>;
  /** Replace the last turn with the edited text (S4). */
  editLastMessage: (prompt: string) => Promise<void>;
  /** Re-send the prompt of the last failed turn without appending it again. */
  retryLastTurn?: () => Promise<void>;
  attachDocument: (file: File) => Promise<void>;
  removeAttachment: (attachmentId: string) => void;
  /** The file currently uploading/analyzing, or null (S18). */
  attaching: PendingAttachment | null;
  resolveGuidedProposal: (accept: boolean) => Promise<void>;
  resolveGuidedConsent: (
    accept: boolean,
    method?: GuidedMethodChoice,
    path?: "explore" | "fields",
  ) => Promise<void>;
  requestGuidedReview?: () => Promise<EditProposal | null>;
  cancelSend: () => void;
}

const INITIAL_ACTIVITY: AssistantActivityState = {
  accepted: false,
  items: [],
  status: "neutral",
  warning: null,
  availability: "unknown",
};

function generateId(): string {
  return Date.now().toString(36) + Math.random().toString(36).slice(2, 8);
}

/**
 * Title values that identify a "default" session title across languages and
 * legacy persisted data. The double-encoded mojibake draft (the legacy
 * "Nueva sesion" default with the box-drawing lead bytes U+251C U+2502) is
 * written with escape sequences so the catalogue guard's mojibake scan never
 * flags the migration marker itself.
 */
const DEFAULT_TITLE_MARKERS = [
  "Nueva sesión",
  "Nueva sesi\u251c\u2502n",
  "New session",
];

function isDefaultTitle(title: string, titleIsDefault?: boolean): boolean {
  if (titleIsDefault === true) return true;
  return DEFAULT_TITLE_MARKERS.includes(title);
}

/**
 * Derive a session title from the first message. Unicode-aware: letters and
 * numbers from ANY script survive (accents included — SES-SCN-2.4), while
 * punctuation/emoji are stripped. An empty result falls back to the
 * localized default title.
 */
/** Index of the most recent user message, or -1 when the session is empty. */
function lastUserMessageIndex(messages: Message[]): number {
  for (let index = messages.length - 1; index >= 0; index -= 1) {
    if (messages[index].role === "user") return index;
  }
  return -1;
}

/**
 * The restored guided state is waiting on a server-owned choice card (path or
 * level), so editing that turn reopens the card instead of the textarea.
 */
function isGuidedChoiceState(guided: GuidedCharacterSession): boolean {
  if (guided.pending_kind === "level") return true;
  return guided.path === "" && guided.flow?.structure === "structured";
}

function truncateTitle(text: string, defaultTitle: string): string {
  const cleaned = text.replace(/[^\p{L}\p{N}\s]/gu, "").trim();
  if (cleaned.length === 0) return defaultTitle;
  return cleaned.length > MAX_SESSION_TITLE_LENGTH
    ? cleaned.slice(0, MAX_SESSION_TITLE_LENGTH) + "..."
    : cleaned;
}

/**
 * Migrate legacy persisted drafts whose title is a known default marker
 * (including the mojibake default) to the CURRENT locale's default title,
 * flagged structurally so automatic replacement fires on the first message.
 */
function migrateLegacyDefaultTitles(
  sessions: Session[],
  defaultTitle: string,
): Session[] {
  return sessions.map((session) =>
    session.titleIsDefault === true || !DEFAULT_TITLE_MARKERS.includes(session.title)
      ? session
      : { ...session, title: defaultTitle, titleIsDefault: true },
  );
}

function isRecordLike(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/**
 * Restore sessions defensively. The stored payload is untrusted: a non-array
 * value, a non-object entry, or a guided handle without the candidate the
 * sidebar dereferences must never survive into the render tree. A malformed
 * guided handle is dropped while the rest of the session (messages, title,
 * consent token) is preserved, so mount never crashes on an old shape.
 */
function loadSessions(): Session[] {
  try {
    const stored = localStorage.getItem(STORAGE_KEY);
    if (!stored) return [];
    const parsed: unknown = JSON.parse(stored);
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter(
        (value): value is Session =>
          isRecordLike(value) && typeof value.id === "string" && value.id.length > 0,
      )
      .map((session) => {
        if (session.guided === undefined || isUsableGuidedSession(session.guided)) {
          return session;
        }
        const { guided: _malformedGuided, ...rest } = session;
        return rest;
      });
  } catch {
    return [];
  }
}

function saveSessions(sessions: Session[]): void {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(sessions));
  } catch {
    // localStorage might be full — silently fail
  }
}

function loadActiveSessionId(): string | null {
  try {
    const stored = localStorage.getItem(ACTIVE_SESSION_STORAGE_KEY);
    if (!stored) return null;
    const parsed = JSON.parse(stored) as unknown;
    return typeof parsed === "string" && parsed.length > 0 ? parsed : null;
  } catch {
    return null;
  }
}

function saveActiveSessionId(id: string | null): void {
  try {
    if (id === null) {
      localStorage.removeItem(ACTIVE_SESSION_STORAGE_KEY);
    } else {
      localStorage.setItem(ACTIVE_SESSION_STORAGE_KEY, JSON.stringify(id));
    }
  } catch {
    // localStorage might be full — silently fail
  }
}

export function applyAssistantActivityEvent(
  current: AssistantActivityState,
  event: AssistantActivityEvent,
): AssistantActivityState {
  if (event.kind === "activity") {
    const existing = current.items.find((item) => item.item_id === event.item_id);
    if (!existing && event.status !== "running") return current;
    if (existing && existing.status !== "running" && event.status !== "running") {
      return current;
    }
    const nextItem = {
      item_id: event.item_id,
      operation: event.operation,
      status: event.status,
      ...(event.path ? { path: event.path } : {}),
      ...(event.warning ? { warning: event.warning } : {}),
    };
    return {
      ...current,
      accepted: true,
      availability: "available",
      status: event.status === "failed" ? "complete" : "running",
      warning: event.warning ?? current.warning,
      items: existing
        ? current.items.map((item) => (item.item_id === event.item_id ? nextItem : item))
        : [...current.items, nextItem],
    };
  }
  if (event.kind === "terminal") {
    return {
      ...current,
      accepted: true,
      availability: "available",
      status: "complete",
      warning: event.warning ?? current.warning,
    };
  }
  return { ...current, accepted: true, availability: "available" };
}

function activityEvidence(activity: AssistantActivityState): AssistantActivityEvidence {
  const sources = activity.items
    .filter((item) => item.status === "succeeded" && item.path)
    .map((item) => item.path as string);
  const warnings = activity.warning ? [activity.warning] : [];
  return {
    sources,
    warnings,
    status: warnings.length ? "incomplete" : sources.length ? "confirmed" : "neutral",
  };
}

/**
 * Manages AI assistant chat sessions with localStorage persistence.
 * Sessions are sorted newest-first. Each session has an id, title,
 * and a list of messages.
 */
export function useAIAssistantSessions(
  mundo?: string,
  section?: string,
  filePath?: string,
): AIAssistantSessionsResult {
  // World-agnostic sessions (mundo null/undefined) use the stable global
  // context key so the Taller de Ideas assistant never leaks into — nor is
  // polluted by — any mundo-scoped session.
  const contextMundo = mundo ?? GLOBAL_ASSISTANT_CONTEXT;
  const worldScoped = Boolean(mundo);
  const { language, t } = useAppLanguage();
  // Localized default session title (AD-12): correct in every language and
  // never the double-encoded mojibake literal.
  const defaultTitle = t("assistant.session.defaultTitle");
  // Legacy persisted drafts (including mojibake-default ones) are migrated to
  // the current locale's default and flagged so replacement fires on the
  // first message (SES-REQ-2).
  const [sessions, setSessions] = useState<Session[]>(() =>
    migrateLegacyDefaultTitles(loadSessions(), defaultTitle),
  );
  // Restore the last active session so the open conversation survives
  // remounts (the sidebar unmounts when the editor switches tabs). The
  // persisted id is validated against the sessions restored for this mount:
  // if it no longer exists (deleted or cleared storage) fall back to null —
  // never auto-pick a session the user did not have active. Sessions are
  // stored under a single global key (not per-context), so the active id is
  // scoped and validated consistently with how sessions are loaded.
  const [activeSessionId, setActiveSessionId] = useState<string | null>(() => {
    const persisted = loadActiveSessionId();
    return persisted !== null && sessions.some((s) => s.id === persisted)
      ? persisted
      : null;
  });
  const [isSending, setIsSending] = useState(false);
  const [attaching, setAttaching] = useState<PendingAttachment | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [activity, setActivity] = useState<AssistantActivityState>(INITIAL_ACTIVITY);
  const activityAbortRef = useRef<AbortController | null>(null);
  /** True only when the Author pressed stop, so an unmount/navigation abort
   *  never writes a "response stopped" marker into a hidden session. */
  const cancelRequestedRef = useRef(false);
  /** Prompt of the last failed turn; only set for causes a retry can fix. */
  const retryPromptRef = useRef<string | null>(null);

  // Persist sessions whenever they change
  useEffect(() => {
    saveSessions(sessions);
  }, [sessions]);

  // Persist the active session id whenever it changes; every create/switch/
  // delete/auto-create path flows through setActiveSessionId, and deleting
  // the active session sets it to null (removing the persisted id).
  useEffect(() => {
    saveActiveSessionId(activeSessionId);
  }, [activeSessionId]);

  useEffect(() => () => activityAbortRef.current?.abort(), []);

  /**
   * The sidebar keeps guided handles in `localStorage`, so a server-side change
   * never reached an open panel: the cached field progress survived a reload
   * and contradicted the server (2026-11-15). Revalidate each handle once per
   * revision; a failure keeps the cached copy and the next turn surfaces a lost
   * session. Revisions this client just received from a turn are already fresh
   * (`receivedGuidedRef`), so a normal turn never pays for an extra request.
   */
  const revalidatedGuidedRef = useRef<Set<string>>(new Set());
  const receivedGuidedRef = useRef<Set<string>>(new Set());
  useEffect(() => {
    if (!mundo) return;
    for (const session of sessions) {
      const guided = session.guided;
      if (!guided?.session_id) continue;
      const key = `${guided.session_id}:${guided.revision}`;
      if (
        revalidatedGuidedRef.current.has(key) ||
        receivedGuidedRef.current.has(key)
      ) {
        continue;
      }
      revalidatedGuidedRef.current.add(key);
      const sessionId = session.id;
      void recoverGuidedCharacter(mundo, guided.session_id)
        .then((fresh) => {
          setSessions((prev) =>
            prev.map((item) =>
              item.id === sessionId ? { ...item, guided: fresh } : item,
            ),
          );
        })
        .catch(() => {
          /* Keep the cached handle; a lost session surfaces on the next turn. */
        });
    }
  }, [mundo, sessions]);

  const activeSession = sessions.find((s) => s.id === activeSessionId) ?? null;

  const createSession = useCallback(() => {
    // A conversation that never received a message is not a real conversation:
    // reuse the existing empty draft instead of stacking empty default-title
    // entries every time the user taps "Nueva conversación" / "+ Nueva Sesión".
    const activeEmpty = activeSessionId
      ? sessions.find((s) => s.id === activeSessionId && s.messages.length === 0)
      : undefined;
    const existingEmpty = sessions.find((s) => s.messages.length === 0);
    const target = activeEmpty ?? existingEmpty;

    if (target) {
      // Focus the empty draft and drop any other empty drafts left behind so
      // empty conversations never accumulate in the history.
      setSessions(sessions.filter((s) => s.id === target.id || s.messages.length > 0));
      setActiveSessionId(target.id);
      setError(null);
      return;
    }

    const id = generateId();
    const session: Session = {
      id,
      title: defaultTitle,
      titleIsDefault: true,
      messages: [],
      createdAt: Date.now(),
    };
    setSessions([session, ...sessions]);
    setActiveSessionId(id);
    setError(null);
  }, [activeSessionId, sessions, defaultTitle]);

  const switchSession = useCallback((id: string) => {
    setActiveSessionId(id);
    setError(null);
  }, []);

  const deleteSession = useCallback((id: string) => {
    setSessions((prev) => prev.filter((s) => s.id !== id));
    setActiveSessionId((prev) => (prev === id ? null : prev));
  }, []);

  /**
   * S3/S4: continue a guided draft in a NEW conversation. The server copies the
   * draft, keeps the source untouched and answers at revision 0; the client
   * derives the title (`<name> — alternativa N`) and the continuity message and
   * focuses the new session. Any failure surfaces safe localized copy and
   * creates nothing.
   */
  const forkSession = useCallback(
    async (sessionId: string): Promise<string | null> => {
      const source = sessions.find((session) => session.id === sessionId);
      if (!source) return null;
      if (!source.guided || !mundo) {
        setError(t("assistant.fork.failed"));
        return null;
      }
      try {
        const fork = await forkGuidedCharacter(mundo, source.guided.session_id);
        if (!isUsableGuidedSession(fork.guided_state)) {
          setError(t("assistant.fork.failed"));
          return null;
        }
        const name = fork.character_name || source.title;
        const progress = fork.guided_state.field_progress;
        const content =
          progress && !progress.complete && progress.label
            ? t("assistant.fork.continueMessage", {
                name,
                field: progress.label,
                index: progress.index,
                total: progress.total,
              })
            : t("assistant.fork.continueComplete", { name });
        const id = generateId();
        const session: Session = {
          id,
          title: `${name} — alternativa ${fork.fork_number}`,
          titleIsDefault: false,
          messages: [{ role: "assistant", content }],
          createdAt: Date.now(),
          guided: fork.guided_state,
          forkedFrom: source.title,
        };
        setSessions((prev) => [session, ...prev]);
        setActiveSessionId(id);
        setError(null);
        return id;
      } catch {
        setError(t("assistant.fork.failed"));
        return null;
      }
    },
    [mundo, sessions, t],
  );

  const attachDocument = useCallback(
    async (file: File) => {
      setError(null);
      if ((activeSession?.attachments?.length ?? 0) >= MAX_ATTACHMENTS_PER_TURN) {
        setError(t("error.attachment.too_many"));
        return;
      }
      let attachment: ChatAttachment;
      // The upload can take seconds (vision analysis); surface it immediately.
      setAttaching({
        name: file.name || t("assistant.attach.unnamed"),
        kind: attachmentKindFromName(file.name || ""),
      });
      try {
        attachment = await uploadChatAttachment(contextMundo, file);
      } catch (err) {
        setError(
          err instanceof ApiError
            ? localizeApiError(err, t)
            : t("error.attachment.conversion_failed"),
        );
        return;
      } finally {
        setAttaching(null);
      }
      // Attaching before the first message opens the conversation: the
      // attachment belongs to it, so the session must exist first.
      let sessionId = activeSessionId;
      if (!sessionId) {
        const id = generateId();
        const session: Session = {
          id,
          title: defaultTitle,
          titleIsDefault: true,
          messages: [],
          createdAt: Date.now(),
        };
        setSessions((prev) => [session, ...prev]);
        setActiveSessionId(id);
        sessionId = id;
      }
      setSessions((prev) =>
        prev.map((s) =>
          s.id === sessionId
            ? { ...s, attachments: [...(s.attachments ?? []), attachment] }
            : s,
        ),
      );
    },
    [activeSession, activeSessionId, contextMundo, defaultTitle, t],
  );

  const removeAttachment = useCallback(
    (attachmentId: string) => {
      if (!activeSessionId) return;
      setSessions((prev) =>
        prev.map((s) =>
          s.id === activeSessionId
            ? {
                ...s,
                attachments: (s.attachments ?? []).filter(
                  (attachment) => attachment.id !== attachmentId,
                ),
              }
            : s,
        ),
      );
    },
    [activeSessionId],
  );

  const sendMessage = useCallback(
    async (
      prompt: string,
      options?: {
        appendUser?: boolean;
        displayText?: string;
        /** Restored guided state to use instead of the stale closure value. */
        guidedOverride?: GuidedCharacterSession;
        /** Active attachment set for the request (edit-last re-sends none). */
        attachmentsOverride?: ChatAttachment[];
        /** Historical attachments kept on the bubble for display only. */
        displayAttachments?: ChatAttachment[];
        /** Re-derive the title even when it is not the localized default. */
        forceRetitle?: boolean;
      },
    ) => {
      const trimmed = prompt.trim();
      if (!trimmed || isSending) return;
      const appendUser = options?.appendUser !== false;
      // A UI choice travels as the canonical token ("1"/"2"), but the chat
      // should read like the label the author actually clicked.
      const shown = options?.displayText?.trim() || trimmed;
      retryPromptRef.current = null;

      // Auto-create a session if none is active
      let sessionId = activeSessionId;
      if (!sessionId) {
        const id = generateId();
        const newSession: Session = {
          id,
          title: truncateTitle(shown, defaultTitle),
          messages: [],
          createdAt: Date.now(),
        };
        setSessions((prev) => [newSession, ...prev]);
        setActiveSessionId(id);
        sessionId = id;
      }

      const attachments = options?.attachmentsOverride ?? activeSession?.attachments ?? [];
      const displayedAttachments = options?.displayAttachments ?? attachments;
      const userMessage: Message = {
        role: "user",
        content: shown,
        ...(displayedAttachments.length > 0
          ? { attachments: [...displayedAttachments] }
          : {}),
      };

      // Add user message and update title on first message. A retry reuses the
      // failed turn's prompt, so it must not append (or re-title) again.
      if (appendUser) {
        setSessions((prev) =>
          prev.map((s) =>
            s.id === sessionId
              ? {
                  ...s,
                  messages: [...s.messages, userMessage],
                  // Sent once: the message keeps the record for display, and the
                  // attachment leaves the composer queue. Follow-up turns rely on
                  // the runtime's conversation history instead of re-injecting
                  // the attachment content on every message (S7/S20).
                  attachments: [],
                  // Structural default-title check: fires for every language
                  // and for legacy mojibake drafts (AD-12, SES-REQ-2).
                  title: options?.forceRetitle || isDefaultTitle(s.title, s.titleIsDefault)
                    ? truncateTitle(shown, defaultTitle)
                    : s.title,
                  titleIsDefault: false,
                  // Sending another message counts as "keep chatting": the
                  // pending suggestion is dismissed (REQ-GFC-06).
                  consentToken: undefined,
                  consentFlow: undefined,
                }
              : s,
          ),
        );
      }

      setIsSending(true);
      setError(null);
      setActivity(INITIAL_ACTIVITY);
      const controller = new AbortController();
      activityAbortRef.current = controller;
      cancelRequestedRef.current = false;
      let activityAccepted = false;
      let streamedAnswer: string | null = null;
      let semanticDecision: SemanticDecisionEvent | null = null;
      // The turn's own record of what it did. Same clock as the visible
      // ``ElapsedTime`` timer (wall clock), and the same reducer the live panel
      // uses, so the persisted block can never disagree with what was shown.
      const startedAt = Date.now();
      let turnActivity: AssistantActivityState = INITIAL_ACTIVITY;

      /** Server-owned intake questions render as a choice card, so persisting
       *  their prose would duplicate them once a user message follows (S6). */
      const isServerOwnedQuestion = (guided?: GuidedCharacterSession): boolean =>
        guided?.pending_kind === "path" || guided?.pending_kind === "level";

      const currentTurnMetadata = (): AssistantTurnMetadata => {
        const turnEvidence = activityEvidence(turnActivity);
        return {
          durationMs: Math.max(0, Date.now() - startedAt),
          items: turnActivity.items,
          sources: turnEvidence.sources,
          warnings: turnEvidence.warnings,
        };
      };

      const appendAssistantMessage = (content: string, guided?: GuidedCharacterSession) => {
        if (guided) {
          // Fresh from the server: the revalidation pass must not re-fetch it.
          receivedGuidedRef.current.add(
            `${guided.session_id}:${guided.revision}`,
          );
        }
        const assistantMessage: Message | null = isServerOwnedQuestion(guided)
          ? null
          : { role: "assistant", content, turn: currentTurnMetadata() };
        setSessions((prev) =>
          prev.map((s) =>
            s.id === sessionId
              ? {
                  ...s,
                  ...(assistantMessage ? { messages: [...s.messages, assistantMessage] } : {}),
                  ...(guided ? { guided } : {}),
                }
              : s,
          ),
        );
      };

      const guided = options?.guidedOverride ?? activeSession?.guided;
      const requestBody = {
        prompt: trimmed,
        session_id: sessionId ?? "",
        // section/filePath are world-scoped context: they only make sense for
        // mundo-scoped sessions and are omitted in the null-mundo (global)
        // context.
        ...(worldScoped && section ? { section } : {}),
        ...(worldScoped && filePath ? { file_path: filePath } : {}),
        ...(guided ? {
          guided_session_id: guided.session_id,
          guided_revision: guided.revision,
        } : {}),
        ...(attachments.length > 0
          ? { attachment_ids: attachments.map((attachment) => attachment.id) }
          : {}),
      };

      const legacyRequest = async (handoffToken?: string) => {
        // A guided handoff the streaming boundary already validated carries a
        // one-shot ticket: replaying it keeps ONE semantic run per turn.
        return askAssistant(
          contextMundo,
          handoffToken
            ? { ...requestBody, guided_handoff_token: handoffToken }
            : requestBody,
          controller.signal,
        );
      };

      const applySemanticOutcome = (outcome: ReturnType<typeof mapSemanticDecision>) => {
        if (outcome.kind === "review") {
          const assistantMessage: Message = { role: "assistant", content: outcome.text };
          setSessions((prev) =>
            prev.map((s) =>
              s.id === sessionId
                ? {
                    ...s,
                    messages: [...s.messages, assistantMessage],
                    guided: outcome.guided ?? s.guided,
                    pendingReview: outcome.proposal,
                  }
                : s,
            ),
          );
          return;
        }
        if (outcome.kind === "confirmation") {
          appendAssistantMessage(outcome.text, outcome.guided);
          return;
        }
        if (outcome.kind === "suggestion") {
          // Musing guided intent: no session is created server-side. Persist
          // the consent token so the chat renders the in-chat consent card;
          // the composer stays enabled (no guided session yet).
          setSessions((prev) =>
            prev.map((s) =>
              s.id === sessionId
                ? {
                    ...s,
                    consentToken: outcome.consentToken,
                    consentFlow: outcome.flow,
                  }
                : s,
            ),
          );
          return;
        }
        if (outcome.kind === "blocked") {
          appendAssistantMessage(outcome.text);
          setActivity((current) => ({
            ...current,
            blocked: true,
            status: "complete",
            availability: "unavailable",
            blockedText: outcome.text,
          }));
          return;
        }
        if (outcome.kind === "answer") {
          appendAssistantMessage(outcome.text, outcome.guided);
          return;
        }
        appendAssistantMessage(outcome.text);
      };

      const applyBlocked = (text: string, unavailable: boolean, retryPrompt?: string) => {
        appendAssistantMessage(text);
        setActivity((current) => ({
          ...current,
          accepted: true,
          blocked: true,
          availability: unavailable ? "unavailable" : current.availability,
          status: "complete",
          blockedText: text,
          ...(retryPrompt ? { retryPrompt } : {}),
        }));
      };

      /**
       * A guided continuation whose server-side session is gone answers 401
       * (`unauthorized`) or 409 (`revision_conflict`). Re-sending the same dead
       * handle would fail identically forever, so the client drops it and its
       * dependent state instead of rendering the opaque blocked copy again.
       */
      const isLostGuidedSession = (error: unknown): boolean =>
        Boolean(guided) &&
        error instanceof ApiError &&
        (error.code === "unauthorized" || error.code === "revision_conflict");

      const recoverFromLostGuided = () => {
        appendAssistantMessage(t("assistant.session.lost"));
        setSessions((prev) =>
          prev.map((s) =>
            s.id === sessionId
              ? {
                  ...s,
                  guided: undefined,
                  pendingReview: undefined,
                  consentToken: undefined,
                  consentFlow: undefined,
                }
              : s,
          ),
        );
        setActivity((current) => ({
          ...current,
          accepted: true,
          blocked: true,
          availability: "unavailable",
          status: "complete",
          blockedText: t("assistant.session.lost"),
        }));
      };

      try {
        const request = requestBody;
        const result = await streamAssistantActivity(contextMundo, request, {
          signal: controller.signal,
          onAccepted: () => {
            activityAccepted = true;
            setActivity((current) => ({
              ...current,
              accepted: true,
              availability: "available",
            }));
          },
          onEvent: (event) => {
            if (event.kind === "semantic_decision") semanticDecision = event;
            if (event.kind === "answer") streamedAnswer = event.response;
            // Accumulate the turn's own record with the same reducer the live
            // panel uses; React state is asynchronous and stale inside a turn.
            turnActivity = applyAssistantActivityEvent(turnActivity, event);
            setActivity((current) => applyAssistantActivityEvent(current, event));
          },
        });
        semanticDecision = semanticDecision ?? result.semanticDecision;
        streamedAnswer = result.answer ?? streamedAnswer;

        // The semantic decision is authoritative: answer text alone never grants
        // an outcome. Missing/malformed/out-of-contract decisions fail closed.
        const state = semanticDecision?.state ?? null;
        if (state === "allow" || state === "clarify") {
          if (streamedAnswer === null) {
            // An authoritative `allow` with no answer means the run never
            // produced one: the silence ceiling cut it, the provider
            // interrupted it, or the stream closed first. That is a transient
            // failure the author can retry, NOT a policy block — the opaque
            // fail-closed copy hid exactly this on 2026-11-19.
            applyBlocked(t("assistant.failure.interrupted"), true, trimmed);
          } else {
            appendAssistantMessage(streamedAnswer);
          }
        } else if (state === "blocked") {
          applyBlocked(
            streamedAnswer ?? semanticBlockedText(language),
            semanticDecision?.unavailable ?? true,
          );
        } else {
          // No decision at all, or a state that requires server-owned backing
          // the stream never delivered: unvalidatable output, retryable.
          applyBlocked(t("assistant.failure.invalidOutput"), true, trimmed);
        }
      } catch (err) {
        if (controller.signal.aborted) {
          // Only a user-initiated stop leaves a marker. An unmount or a session
          // switch aborts too, but it must not write into a hidden session.
          if (cancelRequestedRef.current) {
            appendAssistantMessage(t("assistant.cancelled"));
          }
          return;
        }
        const dropStaleAttachments = (error: ApiError): void => {
          // The turn never ran: drop the stale references and tell the author
          // to re-attach, instead of leaving every later send broken.
          setSessions((prev) =>
            prev.map((s) =>
              s.id === sessionId ? { ...s, attachments: [] } : s,
            ),
          );
          setError(localizeApiError(error, t));
        };
        if (err instanceof ApiError && err.code?.startsWith("attachment.")) {
          dropStaleAttachments(err);
          return;
        }
        if (err instanceof AssistantActivityUnavailable && !activityAccepted) {
          setActivity({
            ...INITIAL_ACTIVITY,
            availability: "unavailable",
            availabilityReason: err.reasonCode,
          });
          try {
            const result = await legacyRequest(err.handoffToken);
            applySemanticOutcome(mapSemanticDecision(result, language));
          } catch (legacyError) {
            // The legacy fallback can also reject the turn for a stale id;
            // handle it the same way instead of faking a blocked answer.
            if (
              legacyError instanceof ApiError &&
              legacyError.code?.startsWith("attachment.")
            ) {
              dropStaleAttachments(legacyError);
              return;
            }
            if (isLostGuidedSession(legacyError)) {
              recoverFromLostGuided();
              return;
            }
            const retryable = isRetryableAssistantFailure(legacyError);
            if (retryable) retryPromptRef.current = trimmed;
            applyBlocked(
              assistantFailureText(legacyError, language),
              true,
              retryable ? trimmed : undefined,
            );
          }
        } else if (
          streamedAnswer !== null &&
          (semanticDecision?.state === "allow" || semanticDecision?.state === "clarify")
        ) {
          setActivity((current) => ({
            ...current,
            warning: INCOMPLETE_EVIDENCE_WARNING,
            status: "complete",
          }));
          // The persisted record must carry the same warning the panel showed.
          turnActivity = {
            ...turnActivity,
            warning: INCOMPLETE_EVIDENCE_WARNING,
            status: "complete",
          };
          appendAssistantMessage(streamedAnswer);
        } else if (isLostGuidedSession(err)) {
          recoverFromLostGuided();
        } else {
          const retryable = isRetryableAssistantFailure(err);
          if (retryable) retryPromptRef.current = trimmed;
          applyBlocked(
            assistantFailureText(err, language),
            true,
            retryable ? trimmed : undefined,
          );
        }
      } finally {
        if (activityAbortRef.current === controller) activityAbortRef.current = null;
        cancelRequestedRef.current = false;
        setIsSending(false);
      }
    },
    [activeSession, activeSessionId, isSending, mundo, contextMundo, section, filePath, language, defaultTitle, t],
  );

  const resolveGuidedProposal = useCallback(async (accept: boolean) => {
    if (!activeSession?.guided?.proposal || !activeSessionId) return;
    const guided = activeSession.guided;
    const proposal = guided.proposal;
    if (!proposal) return;
    const proposalKey = proposal.key;
    const action = accept ? acceptGuidedCharacterProposal : rejectGuidedCharacterProposal;
    const next = await action(contextMundo, guided.session_id, guided.revision, proposalKey);
    setSessions((prev) => prev.map((session) => (
      session.id === activeSessionId ? { ...session, guided: next } : session
    )));
  }, [activeSession, activeSessionId, contextMundo]);

  const resolveGuidedConsent = useCallback(async (
    accept: boolean,
    method?: GuidedMethodChoice,
    path?: "explore" | "fields",
  ) => {
    const token = activeSession?.consentToken;
    if (!token || !activeSessionId) return;
    try {
      if (accept) {
        // Accepting IS the imperative: the server opens the deferred guided
        // continuation with no second Hermes run. The endpoint answers with a
        // semantic decision envelope; the bare session lives in `guided_state`.
        // Normalize once, at this boundary, so `session.guided` is ALWAYS a
        // bare session (or undefined) — never the envelope. A legacy server
        // answering with the bare session directly is still admitted; anything
        // malformed is dropped instead of being stored as `guided`.
        const flowId = activeSession?.consentFlow?.flow_id;
        const envelope = flowId
          ? await acceptGuidedConsent(contextMundo, token, method, flowId, path)
          : method
            ? await acceptGuidedConsent(contextMundo, token, method, undefined, path)
            : await acceptGuidedConsent(contextMundo, token, undefined, undefined, path);
        // Validate the unwrapped value too: a present-but-malformed
        // `guided_state` must not be stored either, so this boundary stays
        // symmetric with loadSessions instead of trusting the server's type.
        const unwrapped = envelope.guided_state ?? envelope;
        const guided = isUsableGuidedSession(unwrapped) ? unwrapped : undefined;
        // The consent click opens the guided continuation; its first question
        // lives in `guided.pending_question`, not in the top-level message list.
        // Append it once so the live chat does not sit empty after accepting.
        const firstGuidedQuestion =
          guided && guided.phase === "conversation"
          && guided.pending_kind !== "path" && guided.pending_kind !== "level"
            ? guided.pending_question?.trim()
            : undefined;
        setSessions((prev) =>
          prev.map((session) =>
            session.id === activeSessionId
              ? {
                  ...session,
                  guided,
                  consentToken: undefined,
                  consentFlow: undefined,
                  messages: firstGuidedQuestion
                    ? [...session.messages, { role: "assistant", content: firstGuidedQuestion }]
                    : session.messages,
                }
              : session,
          ),
        );
      } else {
        await declineGuidedConsent(contextMundo, token);
        setSessions((prev) =>
          prev.map((session) =>
            session.id === activeSessionId
              ? { ...session, consentToken: undefined, consentFlow: undefined }
              : session,
          ),
        );
      }
      setError(null);
    } catch (err) {
      // A consent token is short-lived and in-memory: after a restart or TTL
      // expiry the server answers 422. Keeping the dead card makes every click
      // fail with a generic error, so clear it and tell the Author to resend.
      if (err instanceof ApiError && (err.status === 422 || err.code === "invalid_input")) {
        setSessions((prev) =>
          prev.map((session) =>
            session.id === activeSessionId
              ? { ...session, consentToken: undefined, consentFlow: undefined }
              : session,
          ),
        );
        setError(t("assistant.consent.expired"));
        return;
      }
      // Fail closed: keep the suggestion and surface the specific safe copy.
      setError(assistantFailureText(err, language));
    }
  }, [activeSession, activeSessionId, contextMundo, language, t]);

  const canEditLast = Boolean(
    activeSession?.messages.some((message) => message.role === "user"),
  ) && !isSending;

  /**
   * Rewind the last turn on the server and remove it locally. Server memory is
   * the authority (chat: last exchange; guided: the one-step snapshot), so the
   * edited replacement never competes with a stale turn.
   */
  const rewindLastTurn = useCallback(async () => {
    if (!activeSessionId || isSending) return null;
    const messages = activeSession?.messages ?? [];
    const lastUserIndex = lastUserMessageIndex(messages);
    if (lastUserIndex < 0) return null;
    const lastUser = messages[lastUserIndex];
    const guided = activeSession?.guided;
    const result = await requestRewindLastTurn(contextMundo ?? "", {
      prompt: lastUser.content,
      session_id: activeSessionId,
      ...(guided
        ? {
            guided_session_id: guided.session_id,
            base_revision: guided.revision,
          }
        : {}),
    });
    const restoredGuided = result.guided_state;
    const wasFirst = lastUserIndex === 0;
    setSessions((prev) =>
      prev.map((session) =>
        session.id === activeSessionId
          ? {
              ...session,
              messages: session.messages.slice(0, lastUserIndex),
              ...(restoredGuided ? { guided: restoredGuided } : {}),
              pendingReview: undefined,
              consentToken: undefined,
              consentFlow: undefined,
              ...(wasFirst ? { title: defaultTitle, titleIsDefault: true } : {}),
            }
          : session,
      ),
    );
    return {
      guided: restoredGuided,
      wasFirst,
      wasChoice: restoredGuided ? isGuidedChoiceState(restoredGuided) : false,
      displayAttachments: lastUser.attachments ?? [],
    };
  }, [activeSession, activeSessionId, contextMundo, defaultTitle, isSending]);

  /** Replace the last turn with the edited text (guided free-text or chat). */
  const editLastMessage = useCallback(
    async (prompt: string) => {
      const trimmed = prompt.trim();
      if (!trimmed || isSending) return;
      try {
        const rewound = await rewindLastTurn();
        if (!rewound) return;
        // A path/level turn reopened its choice card: nothing to re-send.
        if (rewound.wasChoice) return;
        await sendMessage(trimmed, {
          guidedOverride: rewound.guided,
          attachmentsOverride: [],
          displayAttachments: rewound.displayAttachments,
          forceRetitle: rewound.wasFirst,
        });
      } catch (err) {
        setError(err instanceof ApiError ? localizeApiError(err, t) : null);
      }
    },
    [isSending, rewindLastTurn, sendMessage, t],
  );

  const requestGuidedReview = useCallback(async (partial = false) => {
    const guided = activeSession?.guided;
    if (!guided || !activeSessionId) return null;
    const proposal = await serializeGuidedCharacter(contextMundo, guided.session_id, guided.revision, partial);
    setSessions((prev) => prev.map((session) => (
      session.id === activeSessionId ? { ...session, pendingReview: proposal } : session
    )));
    return proposal;
  }, [activeSession, activeSessionId, contextMundo]);

  const cancelSend = useCallback(() => {
    const controller = activityAbortRef.current;
    if (!controller) return;
    cancelRequestedRef.current = true;
    controller.abort();
  }, []);

  /** Re-send the failed prompt without appending a second user message. */
  const retryLastTurn = useCallback(async () => {
    const prompt = retryPromptRef.current;
    if (!prompt || isSending) return;
    await sendMessage(prompt, { appendUser: false });
  }, [isSending, sendMessage]);

  return {
    sessions,
    activeSession,
    activeSessionId,
    isSending,
    error,
    activity,
    evidence: activityEvidence(activity),
    createSession,
    switchSession,
    deleteSession,
    forkSession,
    sendMessage,
    canEditLast,
    rewindLastTurn,
    editLastMessage,
    retryLastTurn,
    attachDocument,
    removeAttachment,
    attaching,
    resolveGuidedProposal,
    resolveGuidedConsent,
    requestGuidedReview,
    cancelSend,
  };
}

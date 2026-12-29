import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { cn } from "@/lib/utils";
import { Icon } from "@/components/atoms/Icon";
import { GuidedChoiceCard } from "@/components/molecules/GuidedChoiceCard";
import { Spinner } from "@/components/atoms/Spinner";
import { ElapsedTime } from "@/components/atoms/ElapsedTime";
import { MarkdownBody } from "@/components/organisms/MarkdownViewer";
import { ConfirmDialog } from "@/components/organisms/ConfirmDialog";
import {
  INCOMPLETE_EVIDENCE_WARNING,
  NEUTRAL_EVIDENCE_WARNING,
} from "@/api/assistantActivity";
import { useAIAssistantSessions } from "@/hooks/useAIAssistantSessions";
import { GLOBAL_ASSISTANT_CONTEXT } from "@/hooks/useAIAssistantSessions";
import type { AssistantTurnMetadata } from "@/hooks/useAIAssistantSessions";
import { chatAttachmentThumbnailUrl } from "@/api/chatAttachments";
import { fetchPendingEdits } from "@/api/assistantEdits";
import {
  fetchStructureProposals,
  type StructureProposal,
} from "@/api/structureProposals";
import { useAppLanguage } from "@/hooks/useAppLanguage";
import type { TFunction } from "@/i18n/messages";
import { semanticBlockedText } from "@/lib/semanticIntent";
import type {
  AssistantRecoveryStatus,
  AssistantSettingsStatus,
  EditProposal,
  GuidedFlowEcho,
  GuidedMethodOption,
} from "@/api/types";
import { getAssistantSettings } from "@/api/assistantSettings";
import {
  getAssistantRecoveryStatus,
  restartAssistant,
} from "@/api/assistantRecovery";
import type { GuidedMethodChoice } from "@/api/guidedCharacter";
import { getGuidedMethods } from "@/api/methodologies";
import { useWhisper } from "@/hooks/useWhisper";

/* ------------------------------------------------------------------ */
/*  Types & Constants                                                  */
/* ------------------------------------------------------------------ */

interface AIAssistantSidebarProps {
  /** World-scoped context. Omit (or pass null/undefined) for world-agnostic
   *  sessions such as the Taller de Ideas — the hook then uses the stable
   *  global context key `ideas-global`. */
  mundo?: string;
  section?: string;
  filePath?: string;
  /** The assistant proposed a ficha edit this turn: open its Diff. */
  onEditProposal?: (proposal: EditProposal) => void;
  onGuidedReview?: (proposal: EditProposal) => void | Promise<void>;
  /** The assistant proposed a structural (folder/move) plan: review it. */
  onStructureProposal?: (proposal: StructureProposal) => void;
  /** Bump to re-fetch pending structural proposals after apply/reject/undo. */
  structureRefreshKey?: number;
  /** Bump to re-fetch the pending ficha-edit proposals inbox. */
  editsRefreshKey?: number;
  /** Reports the pending ficha-edit proposal count for the tab badge. */
  onPendingEditsCount?: (count: number) => void;
  /** Reports whether a response is in flight, so the editor shell can hold the
   *  panel open while the answer streams. */
  onBusyChange?: (busy: boolean) => void;
}

type Screen = "chat" | "history" | "proposals";

const SAFE_SOURCE_ROOTS = new Set([
  "lore",
  "personajes",
  "referencias",
  "media",
]);
const SAFE_ACTIVITY_WARNINGS = new Set([
  INCOMPLETE_EVIDENCE_WARNING,
  NEUTRAL_EVIDENCE_WARNING,
]);

// The live panel is a per-turn surface only: once the answer arrives, the same
// information lives in the collapsed block under that answer.
const ACTIVITY_EVIDENCE_UI_ENABLED = true;

// Voice input is paused until a transcription backend exists: the microphone
// button is hidden, while the recorder hook and its copy stay in place so it
// can be enabled again by flipping this flag.
const VOICE_INPUT_UI_ENABLED = false;

// The launcher restarts the Hermes gateway in the background, so a gateway
// reported down can come back while this panel stays open. Re-check on a slow
// interval (and when the window regains focus) so the "not running" banner
// never outlives the outage it describes.
const HEALTH_RECHECK_MS = 10_000;

function isSafeEvidencePath(value: string): boolean {
  if (!value || value.includes("\\") || value.startsWith("/")) return false;
  const parts = value.split("/");
  return (
    SAFE_SOURCE_ROOTS.has(parts[0]) &&
    parts.every((part) => part && part !== "." && part !== ".." && !part.startsWith("."))
  );
}

function safeActivityWarning(value: string | undefined): string | null {
  return value && SAFE_ACTIVITY_WARNINGS.has(value) ? value : null;
}

function activityStatusLabel(
  status: "running" | "succeeded" | "failed",
  t: TFunction,
): string {
  if (status === "running") return t("assistant.activity.status.running");
  if (status === "succeeded") return t("assistant.activity.status.succeeded");
  return t("assistant.activity.status.failed");
}

function activityOperationLabel(
  operation: "Search world" | "Read world" | "World context",
  t: TFunction,
): string {
  if (operation === "Search world") return t("assistant.activity.operation.searchWorld");
  if (operation === "World context") return t("assistant.activity.operation.worldContext");
  if (operation === "Read world") return t("assistant.activity.operation.readWorld");
  return t("assistant.activity.operation.worldActivity");
}

/** Operation the backend uses for the fichas it injects into the prompt. */
const WORLD_CONTEXT_OPERATION = "World context";

interface ConfirmedActivityItem {
  operation: string;
  status: string;
  path?: string;
}

/**
 * Split the confirmed paths by who read them: the graph tools the model called
 * versus the fichas the backend pasted into the prompt. Counting both as
 * "consultó fuentes" overstates what the model did; hiding the injected ones
 * understates what actually grounded the answer.
 */
function splitConfirmedSources(items: ConfirmedActivityItem[]): {
  toolCalls: number;
  context: string[];
} {
  return {
    // A tool call never carries a path: Hermes reports the tool name and its
    // outcome, never the result payload. Counting paths here would always read
    // as zero, so the honest number is how many calls succeeded.
    toolCalls: items.filter(
      (item) =>
        item.operation !== WORLD_CONTEXT_OPERATION && item.status === "succeeded",
    ).length,
    context: items
      .filter(
        (item) =>
          item.status === "succeeded" &&
          item.operation === WORLD_CONTEXT_OPERATION &&
          typeof item.path === "string" &&
          isSafeEvidencePath(item.path),
      )
      .map((item) => item.path as string),
  };
}

/* ------------------------------------------------------------------ */
/*  Date helper                                                        */
/* ------------------------------------------------------------------ */

function formatDate(ts: number, language: "es" | "en"): string {
  const d = new Date(ts);
  const day = d.getDate();
  const months =
    language === "en"
      ? ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
      : ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];
  return `${day} ${months[d.getMonth()]} ${d.getFullYear()}`;
}

/* ================================================================== */
/*  ChatScreen                                                         */
/* ================================================================== */

interface ChatScreenProps {
  mundo?: string;
  section?: string;
  filePath?: string;
  activeSession: ReturnType<typeof useAIAssistantSessions>["activeSession"];
  isSending: boolean;
  error: string | null;
  activity: ReturnType<typeof useAIAssistantSessions>["activity"];
  evidence: ReturnType<typeof useAIAssistantSessions>["evidence"];
  sendMessage: (prompt: string, options?: { displayText?: string }) => void;
  /** Abort the turn currently streaming (the server also stops the run). */
  cancelSend: () => void;
  retryLastTurn?: () => Promise<void>;
  attachDocument: (file: File) => Promise<void>;
  removeAttachment: (attachmentId: string) => void;
  attaching: ReturnType<typeof useAIAssistantSessions>["attaching"];
  whisperStatus: ReturnType<typeof useWhisper>["status"];
  whisperIsRecording: boolean;
  whisperIsTranscribing: boolean;
  whisperStartRecording: () => void;
  whisperStopRecording: () => void;
  whisperError: string | null;
  onHistoryClick: () => void;
  onNewChat: () => void;
  /** Pending ficha-edit proposals count, for the header trigger. */
  pendingEditCount: number;
  /** Switch the panel to the full-panel pending proposals screen. */
  onProposalsClick: () => void;
  resolveGuidedProposal: (accept: boolean) => Promise<void>;
  resolveGuidedConsent: (
    accept: boolean,
    method?: GuidedMethodChoice,
    path?: "explore" | "fields",
  ) => Promise<void>;
  /** Eligible character-creation methods for THIS session (S4/S6). */
  guidedMethods: GuidedMethodOption[];
  /** The world's eligible legacy activation, preselected; null = factory. */
  guidedMethodDefault: { skill_id: string; version: string } | null;
  /** Server-resolved flow for the pending consent card (S1). */
  consentFlow?: GuidedFlowEcho;
  requestGuidedReview?: (partial?: boolean) => Promise<EditProposal | null>;
  onGuidedReview?: (proposal: EditProposal) => void | Promise<void>;
  /** S3/S7: continue the active guided draft in a new conversation. */
  forkSession: (sessionId: string) => Promise<string | null>;
  /** Pending structural proposals (folder creation / file moves). */
  structureProposals: StructureProposal[];
  onStructureProposal?: (proposal: StructureProposal) => void;
  /** True when the last user turn exists and no turn is in flight (S2). */
  canEditLast: boolean;
  /** Replace the last turn with the edited text (chat or guided free-text). */
  editLastMessage: (prompt: string) => Promise<void>;
  /** Rewind the last turn; a guided path/level turn reopens its choice card. */
  rewindLastTurn: () => Promise<{ wasChoice: boolean } | null>;
}

interface ActivityEvidenceProps {
  activity: ReturnType<typeof useAIAssistantSessions>["activity"];
  evidence: ReturnType<typeof useAIAssistantSessions>["evidence"];
  isSending: boolean;
}

function ActivityEvidence({ activity, evidence, isSending }: ActivityEvidenceProps) {
  const { t } = useAppLanguage();
  const [contextOpen, setContextOpen] = useState(false);
  const { context: contextSources } = splitConfirmedSources(activity.items);
  const warnings = Array.from(
    new Set([
      ...evidence.warnings.map(safeActivityWarning),
      ...activity.items.map((item) => safeActivityWarning(item.warning)),
    ]),
  ).filter((warning): warning is string => Boolean(warning));

  return (
    <section
      aria-label={t("assistant.activity.sectionAria")}
      className="mb-3 rounded-lg border border-edge bg-surface/70 px-3 py-2.5 text-xs"
    >
      <div className="flex items-center justify-between gap-2">
        <h3 className="font-medium text-primary">{t("assistant.activity.title")}</h3>
        {activity.status === "running" && (
          <span className="text-action">{t("assistant.activity.queryingSources")}</span>
        )}
      </div>

      {activity.items.length > 0 && (
        <ul aria-label={t("assistant.activity.listAria")} className="mt-2 space-y-1.5">
          {activity.items
            .filter((item) => item.operation !== WORLD_CONTEXT_OPERATION)
            .map((item) => (
            <li key={item.item_id} className="flex items-center justify-between gap-2">
              <span className="text-muted">
                {activityOperationLabel(item.operation, t)}
              </span>
              <span
                className={cn(
                  item.status === "failed" ? "text-status-error" : "text-muted",
                )}
              >
                {activityStatusLabel(item.status, t)}
              </span>
            </li>
          ))}
        </ul>
      )}

      {warnings.length > 0 && (
        <div role="alert" className="mt-2 text-status-error">
          {warnings.map((warning) => (
            <p key={warning}>{warning}</p>
          ))}
        </div>
      )}

      {contextSources.length > 0 ? (
        <div className="mt-2 space-y-1.5 border-t border-edge pt-2">
          {contextSources.length > 0 && (
            <div>
              <button
                type="button"
                aria-expanded={contextOpen}
                onClick={() => setContextOpen((open) => !open)}
                className="text-left text-muted hover:text-primary"
              >
                {t("assistant.activity.injectedContext", { count: contextSources.length })}
              </button>
              {contextOpen && (
                <ul className="mt-1.5 space-y-1 pl-3 text-muted">
                  {contextSources.map((source) => (
                    <li key={source} className="break-words">
                      {source}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </div>
      ) : (
        <p className="mt-2 border-t border-edge pt-2 text-muted">
          {activity.availability === "unavailable"
            ? activity.availabilityReason === "file_evidence_contract_unverified"
              ? t("assistant.activity.unavailableContract")
              : t("assistant.activity.unavailable")
            : isSending
              ? t("assistant.activity.safeChannel")
            : activity.status === "running"
              ? t("assistant.activity.waiting")
              : t("assistant.activity.noSources")}
        </p>
      )}
    </section>
  );
}

/**
 * The per-response record of a finished turn: how long it took and what it
 * consulted. Closed by default so the conversation stays readable, and rendered
 * only for messages that carry ``turn`` (old conversations have none).
 */
function TurnDetails({ turn }: { turn: AssistantTurnMetadata }) {
  const { t } = useAppLanguage();
  const [open, setOpen] = useState(false);
  const [contextOpen, setContextOpen] = useState(false);
  const { toolCalls, context: contextSources } = splitConfirmedSources(turn.items);
  const warnings = Array.from(
    new Set([
      ...turn.warnings.map((warning) => safeActivityWarning(warning)),
      ...turn.items.map((item) => safeActivityWarning(item.warning)),
    ]),
  ).filter((warning): warning is string => Boolean(warning));
  const seconds = Math.max(1, Math.round(turn.durationMs / 1000));
  // The number is how many graph calls the MODEL made; the fichas the backend
  // injected are reported separately, because they are a different mechanism.
  const base =
    toolCalls === 0
      ? t("assistant.turn.summaryNone", { seconds })
      : toolCalls === 1
        ? t("assistant.turn.summaryOne", { seconds })
        : t("assistant.turn.summaryMany", { seconds, sources: toolCalls });
  const contextSegment =
    contextSources.length === 0
      ? ""
      : contextSources.length === 1
        ? t("assistant.turn.contextSegmentOne")
        : t("assistant.turn.contextSegmentMany", { sources: contextSources.length });
  const summary = base + contextSegment;

  return (
    <div className="mt-2 border-t border-edge pt-2 text-xs">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((current) => !current)}
        className="text-left text-muted transition-colors hover:text-primary"
      >
        {summary}
      </button>
      {open && (
        <div className="mt-1.5 space-y-1.5">
          {turn.items.length > 0 && (
            <ul aria-label={t("assistant.turn.itemsAria")} className="space-y-1">
              {turn.items
                .filter((item) => item.operation !== WORLD_CONTEXT_OPERATION)
                .map((item) => (
                <li key={item.item_id} className="flex items-center justify-between gap-2">
                  <span className="text-muted">
                    {activityOperationLabel(item.operation, t)}
                  </span>
                  <span
                    className={cn(
                      item.status === "failed" ? "text-status-error" : "text-muted",
                    )}
                  >
                    {activityStatusLabel(item.status, t)}
                  </span>
                </li>
              ))}
            </ul>
          )}

          {warnings.length > 0 && (
            <div role="alert" className="text-status-error">
              {warnings.map((warning) => (
                <p key={warning}>{warning}</p>
              ))}
            </div>
          )}

          {contextSources.length > 0 && (
            <div>
              <button
                type="button"
                aria-expanded={contextOpen}
                onClick={() => setContextOpen((current) => !current)}
                className="text-left text-muted hover:text-primary"
              >
                {t("assistant.activity.injectedContext", { count: contextSources.length })}
              </button>
              {contextOpen && (
                <ul className="mt-1 pl-3 text-muted">
                  {contextSources.map((source) => (
                    <li key={source} className="break-words">
                      {source}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}

          {toolCalls === 0 && contextSources.length === 0 && (
            <p className="text-muted">{t("assistant.turn.noSources")}</p>
          )}

          <p className="text-muted">{t("assistant.turn.explainLive")}</p>
          <p className="text-muted">{t("assistant.turn.explainContext")}</p>
        </div>
      )}
    </div>
  );
}

/** Index of the last user message in the rendered list, or -1. */
function lastUserIndexIn(messages: { role: string }[]): number {
  for (let index = messages.length - 1; index >= 0; index -= 1) {
    if (messages[index].role === "user") return index;
  }
  return -1;
}

function ChatScreen({
  mundo,
  section,
  filePath,
  activeSession,
  isSending,
  error,
  activity,
  evidence,
  sendMessage,
  cancelSend,
  retryLastTurn,
  attachDocument,
  removeAttachment,
  attaching,
  whisperStatus,
  whisperIsRecording,
  whisperIsTranscribing,
  whisperStartRecording,
  whisperStopRecording,
  whisperError,
  onHistoryClick,
  onNewChat,
  pendingEditCount,
  onProposalsClick,
  onGuidedReview,
  resolveGuidedProposal,
  resolveGuidedConsent,
  guidedMethods,
  guidedMethodDefault,
  consentFlow,
  requestGuidedReview,
  forkSession,
  structureProposals,
  onStructureProposal,
  canEditLast,
  editLastMessage,
  rewindLastTurn,
}: ChatScreenProps) {
  const [input, setInput] = useState("");
  // S3: composer-edit mode for the last turn only; older messages have none.
  const [editingLast, setEditingLast] = useState(false);
  const [editNotice, setEditNotice] = useState("");
  const [forkConfirmOpen, setForkConfirmOpen] = useState(false);
  const [consentMethodId, setConsentMethodId] = useState("factory");
  const [consentMethodTouched, setConsentMethodTouched] = useState(false);
  const [consentPath, setConsentPath] = useState<"explore" | "fields">("explore");
  const fileInputRef = useRef<HTMLInputElement>(null);
  const messagesContainerRef = useRef<HTMLDivElement>(null);
  const lastUserMessageRef = useRef<HTMLDivElement>(null);
  const composerRef = useRef<HTMLTextAreaElement>(null);

  // Assistant health BEFORE the turn: the panel tells the Author that the
  // assistant cannot answer yet instead of letting every message fail with the
  // generic blocked copy. A failed status read shows nothing (never a false
  // banner for an auth or network error).
  const [health, setHealth] = useState<AssistantSettingsStatus | null>(null);
  const [healthChecked, setHealthChecked] = useState(false);
  // S11 recovery: the server-owned cause for a down gateway plus the
  // assistant-only restart action. Fetched only while degraded.
  const [recovery, setRecovery] = useState<AssistantRecoveryStatus | null>(null);
  const [restarting, setRestarting] = useState(false);
  const [restartFailed, setRestartFailed] = useState(false);

  const checkHealth = useCallback(async () => {
    try {
      const status = await getAssistantSettings();
      setHealth(status);
      if (status.gateway_running === false) {
        try {
          setRecovery(await getAssistantRecoveryStatus());
        } catch {
          setRecovery(null);
        }
      } else {
        setRecovery(null);
      }
    } catch {
      setHealth(null);
      setRecovery(null);
    } finally {
      setHealthChecked(true);
    }
  }, []);

  useEffect(() => {
    void checkHealth();
  }, [checkHealth]);

  // A down gateway is the one degraded state that heals by itself: the
  // launcher restarts the assistant without touching this page. Poll only
  // while degraded (a healthy panel stays idle) and stop as soon as it
  // recovers. A saved-but-unproven configuration also becomes active on its
  // own after the bounded acceptance convergence, so it polls too.
  const gatewayDown = health?.gateway_running === false;
  const needsActivation =
    health !== null &&
    health.key_configured !== false &&
    !gatewayDown &&
    health.runtime_state !== "active";
  const degraded = gatewayDown || needsActivation;

  useEffect(() => {
    if (!degraded) return;
    const onFocus = () => void checkHealth();
    const interval = window.setInterval(() => void checkHealth(), HEALTH_RECHECK_MS);
    window.addEventListener("focus", onFocus);
    return () => {
      window.clearInterval(interval);
      window.removeEventListener("focus", onFocus);
    };
  }, [degraded, checkHealth]);

  // Restart ONLY the assistant: the server dispatches the launcher's
  // `restart-assistant`, so the API and the author's in-flight work survive.
  // A coalesced request is accepted; the periodic recheck clears the banner
  // once the runtime is back (background-first).
  const handleRestartAssistant = useCallback(async () => {
    setRestarting(true);
    setRestartFailed(false);
    try {
      const result = await restartAssistant();
      if (!result.accepted) {
        setRestartFailed(true);
        return;
      }
      await checkHealth();
    } catch {
      setRestartFailed(true);
    } finally {
      setRestarting(false);
    }
  }, [checkHealth]);


  // Type-to-focus: when the Author starts typing while reading (focus on the
  // page, a button, or the panel), the first printable key goes to the
  // assistant composer instead of being lost. Never hijacks real editors,
  // search boxes, contentEditable surfaces or an open modal.
  useEffect(() => {
    const isTypingTarget = (target: EventTarget | null): boolean => {
      const element = target as HTMLElement | null;
      if (!element) return false;
      const tag = element.tagName;
      return (
        element.isContentEditable ||
        tag === "INPUT" ||
        tag === "TEXTAREA" ||
        tag === "SELECT"
      );
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.isComposing) return;
      if (event.metaKey || event.ctrlKey || event.altKey) return;
      // Printable characters, plus dead keys/IME so Spanish accents are not
      // lost before the composer receives focus.
      if (event.key.length !== 1 && event.key !== "Dead" && event.key !== "Process") return;
      if (isTypingTarget(event.target)) return;
      const element = event.target as HTMLElement | null;
      // Space activates a focused control; it must not become composer focus.
      if (
        event.key === " " &&
        element?.closest('button, a, [role="button"], [role="tab"], [role="checkbox"], [role="radio"], [role="switch"]')
      ) {
        return;
      }
      if (document.querySelector('[role="dialog"][aria-modal="true"]')) return;
      const composer = composerRef.current;
      if (!composer || composer.disabled) return;
      composer.focus();
    };
    window.addEventListener("keydown", onKeyDown, true);
    return () => window.removeEventListener("keydown", onKeyDown, true);
  }, []);

  // Reading a long answer starts at the question that prompted it: align the
  // latest user bubble with the top of the transcript before paint instead of
  // scrolling to the bottom of the assistant response (which hid its first
  // paragraphs above the fold). Driving the scroll container directly is
  // deterministic — scrollIntoView could be interrupted or clamped while the
  // answer was still mounting. With no user message yet, show the end.
  useLayoutEffect(() => {
    const container = messagesContainerRef.current;
    if (!container) return;
    const anchor = lastUserMessageRef.current;
    if (anchor) {
      const containerTop = container.getBoundingClientRect().top;
      const anchorTop = anchor.getBoundingClientRect().top;
      const target = container.scrollTop + (anchorTop - containerTop) - 12;
      container.scrollTop = Math.max(0, target);
      return;
    }
    container.scrollTop = container.scrollHeight;
  }, [activeSession?.messages, isSending]);

  const { language: appLanguage, t } = useAppLanguage();

  // A refusal a restart cannot fix reports its remedy instead of offering the
  // restart action (S11d): an unusable configuration, a runtime the server says
  // cannot be restarted, or no configured credentials (the Profile remedy).
  const missingCredentials = health?.key_configured === false;
  const restartBlockedByCause =
    gatewayDown && recovery !== null && recovery.can_restart === false;
  const canRestartAssistant =
    !missingCredentials &&
    (needsActivation || (gatewayDown && !restartBlockedByCause));
  const healthWarning =
    !healthChecked || health === null
      ? null
      : health.key_configured === false
        ? t("assistant.health.notConfigured")
        : gatewayDown
          ? restartBlockedByCause
            ? recovery?.cause === "config_invalid"
              ? t("assistant.health.configInvalid")
              : t("assistant.health.unavailable")
            : t("assistant.health.gatewayDown")
          : needsActivation
            ? t("assistant.health.pendingReload")
            : null;
  const attachments = activeSession?.attachments ?? [];
  const attachmentMundo = mundo ?? GLOBAL_ASSISTANT_CONTEXT;
  // The server-owned creation-path question is the first turn of the guided
  // flow: ``path`` stays "" until the author answers, and the card below is
  // the real control. The narrative level is the next server-owned turn.
  // Their stored/pending prose copies must stay hidden: they repeat the card
  // and tell the author to type "1"/"2".
  const guidedPathPending =
    activeSession?.guided?.path === "" &&
    activeSession.guided.flow?.structure === "structured" &&
    activeSession.guided.phase === "conversation";
  const guidedLevelPending =
    activeSession?.guided?.pending_kind === "level" &&
    activeSession.guided.phase === "conversation";
  const guidedPendingQuestion = (activeSession?.guided?.pending_question ?? "").trim();
  const guidedCardPending = guidedPathPending || guidedLevelPending;
  const storedMessages = activeSession?.messages ?? [];
  const messages =
    guidedCardPending && guidedPendingQuestion
      ? storedMessages.filter(
          (message, index) =>
            index !== storedMessages.length - 1 ||
            message.role !== "assistant" ||
            message.content.trim() !== guidedPendingQuestion,
        )
      : storedMessages;
  // The bubble that anchors the transcript scroll: the latest user turn.
  let lastUserMessageIndex = -1;
  for (let i = messages.length - 1; i >= 0; i -= 1) {
    if (messages[i].role === "user") {
      lastUserMessageIndex = i;
      break;
    }
  }
  // Consent-accepted sessions carry their first question in
  // `guided.pending_question`; older stored sessions may not have it in the
  // top-level list. Render it as the assistant bubble unless it is already
  // the last assistant message (prevents a reload duplicate).
  const guidedPendingText =
    activeSession?.guided?.phase === "conversation"
      ? (activeSession.guided.pending_question ?? "").trim()
      : "";
  const guidedTargetSection = activeSession?.guided?.flow?.target_section ?? null;
  const canReviewInCurrentSection =
    !guidedTargetSection || !section || section === guidedTargetSection;
  const lastMessage = messages[messages.length - 1];
  const lastUserIndex = lastUserIndexIn(messages);
  // While the next guided turn is in flight, `guided.pending_question` is
  // still the PREVIOUS question. Rendering it again below the author's message
  // looks like the assistant repeated itself; the spinner is the progress cue.
  const showGuidedPending =
    !guidedCardPending &&
    Boolean(guidedPendingText) &&
    !isSending &&
    !(lastMessage?.role === "assistant" && lastMessage.content.trim().endsWith(guidedPendingText));
  const confirmationPending = activeSession?.guided?.phase === "confirmation";
  const consentToken = activeSession?.consentToken;
  const guidedMethodology = activeSession?.guided?.methodology ?? null;
  // S7: the server reports a NEWER active method for this flow. One line that
  // reuses the same "continue in a new conversation" action.
  const guidedMethodologyUpdate = activeSession?.guided?.methodology_update ?? null;

  const isGuidedChoiceLabel = useCallback(
    (content: string) => {
      const value = content.trim();
      return [
        t("guided.path.explore"),
        t("guided.path.fields"),
        t("guided.level.principal"),
        t("guided.level.secondary"),
        t("guided.level.background"),
      ].some((label) => label === value);
    },
    [t],
  );

  const handleStartEditLast = useCallback(
    (content: string) => {
      if (isSending || !canEditLast) return;
      setEditingLast(true);
      setEditNotice("");
      setInput(content);
      requestAnimationFrame(() => composerRef.current?.focus());
    },
    [canEditLast, isSending],
  );

  const cancelEditLast = useCallback(() => {
    setEditingLast(false);
    setEditNotice("");
    setInput("");
    composerRef.current?.focus();
  }, []);

  const handleChangeLastChoice = useCallback(async () => {
    if (isSending) return;
    try {
      await rewindLastTurn();
    } catch {
      /* the hook surfaces the localized error */
    }
  }, [isSending, rewindLastTurn]);

  const handleSend = useCallback(() => {
    const trimmed = input.trim();
    if (isSending) return;
    // S3/S4: the edit-mode send replaces the last turn instead of appending.
    if (editingLast) {
      if (!trimmed) return;
      void (async () => {
        await editLastMessage(trimmed);
        setEditingLast(false);
        setInput("");
        setEditNotice(t("assistant.edit.done"));
      })();
      return;
    }
    // An attachment is a complete turn on its own: ask for a summary (or the
    // image question) with the localized default when nothing was typed (S6).
    const onlyImages =
      attachments.length > 0 && attachments.every((item) => item.kind === "image");
    const fallback = onlyImages
      ? t("assistant.attach.defaultPromptImage")
      : t("assistant.attach.defaultPrompt");
    const prompt = trimmed || (attachments.length > 0 ? fallback : "");
    if (!prompt) return;
    sendMessage(prompt);
    setInput("");
  }, [attachments, editLastMessage, editingLast, input, isSending, sendMessage, t]);

  const handleAttachClick = useCallback(() => {
    fileInputRef.current?.click();
  }, []);

  const handleFileChange = useCallback(
    (event: React.ChangeEvent<HTMLInputElement>) => {
      const file = event.target.files?.[0];
      // Reset first: picking the same file twice must still fire a change.
      event.target.value = "";
      if (file) void attachDocument(file);
    },
    [attachDocument],
  );

  const handleKeyDown = useCallback(
    (e: React.KeyboardEvent) => {
      if (e.key === "Escape" && editingLast) {
        e.preventDefault();
        cancelEditLast();
        return;
      }
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        handleSend();
      }
    },
    [cancelEditLast, editingLast, handleSend],
  );

  const handleSuggestion = useCallback(
    (text: string) => sendMessage(text),
    [sendMessage],
  );

  const handleLightbulb = useCallback(() => {
    const prompt = mundo
      ? filePath
        ? t("assistant.lightbulb.withFile", {
            section: section ?? "",
            filePath,
          })
        : t("assistant.lightbulb.inSection", { section: section ?? "" })
      : t("assistant.lightbulb.global");
    sendMessage(prompt);
  }, [mundo, section, filePath, sendMessage, t]);

  const handleMicClick = useCallback(() => {
    if (whisperIsRecording) {
      whisperStopRecording();
    } else if (!whisperIsTranscribing) {
      whisperStartRecording();
    }
  }, [whisperIsRecording, whisperIsTranscribing, whisperStartRecording, whisperStopRecording]);

  const guidedMethodName = guidedMethodology
    ? guidedMethodology.factory
      ? t("guided.methodFactory")
      : (() => {
          const name =
            guidedMethods.find(
              (method) => method.skill_id === guidedMethodology.skill_id,
            )?.name ?? guidedMethodology.skill_id ?? "";
          // S6: the pin must be visible — activating a newer methodology
          // otherwise looks like nothing happened.
          const version = guidedMethodology.skill_version;
          return version ? `${name} v${version}` : name;
        })()
    : null;

  const consentFlowKey =
    consentFlow?.ui_copy_key === "system"
      ? "system"
      : consentFlow?.ui_copy_key === "chronology"
        ? "chronology"
        : consentFlow?.ui_copy_key === "entity"
          ? "entity"
          : "character";

  /** Preselect the flow default when the consent card appears (S3/S6).
   *  The character flow keeps its factory fallback; a declared flow preselects
   *  its first eligible method (the server's foundational default). */
  useEffect(() => {
    if (!consentToken) {
      setConsentMethodTouched(false);
      return;
    }
    if (!consentMethodTouched) {
      setConsentMethodId(
        consentFlowKey === "character"
          ? (guidedMethodDefault?.skill_id ?? guidedMethods[0]?.skill_id ?? "factory")
          : (guidedMethodDefault?.skill_id ?? guidedMethods[0]?.skill_id ?? ""),
      );
    }
  }, [
    consentToken, consentFlowKey, guidedMethodDefault, guidedMethods,
    consentMethodTouched,
  ]);

  const consentChoice = (): GuidedMethodChoice | undefined => {
    if (consentMethodId === "factory" || !consentMethodId) {
      // Only the character flow has a builtin factory contract.
      return consentFlowKey === "character" ? { skill_id: "factory" } : undefined;
    }
    const chosen = guidedMethods.find(
      (method) => method.skill_id === consentMethodId,
    );
    if (chosen) return { skill_id: chosen.skill_id, version: chosen.version };
    return consentFlowKey === "character" ? { skill_id: "factory" } : undefined;
  };
  const isSpanish = appLanguage === "es";
  const suggestions = mundo
    ? [
        t("assistant.suggestion.rhyz"),
        t("assistant.suggestion.stal"),
        t("assistant.suggestion.flud"),
        t("assistant.suggestion.ekkor"),
      ]
    : [
        t("assistant.suggestion.global.character"),
        t("assistant.suggestion.global.plot"),
        t("assistant.suggestion.global.concept"),
      ];
  const hasAssistantAnswer = messages.some((message) => message.role === "assistant");
  // Legacy sessions stored provider notes (intención, mundo, estado, fase) as
  // proposals; they are session metadata, never Author-facing details.
  const guidedMetaProposalKeys = new Set([
    "intencion", "intent", "mundo", "world", "estado", "status",
    "fase", "phase", "modo", "mode",
  ]);
  const meaningfulGuidedProposalKeys = Object.keys(
    activeSession?.guided?.candidate?.proposals ?? {},
  ).filter((key) => !guidedMetaProposalKeys.has(key.toLowerCase()));
  // The flow-owned destination of a completed sheet, server-resolved. Showing it
  // answers "where does it go?" BEFORE anything is written (2026-11-08).
  const guidedTargetPreview = activeSession?.guided?.target_preview ?? null;
  // `undefined` = legacy session without the field; `null` = level not decided yet.
  const guidedTargetLevel = activeSession?.guided?.target_level;
  // The questionnaire owns its own completion: while the plan has fields left,
  // the platform minimum (name + desire) is not the finish line, so offering to
  // create the sheet at "Campo 4 de 21" would invite a half-empty ficha.
  const guidedQuestionnaireOpen = Boolean(
    activeSession?.guided?.path === "fields" &&
      activeSession.guided.field_progress &&
      !activeSession.guided.field_progress.complete,
  );
  // Once the author is already on the created sheet, offering to create it (or
  // to re-open its diff) is noise: the target file IS the current file.
  const guidedTargetIsCurrentFile = Boolean(
    guidedTargetPreview &&
      section &&
      filePath &&
      guidedTargetPreview.toLowerCase() === `${section}/${filePath}`.toLowerCase(),
  );
  const guidedFieldProgress = activeSession?.guided?.field_progress ?? null;
  // The server reports the already-settled plan fields the last committed turn
  // corrected (S4). Server-owned plain strings: rendered as text, never Markdown.
  const guidedCorrectedFields = activeSession?.guided?.corrected_fields ?? [];
  const guidedFieldActive = Boolean(
    activeSession?.guided?.path === "fields" &&
      activeSession.guided.pending_kind !== "level" &&
      guidedFieldProgress &&
      !guidedFieldProgress.complete,
  );
  const visibleGuidedProposal =
    activeSession?.guided?.proposal &&
    !guidedMetaProposalKeys.has(activeSession.guided.proposal.key.toLowerCase())
      ? activeSession.guided.proposal
      : null;
  const hasGuidedCandidate = Boolean(
    activeSession?.guided && (
      meaningfulGuidedProposalKeys.length > 0 ||
      Object.keys(activeSession.guided.candidate?.accepted_canon ?? {}).length > 0 ||
      activeSession.guided.phase === "review" ||
      activeSession.guided.phase === "complete"
    ),
  );
  // S2: the server reports material that can be saved as a draft. The persistent
  // "save what we have" action is available independently of the rails.
  const guidedCanSavePartial = Boolean(activeSession?.guided?.can_save_partial);
  const showFullGuidedReview = Boolean(
    (hasGuidedCandidate || activeSession?.pendingReview) &&
      !guidedQuestionnaireOpen &&
      onGuidedReview &&
      !isSending &&
      canReviewInCurrentSection &&
      !(guidedTargetIsCurrentFile && !activeSession?.pendingReview),
  );
  // S7: the draft save is persistent whenever the session holds material,
  // independently of gate completeness. It coexists with the full review: the
  // full review answers "is it ready?", the partial save answers "keep what I
  // have", and hiding one behind the other stranded the author mid-draft.
  const showPartialGuidedReview = Boolean(
    guidedCanSavePartial &&
      onGuidedReview &&
      requestGuidedReview &&
      !isSending &&
      canReviewInCurrentSection,
  );
  const showActivityEvidence =
    isSending ||
    hasAssistantAnswer ||
    activity.accepted ||
    activity.items.length > 0 ||
    evidence.status !== "neutral";

  const handleGuidedReview = useCallback(async () => {
    if (!onGuidedReview || isSending) return;
    if (activeSession?.pendingReview) {
      await onGuidedReview(activeSession.pendingReview);
      return;
    }
    if (!requestGuidedReview || !activeSession?.guided) return;
    const proposal = await requestGuidedReview();
    if (proposal) await onGuidedReview(proposal);
  }, [activeSession?.guided, activeSession?.pendingReview, isSending, onGuidedReview, requestGuidedReview]);

  // S2: save the current material as a draft, even before the rails are met.
  const handleGuidedPartialReview = useCallback(async () => {
    if (!onGuidedReview || !requestGuidedReview || isSending) return;
    const proposal = await requestGuidedReview(true);
    if (proposal) await onGuidedReview(proposal);
  }, [isSending, onGuidedReview, requestGuidedReview]);

  // Header: the conversation title (derived from the first message) names
  // the chat; the subtitle carries the live context instead of repeating the
  // product label the sidebar tab already shows.
  const headerTitle =
    activeSession?.title?.trim() || t("assistant.header.newChat");
  const headerSubtitle = isSending
    ? t("assistant.activity.queryingSources")
    : activeSession?.guided
      ? t("assistant.header.guidedContext")
      : mundo
        ? filePath
          ? `${mundo} · ${filePath}`
          : mundo
        : t("assistant.header.globalContext");

  return (
    <>
      {/* Header */}
      <div className="flex items-center justify-between border-b border-edge px-4 py-3 shrink-0">
        <div className="flex items-center gap-2 min-w-0">
          <button
            type="button"
            onClick={handleLightbulb}
            disabled={confirmationPending || isSending}
            className="flex h-7 w-7 items-center justify-center rounded-md text-muted hover:text-primary hover:bg-surface-hover transition-colors shrink-0 disabled:opacity-40"
            title={t("assistant.header.ideasTitle")}
            aria-label={t("assistant.header.ideasTitle")}
          >
            <Icon name="lightbulb" size={14} />
          </button>
          <div className="min-w-0">
            <h2
              className="text-body font-medium text-primary truncate"
              title={headerTitle}
            >
              {headerTitle}
            </h2>
            <p className="text-xs text-muted truncate" title={headerSubtitle}>
              {headerSubtitle}
            </p>
          </div>
        </div>
        <div className="flex items-center gap-1 shrink-0">
          <button
            type="button"
            onClick={onNewChat}
            disabled={confirmationPending}
            className="flex h-7 w-7 items-center justify-center rounded-md text-muted hover:text-primary hover:bg-surface-hover transition-colors shrink-0 disabled:opacity-40"
            title={t("assistant.header.newChat")}
            aria-label={t("assistant.header.newChat")}
          >
            <Icon name="plus" size={14} />
          </button>
          <button
            type="button"
            onClick={onProposalsClick}
            className="relative flex h-7 items-center gap-1 rounded-md px-1.5 text-muted hover:text-primary hover:bg-surface-hover transition-colors shrink-0"
            title={t("assistant.proposals.trigger")}
            aria-label={
              pendingEditCount > 0
                ? t("assistant.proposals.triggerCount", { count: pendingEditCount })
                : t("assistant.proposals.trigger")
            }
            data-testid="proposals-trigger"
          >
            <Icon name="diff" size={14} />
            {pendingEditCount > 0 && (
              <span className="inline-flex min-w-[1rem] items-center justify-center rounded-full bg-action px-1 py-0.5 text-[10px] font-semibold leading-none text-action-text">
                {pendingEditCount}
              </span>
            )}
          </button>
          <button
            type="button"
            onClick={onHistoryClick}
            className="flex h-7 w-7 items-center justify-center rounded-md text-muted hover:text-primary hover:bg-surface-hover transition-colors shrink-0"
            title={t("assistant.header.history")}
            aria-label={t("assistant.header.history")}
          >
            <Icon name="history" size={14} />
          </button>
        </div>
      </div>

      {healthWarning ? (
        <div
          role="status"
          data-testid="assistant-health-banner"
          className="flex items-start gap-2 border-b border-edge bg-surface-raised px-4 py-2 text-xs text-muted shrink-0"
        >
          <div className="flex-1">
            <p>{healthWarning}</p>
            {restartFailed ? (
              <p data-testid="assistant-health-restart-failed" className="mt-1">
                {t("assistant.health.restartFailed")}
              </p>
            ) : null}
          </div>
          {canRestartAssistant ? (
            <button
              type="button"
              onClick={() => void handleRestartAssistant()}
              disabled={restarting}
              className="shrink-0 rounded-md px-2 py-0.5 font-medium text-primary underline-offset-2 hover:underline disabled:opacity-40"
            >
              {restarting
                ? t("assistant.health.restarting")
                : t("assistant.health.restart")}
            </button>
          ) : (
            <button
              type="button"
              onClick={() => void checkHealth()}
              className="shrink-0 rounded-md px-2 py-0.5 font-medium text-primary underline-offset-2 hover:underline"
            >
              {t("assistant.health.retry")}
            </button>
          )}
        </div>
      ) : null}

      {/* Messages area */}
      <div
        ref={messagesContainerRef}
        className="flex-1 overflow-y-auto px-4 py-4"
      >
        {messages.length === 0 && !isSending && (
          <div className="flex h-full flex-col items-center justify-center text-center">
            <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-full bg-action/10 text-action">
              <Icon name="lightbulb" size={24} />
            </div>
            {mundo ? (
              <>
                <h3 className="mb-1 text-body font-medium text-primary">
                  {t("assistant.empty.worldTitle")}
                </h3>
                <p className="mb-4 text-xs text-muted max-w-[200px]">
                  {t("assistant.empty.worldBody", { world: mundo })}
                </p>
              </>
            ) : (
              <>
                <h3 className="mb-1 text-body font-medium text-primary">
                  {t("assistant.empty.globalTitle")}
                </h3>
                <p className="mb-4 text-xs text-muted max-w-[200px]">
                  {t("assistant.empty.globalBody")}
                </p>
              </>
            )}
            <div className="flex flex-wrap justify-center gap-1.5">
              {suggestions.map((suggestion) => (
                <button
                  key={suggestion}
                  type="button"
                  onClick={() => handleSuggestion(suggestion)}
                  className="rounded-md border border-edge bg-surface px-2.5 py-1 text-xs text-muted transition-colors hover:border-action/40 hover:text-primary"
                >
                  {suggestion}
                </button>
              ))}
            </div>
          </div>
        )}

        <div className="space-y-3">
           {messages.map((msg, i) => (
            <div
              key={i}
              ref={i === lastUserMessageIndex ? lastUserMessageRef : undefined}
              className={cn(
                "flex",
                msg.role === "user" ? "justify-end" : "justify-start",
              )}
            >
              <div
                className={cn(
                  "max-w-[85%] rounded-lg px-3 py-2 text-body leading-relaxed overflow-hidden",
                  msg.role === "user"
                    ? "bg-action text-action-text"
                    : "bg-surface text-primary",
                  editingLast && i === lastUserIndex && msg.role === "user"
                    ? "opacity-60"
                    : "",
                )}
              >
                {msg.role === "assistant" ? (
                  <>
                    <MarkdownBody
                      content={msg.content}
                      mundo={mundo}
                      className="prose-sm"
                      linkFichaPaths
                    />
                    {msg.turn && <TurnDetails turn={msg.turn} />}
                  </>
                ) : (
                  <>
                    {msg.attachments && msg.attachments.length > 0 && (
                      <ul
                        aria-label={t("assistant.attach.sent.aria")}
                        className="mb-1.5 flex flex-wrap gap-1.5"
                      >
                        {msg.attachments.map((attachment) => (
                          <li
                            key={attachment.id}
                            className="flex max-w-full items-center gap-1.5 rounded border border-white/25 bg-black/15 px-1.5 py-1 text-[11px]"
                          >
                            {attachment.kind === "image" ? (
                              <img
                                src={chatAttachmentThumbnailUrl(
                                  attachmentMundo,
                                  attachment.id,
                                )}
                                alt=""
                                className="h-8 w-8 shrink-0 rounded object-cover"
                                onError={(event) => {
                                  event.currentTarget.style.display = "none";
                                }}
                              />
                            ) : (
                              <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded bg-white/10 text-[9px] font-semibold uppercase tracking-wide">
                                {attachment.kind}
                              </span>
                            )}
                            <span className="max-w-[10rem] truncate" title={attachment.name}>
                              {attachment.name}
                            </span>
                          </li>
                        ))}
                      </ul>
                    )}
                    <div className="whitespace-pre-wrap break-words text-body">
                      {msg.content}
                    </div>
                    {i === lastUserIndex && (
                      editingLast ? (
                        <p className="mt-1 text-[11px] opacity-80">
                          {t("assistant.edit.editing")}
                        </p>
                      ) : (
                        <button
                          type="button"
                          onClick={() =>
                            isGuidedChoiceLabel(msg.content)
                              ? void handleChangeLastChoice()
                              : handleStartEditLast(msg.content)
                          }
                          disabled={isSending || !canEditLast}
                          aria-label={
                            isGuidedChoiceLabel(msg.content)
                              ? t("assistant.edit.changeChoice")
                              : t("assistant.edit.aria")
                          }
                          title={
                            isGuidedChoiceLabel(msg.content)
                              ? t("assistant.edit.changeChoice")
                              : t("assistant.edit.aria")
                          }
                          className="mt-1.5 flex items-center gap-1 rounded text-[11px] opacity-80 transition-opacity hover:opacity-100 disabled:cursor-not-allowed disabled:opacity-40"
                        >
                          <Icon name="edit" size={12} />
                          <span>
                            {isGuidedChoiceLabel(msg.content)
                              ? t("assistant.edit.changeChoice")
                              : t("assistant.edit.aria")}
                          </span>
                        </button>
                      )
                    )}
                  </>
                )}
              </div>
            </div>
           ))}

           {structureProposals.length > 0 && (
             <div className="space-y-2" data-testid="structure-proposals">
               {structureProposals.map((proposal) => (
                 <div
                   key={proposal.proposal_id}
                   className="rounded-lg border border-edge bg-surface px-3 py-2 text-xs"
                 >
                   <p className="font-medium text-primary">
                     {t("structure.card.title")}
                   </p>
                   <p className="mt-1 text-muted">
                     {t("structure.card.meta", {
                       folders: proposal.counts.create_folders,
                       moves: proposal.counts.moves,
                     })}
                   </p>
                   <button
                     type="button"
                     onClick={() => onStructureProposal?.(proposal)}
                     disabled={!onStructureProposal}
                     className="mt-2 rounded-md border border-edge px-2.5 py-1 text-xs font-medium text-primary transition-colors hover:border-action hover:text-action disabled:cursor-not-allowed disabled:opacity-50"
                   >
                     {onStructureProposal
                       ? t("structure.card.open")
                       : t("structure.card.openUnavailable")}
                   </button>
                 </div>
               ))}
             </div>
           )}

           {showGuidedPending && (
             <div className="flex justify-start">
               <div className="max-w-[85%] overflow-hidden rounded-lg bg-surface px-3 py-2 text-body leading-relaxed text-primary">
                 <MarkdownBody content={guidedPendingText} mundo={mundo} className="prose-sm" />
               </div>
             </div>
           )}

           {guidedMethodName && (
             <p className="mb-2 rounded-lg border border-edge bg-surface px-3 py-2 text-xs text-muted">
               {t("guided.methodCurrent", { name: guidedMethodName })}
             </p>
           )}

           {guidedMethodologyUpdate && !isSending && (
             <div className="mb-2 rounded-lg border border-action/40 bg-action/10 px-3 py-2 text-xs text-primary">
               <p className="font-medium">
                 {t("assistant.fork.noticeTitle", {
                   version: guidedMethodologyUpdate.active_version,
                 })}
               </p>
               <p className="mt-1 leading-snug text-muted">
                 {t("assistant.fork.noticeBody")}
               </p>
               <button
                 type="button"
                 onClick={() => setForkConfirmOpen(true)}
                 className="mt-2 rounded-md bg-action px-2.5 py-1.5 text-xs font-medium text-action-text transition-colors hover:bg-action-hover"
               >
                 {t("assistant.fork.noticeAction")}
               </button>
             </div>
           )}

           {forkConfirmOpen && activeSession && (
             <ConfirmDialog
               title={t("assistant.fork.title")}
               message={t("assistant.fork.body")}
               confirmLabel={t("assistant.fork.confirm")}
               onConfirm={() => {
                 setForkConfirmOpen(false);
                 void forkSession(activeSession.id);
               }}
               onClose={() => setForkConfirmOpen(false)}
             >
               <p className="text-xs leading-snug text-muted">
                 {t("assistant.fork.help")}
               </p>
             </ConfirmDialog>
           )}

           {guidedFieldActive && guidedFieldProgress && (
             <div className="rounded-lg border border-edge bg-surface px-3 py-2 text-sm text-primary">
               <p className="text-xs text-muted">
                 {t("guided.field.progress", {
                   index: guidedFieldProgress.index,
                   total: guidedFieldProgress.total,
                 })}
               </p>
               <p className="mt-1 font-medium">{guidedFieldProgress.label}</p>
               {guidedFieldProgress.hint && (
                 <p className="mt-1 text-xs leading-snug text-muted">
                   {guidedFieldProgress.hint}
                 </p>
               )}
               <button
                 type="button"
                 onClick={() =>
                   void sendMessage(t("guided.field.skipPrompt"), {
                     displayText: t("guided.field.skipAction"),
                   })
                 }
                 disabled={isSending}
                 className="mt-2 rounded-md border border-edge px-2.5 py-1.5 text-xs text-muted transition-colors hover:border-action/40 hover:text-primary disabled:opacity-50"
               >
                 {t("guided.field.skipAction")}
               </button>
             </div>
           )}

           {guidedCorrectedFields.length > 0 && !isSending && (
             <p className="mb-2 rounded-lg border border-edge bg-surface px-3 py-2 text-xs text-muted">
               {t("guided.correctedFields", {
                 fields: guidedCorrectedFields.map((field) => field.label).join(", "),
               })}
             </p>
           )}

           {guidedTargetPreview && !guidedQuestionnaireOpen && !guidedTargetIsCurrentFile && !isSending && onGuidedReview && requestGuidedReview && (
             <div className="rounded-lg border border-action/40 bg-action/10 px-3 py-2 text-sm text-primary">
               {guidedTargetLevel !== undefined && (
                 <p className="mb-1 inline-flex rounded-full bg-action/20 px-2 py-0.5 text-[11px] font-medium text-primary">
                   {guidedTargetLevel
                     ? t("guided.create.level", { level: guidedTargetLevel })
                     : t("guided.create.levelPending")}
                 </p>
               )}
               <p className="text-xs text-muted">{t("guided.create.where")}</p>
               <p className="mt-1 font-mono text-xs text-primary">{guidedTargetPreview}</p>
               <button
                 type="button"
                 onClick={() => void handleGuidedReview()}
                 className="mt-2 w-full rounded-md bg-action px-2.5 py-1.5 text-xs font-medium text-action-text disabled:opacity-50"
               >
                 {t("guided.create.action")}
               </button>
               <p className="mt-2 text-[11px] leading-snug text-muted">
                 {t("guided.create.hint")}
               </p>
             </div>
           )}

           {confirmationPending && (
             <GuidedChoiceCard
               title={t("assistant.confirm.title")}
               body={t("assistant.confirm.body")}
               options={[
                 {
                   label: t("assistant.confirm.yes"),
                   primary: true,
                   disabled: isSending,
                   onClick: () =>
                     void sendMessage(isSpanish ? "sí" : "yes", {
                       displayText: t("assistant.confirm.yes"),
                     }),
                 },
                 {
                   label: t("assistant.confirm.no"),
                   disabled: isSending,
                   onClick: () =>
                     void sendMessage("no", {
                       displayText: t("assistant.confirm.no"),
                     }),
                 },
               ]}
             />
           )}

           {consentToken && (
             <section
               aria-labelledby="guided-consent-title"
               className="rounded-lg border border-action/40 bg-action/10 px-3 py-3 text-sm text-primary"
             >
                <h3 id="guided-consent-title" className="font-medium">
                  {t("assistant.consent.title")}
                </h3>
                <p className="mt-1 text-xs leading-relaxed text-muted">
                  {consentFlowKey === "system"
                    ? t("assistant.consent.body.system")
                    : consentFlowKey === "chronology"
                      ? t("assistant.consent.body.chronology")
                      : consentFlowKey === "entity"
                        ? t("assistant.consent.body.entity")
                        : t("assistant.consent.body.character")}
                </p>
                <label className="mt-2 flex flex-col gap-1 text-xs text-muted">
                  {t("guided.methodTitle")}
                  <select
                    value={consentMethodId}
                    onChange={(event) => {
                      setConsentMethodTouched(true);
                      setConsentMethodId(event.target.value);
                    }}
                    disabled={isSending}
                    className="rounded-lg border border-edge bg-surface px-2 py-1.5 text-sm text-primary focus:border-action focus:outline-none disabled:opacity-50"
                  >
                    {consentFlowKey === "character" && guidedMethods.length === 0 && (
                      <option value="factory">{t("guided.methodFactory")}</option>
                    )}
                    {guidedMethods.map((method) => (
                      <option key={method.skill_id} value={method.skill_id}>
                        {method.name} (v{method.version})
                      </option>
                    ))}
                  </select>
                </label>
                {consentFlowKey === "character" && (
                  <fieldset className="mt-2 flex flex-col gap-1 text-xs text-muted">
                    <legend className="mb-1">{t("guided.path.title")}</legend>
                    <label className="flex items-center gap-2">
                      <input
                        type="radio"
                        name="guided-path"
                        value="explore"
                        checked={consentPath === "explore"}
                        onChange={() => setConsentPath("explore")}
                        disabled={isSending}
                      />
                      {t("guided.path.explore")}
                    </label>
                    <label className="flex items-center gap-2">
                      <input
                        type="radio"
                        name="guided-path"
                        value="fields"
                        checked={consentPath === "fields"}
                        onChange={() => setConsentPath("fields")}
                        disabled={isSending}
                      />
                      {t("guided.path.fields")}
                    </label>
                  </fieldset>
                )}
               <div className="mt-3 flex flex-wrap gap-2">
                 <button
                   type="button"
                   onClick={() => void resolveGuidedConsent(true, consentChoice(), consentPath)}
                   disabled={isSending}
                    className="rounded-md bg-action px-3 py-1.5 text-xs font-medium text-action-text transition-colors hover:bg-action-hover disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    {t("assistant.consent.yes")}
                  </button>
                  <button
                    type="button"
                    onClick={() => void resolveGuidedConsent(false)}
                    disabled={isSending}
                    className="rounded-md border border-edge px-3 py-1.5 text-xs text-muted transition-colors hover:border-action/40 hover:text-primary disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    {t("assistant.consent.no")}
                  </button>
               </div>
             </section>
           )}

            {guidedPathPending && !isSending && (
              <GuidedChoiceCard
                title={t("guided.path.title")}
                variant="neutral"
                stacked
                options={[
                  {
                    label: t("guided.path.explore"),
                    onClick: () =>
                      void sendMessage("1", {
                        displayText: t("guided.path.explore"),
                      }),
                  },
                  {
                    label: t("guided.path.fields"),
                    onClick: () =>
                      void sendMessage("2", {
                        displayText: t("guided.path.fields"),
                      }),
                  },
                ]}
              />
            )}

            {guidedLevelPending && !isSending && (
              <GuidedChoiceCard
                title={t("guided.level.title")}
                variant="neutral"
                stacked
                options={[
                  {
                    label: t("guided.level.principal"),
                    onClick: () =>
                      void sendMessage("1", {
                        displayText: t("guided.level.principal"),
                      }),
                  },
                  {
                    label: t("guided.level.secondary"),
                    onClick: () =>
                      void sendMessage("2", {
                        displayText: t("guided.level.secondary"),
                      }),
                  },
                  {
                    label: t("guided.level.background"),
                    onClick: () =>
                      void sendMessage("3", {
                        displayText: t("guided.level.background"),
                      }),
                  },
                ]}
              />
            )}

           {visibleGuidedProposal && (
            <div className="rounded-lg border border-edge bg-surface px-3 py-2 text-sm text-primary">
              <p className="text-xs text-muted">
                {activeSession?.guided?.path === "fields"
                  ? t("assistant.proposal.title")
                  : activeSession?.guided?.detail_progress
                    ? t("guided.suggestedDetailProgress", {
                        index: activeSession.guided.detail_progress.index,
                        total: activeSession.guided.detail_progress.total,
                      })
                    : t("assistant.proposal.title")}
              </p>
              <p className="mt-1">{visibleGuidedProposal.label}: {visibleGuidedProposal.value}</p>
              <div className="mt-3 flex gap-2">
                <button type="button" onClick={() => void resolveGuidedProposal(false)} disabled={isSending} className="rounded-md border border-edge px-2.5 py-1.5 text-xs text-muted disabled:opacity-50">{t("assistant.proposal.reject")}</button>
                <button type="button" onClick={() => void resolveGuidedProposal(true)} disabled={isSending} className="rounded-md bg-action px-2.5 py-1.5 text-xs text-action-text disabled:opacity-50">{t("assistant.proposal.accept")}</button>
              </div>
            </div>
          )}

          {showFullGuidedReview && (
            <button
              type="button"
              onClick={() => void handleGuidedReview()}
              aria-label={t("assistant.review.action")}
              className="flex w-full items-center gap-2 rounded-lg border border-action/50 bg-action/10 px-3 py-2 text-left text-sm font-medium text-primary transition-colors hover:border-action hover:bg-action/20 focus:outline-none focus:ring-2 focus:ring-action/60 active:bg-action/25 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <Icon name="edit" size={16} />
              <span>{t("assistant.review.action")}</span>
            </button>
          )}

          {showPartialGuidedReview && (
            <button
              type="button"
              onClick={() => void handleGuidedPartialReview()}
              aria-label={t("guided.partialSave.action")}
              className="flex w-full items-center gap-2 rounded-lg border border-edge bg-surface px-3 py-2 text-left text-sm font-medium text-primary transition-colors hover:border-action/40 hover:bg-action/10 focus:outline-none focus:ring-2 focus:ring-action/60 active:bg-action/20 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <Icon name="edit" size={16} />
              <span>{t("guided.partialSave.action")}</span>
            </button>
          )}

          {isSending && (
            <div className="flex justify-start">
              <div className="flex items-center gap-2 rounded-lg bg-surface px-4 py-2.5">
                <Spinner size="sm" />
                <ElapsedTime className="text-xs text-muted" />
              </div>
            </div>
          )}

          {ACTIVITY_EVIDENCE_UI_ENABLED && isSending && showActivityEvidence && (
            <ActivityEvidence activity={activity} evidence={evidence} isSending={isSending} />
          )}
        </div>
      </div>

      {(error || whisperError) && (
        <div className="mx-4 mb-2 rounded-md border border-status-error/30 bg-status-error/10 px-3 py-1.5 text-xs text-status-error">
          {error || whisperError}
        </div>
      )}

      {activity.blocked && !isSending && (
        <div
          role="alert"
          aria-label={t("assistant.blocked.aria")}
          className="mx-4 mb-2 rounded-md border border-action/30 bg-action/10 px-3 py-1.5 text-xs leading-relaxed text-primary"
        >
          <div className="flex items-start gap-2">
            <p className="flex-1">
              {activity.blockedText ?? semanticBlockedText(isSpanish ? "es" : "en")}
            </p>
            {activity.retryPrompt && retryLastTurn && (
              <button
                type="button"
                onClick={() => void retryLastTurn()}
                className="shrink-0 rounded-md px-2 py-0.5 font-medium text-primary underline-offset-2 hover:underline"
              >
                {t("assistant.retry")}
              </button>
            )}
          </div>
        </div>
      )}

      {/* Input area */}
      <div className="border-t border-edge px-4 py-3 shrink-0">
        {attaching && (
          <div
            role="status"
            aria-live="polite"
            className="mb-2 flex max-w-full items-center gap-2 rounded-md border border-edge bg-surface px-2 py-1 text-xs text-primary"
          >
            <span aria-hidden="true">
              <Spinner size="sm" />
            </span>
            <span className="max-w-[12rem] truncate">{attaching.name}</span>
            <span className="text-muted">
              {attaching.kind === "image"
                ? t("assistant.attach.analyzingImage")
                : t("assistant.attach.extracting")}
            </span>
          </div>
        )}
        {attachments.length > 0 && (
          <ul
            aria-label={t("assistant.attach.list.aria")}
            className="mb-2 flex flex-wrap gap-1.5"
          >
            {attachments.map((attachment) => (
              <li
                key={attachment.id}
                className="flex max-w-full items-center gap-2 rounded-md border border-edge bg-surface px-2 py-1 text-xs text-primary"
              >
                {attachment.kind === "image" ? (
                  <span className="relative flex h-9 w-9 shrink-0 items-center justify-center overflow-hidden rounded border border-edge bg-surface">
                    <Icon name="image" size={14} className="text-muted" />
                    <img
                      src={chatAttachmentThumbnailUrl(attachmentMundo, attachment.id)}
                      alt=""
                      className="absolute inset-0 h-full w-full object-cover"
                      onError={(event) => {
                        event.currentTarget.style.display = "none";
                      }}
                    />
                  </span>
                ) : (
                  <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded border border-edge bg-surface text-[9px] font-semibold uppercase tracking-wide text-muted">
                    {attachment.kind}
                  </span>
                )}
                <span
                  className="max-w-[12rem] truncate"
                  title={
                    attachment.truncated
                      ? t("assistant.attach.truncated", { chars: attachment.chars })
                      : attachment.name
                  }
                >
                  {attachment.name}
                </span>
                <span className="text-muted">{attachment.chars}</span>
                <button
                  type="button"
                  onClick={() => removeAttachment(attachment.id)}
                  disabled={isSending}
                  aria-label={t("assistant.attach.remove.aria", { name: attachment.name })}
                  className="flex h-5 w-5 items-center justify-center rounded text-muted hover:text-primary disabled:opacity-50"
                >
                  <Icon name="close" size={12} />
                </button>
              </li>
            ))}
          </ul>
        )}
        {editingLast && (
          <div
            role="status"
            aria-live="polite"
            className="mb-2 flex items-center justify-between gap-2 rounded-md border border-action/40 bg-action/5 px-2.5 py-1.5 text-xs text-primary"
          >
            <span>{t("assistant.edit.banner")}</span>
            <button
              type="button"
              onClick={cancelEditLast}
              className="rounded px-1.5 py-0.5 text-muted transition-colors hover:text-primary"
            >
              {t("assistant.edit.cancel")}
            </button>
          </div>
        )}
        <div className="flex items-end gap-2">
          <textarea
            ref={composerRef}
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder={editingLast ? t("assistant.edit.banner") : t("assistant.composer.placeholder")}
            rows={2}
            className="min-w-0 flex-1 resize-none rounded-lg border border-edge bg-surface px-3 py-2 text-body text-primary placeholder:text-muted focus:border-action focus:outline-none focus:ring-1 focus:ring-action/50"
            disabled={confirmationPending || isSending}
          />
          <div className="flex shrink-0 items-center gap-1">
            <input
              ref={fileInputRef}
              type="file"
              accept=".docx,.pdf,.png,.jpg,.jpeg,.webp,.gif"
              onChange={handleFileChange}
              className="hidden"
              tabIndex={-1}
              aria-hidden="true"
              data-testid="assistant-attachment-input"
            />
            <button
              type="button"
              onClick={handleAttachClick}
              disabled={editingLast || confirmationPending || isSending || Boolean(attaching)}
              title={t("assistant.attach.hint")}
              className="flex h-9 w-9 items-center justify-center rounded-lg text-muted transition-colors hover:bg-surface-hover hover:text-primary disabled:opacity-50 disabled:cursor-not-allowed shrink-0"
              aria-label={t("assistant.attach.aria")}
            >
              <Icon name="upload" size={16} />
            </button>
            {VOICE_INPUT_UI_ENABLED && (
              <button
                type="button"
                onClick={handleMicClick}
                disabled={confirmationPending || whisperIsTranscribing}
                className={cn(
                  "flex h-9 w-9 items-center justify-center rounded-lg transition-colors shrink-0",
                  whisperStatus === "recording"
                    ? "bg-status-error text-primary animate-pulse"
                    : whisperStatus === "transcribing"
                      ? "text-action"
                      : "text-muted hover:text-primary hover:bg-surface-hover",
                )}
                aria-label={
                  whisperIsRecording
                    ? t("assistant.mic.stop")
                    : whisperIsTranscribing
                      ? t("assistant.mic.transcribing")
                      : t("assistant.mic.record")
                }
              >
                {whisperIsTranscribing ? (
                  <Icon name="spinner" size={16} className="animate-spin" />
                ) : (
                  <Icon
                    name={whisperIsRecording ? "stop" : "mic"}
                    size={16}
                  />
                )}
              </button>
            )}

            {isSending ? (
              <button
                type="button"
                onClick={cancelSend}
                className="flex h-9 w-9 items-center justify-center rounded-lg bg-action text-action-text hover:bg-action-hover transition-colors shrink-0"
                aria-label={t("assistant.stop.aria")}
                title={t("assistant.stop.aria")}
              >
                <Icon name="stop" size={16} />
              </button>
            ) : (
              <button
                type="button"
                onClick={handleSend}
                disabled={
                  confirmationPending ||
                  Boolean(attaching) ||
                  (editingLast
                    ? !input.trim()
                    : !input.trim() && attachments.length === 0)
                }
                className={cn(
                  "flex h-9 items-center justify-center rounded-lg bg-action text-action-text hover:bg-action-hover disabled:opacity-50 disabled:cursor-not-allowed transition-colors shrink-0",
                  editingLast ? "gap-1 px-3 text-xs font-medium" : "w-9",
                )}
                aria-label={editingLast ? t("assistant.edit.send") : t("assistant.send.aria")}
                title={editingLast ? t("assistant.edit.send") : t("assistant.send.aria")}
              >
                <Icon name="chevron-right" size={16} />
                {editingLast && <span>{t("assistant.edit.send")}</span>}
              </button>
            )}
          </div>
        </div>
        {editNotice && (
          <p role="status" aria-live="polite" className="mt-1 text-xs text-action">
            {editNotice}
          </p>
        )}
        <p className="mt-1 text-xs text-muted">
          {t("assistant.composer.hint")}
        </p>
      </div>
    </>
  );
}

/* ================================================================== */
/*  HistoryScreen                                                      */
/* ================================================================== */

interface HistoryScreenProps {
  sessions: ReturnType<typeof useAIAssistantSessions>["sessions"];
  activeSessionId: string | null;
  switchSession: (id: string) => void;
  createSession: () => void;
  onChatClick: () => void;
  forkSession: (id: string) => Promise<string | null>;
}

function HistoryScreen({
  sessions,
  activeSessionId,
  switchSession,
  createSession,
  onChatClick,
  forkSession,
}: HistoryScreenProps) {
  const { t, language: appLanguage } = useAppLanguage();
  const [menuSessionId, setMenuSessionId] = useState<string | null>(null);
  const [confirmSessionId, setConfirmSessionId] = useState<string | null>(null);
  const totalMessages = sessions.reduce(
    (acc, s) => acc + s.messages.length,
    0,
  );

  const handleSessionClick = useCallback(
    (id: string) => {
      setMenuSessionId(null);
      switchSession(id);
      onChatClick();
    },
    [switchSession, onChatClick],
  );

  const handleNewSession = useCallback(() => {
    createSession();
    onChatClick();
  }, [createSession, onChatClick]);

  const handleForkConfirm = useCallback(async () => {
    const targetId = confirmSessionId;
    setConfirmSessionId(null);
    if (!targetId) return;
    const createdId = await forkSession(targetId);
    if (createdId) onChatClick();
  }, [confirmSessionId, forkSession, onChatClick]);

  return (
    <>
      <div className="flex items-center justify-between border-b border-edge px-4 py-3 shrink-0">
        <div className="flex items-center gap-2 min-w-0">
          <div className="flex h-7 w-7 items-center justify-center rounded-md text-action shrink-0">
            <Icon name="history" size={16} />
          </div>
          <h2 className="text-body font-medium text-primary truncate">
            {t("assistant.history.title")}
          </h2>
        </div>
        <button
          type="button"
          onClick={handleNewSession}
          className="flex items-center gap-1 rounded-md bg-action px-2.5 py-1.5 text-xs font-medium text-action-text hover:bg-action-hover transition-colors shrink-0"
          aria-label={t("assistant.history.newAria")}
        >
          <Icon name="plus" size={12} />
          {t("assistant.history.new")}
        </button>
      </div>

      <div className="flex-1 overflow-y-auto py-2">
        {sessions.length === 0 ? (
          <div className="flex flex-col items-center justify-center h-full text-center px-4">
            <p className="text-xs text-muted">
              {t("assistant.history.empty")}
            </p>
          </div>
        ) : (
          <div className="space-y-0.5 px-2">
            {sessions.map((session) => {
              const menuOpen = menuSessionId === session.id;
              return (
                <div key={session.id} className="relative">
                  <div
                    className={cn(
                      "flex items-center gap-1 rounded-lg transition-colors",
                      session.id === activeSessionId
                        ? "bg-action/10 text-action"
                        : "text-muted hover:bg-surface-hover hover:text-primary",
                    )}
                  >
                    <button
                      type="button"
                      onClick={() => handleSessionClick(session.id)}
                      className="flex min-w-0 flex-1 items-center gap-3 px-3 py-2.5 text-left"
                    >
                      <Icon
                        name="file"
                        size={14}
                        className="shrink-0 text-inherit opacity-60"
                      />
                      <div className="flex-1 min-w-0">
                        <p className="text-xs font-medium truncate">
                          {session.title}
                        </p>
                        {session.forkedFrom && (
                          <p className="truncate text-[11px] text-inherit opacity-50">
                            {t("assistant.fork.from", { name: session.forkedFrom })}
                          </p>
                        )}
                        <p className="text-xs text-inherit opacity-50 mt-0.5">
                          {session.messages.length}{" "}
                          {session.messages.length === 1
                            ? t("assistant.count.messageOne")
                            : t("assistant.count.messageMany")}
                        </p>
                      </div>
                      <span className="text-xs text-inherit opacity-40 shrink-0">
                        {formatDate(session.createdAt, appLanguage)}
                      </span>
                    </button>
                    {session.guided && (
                      <button
                        type="button"
                        onClick={() => setMenuSessionId(menuOpen ? null : session.id)}
                        aria-label={t("assistant.history.menuAria")}
                        aria-haspopup="menu"
                        aria-expanded={menuOpen}
                        className="mr-1 flex h-7 w-7 shrink-0 items-center justify-center rounded-md text-inherit opacity-60 transition-colors hover:bg-surface-hover hover:opacity-100"
                      >
                        <Icon name="dots" size={14} />
                      </button>
                    )}
                  </div>
                  {menuOpen && session.guided && (
                    <div
                      role="menu"
                      className="absolute right-2 top-full z-10 mt-1 min-w-[14rem] rounded-lg border border-edge bg-surface-raised py-1 shadow-lg"
                    >
                      <button
                        type="button"
                        role="menuitem"
                        onClick={() => {
                          setMenuSessionId(null);
                          setConfirmSessionId(session.id);
                        }}
                        className="flex w-full items-center px-3 py-2 text-left text-xs text-primary transition-colors hover:bg-surface-hover"
                      >
                        {t("assistant.fork.menuItem")}
                      </button>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>

      {confirmSessionId && (
        <ConfirmDialog
          title={t("assistant.fork.title")}
          message={t("assistant.fork.body")}
          confirmLabel={t("assistant.fork.confirm")}
          onConfirm={() => void handleForkConfirm()}
          onClose={() => setConfirmSessionId(null)}
        >
          <p className="text-xs leading-snug text-muted">
            {t("assistant.fork.help")}
          </p>
        </ConfirmDialog>
      )}

      <div className="border-t border-edge px-4 py-2 shrink-0">
        <p className="text-xs text-muted text-center">
          {t("assistant.history.footer", {
            sessions: sessions.length,
            sessionWord:
              sessions.length === 1
                ? t("assistant.count.sessionOne")
                : t("assistant.count.sessionMany"),
            messages: totalMessages,
            messageWord:
              totalMessages === 1
                ? t("assistant.count.messageOne")
                : t("assistant.count.messageMany"),
          })}
        </p>
      </div>
    </>
  );
}

/* ================================================================== */
/*  Proposals screen                                                   */
/* ================================================================== */

interface ProposalsScreenProps {
  proposals: EditProposal[];
  onOpenProposal?: (proposal: EditProposal) => void;
  onBack: () => void;
}

/** Full-panel list of the world's pending ficha-edit proposals (any channel). */
function ProposalsScreen({
  proposals,
  onOpenProposal,
  onBack,
}: ProposalsScreenProps) {
  const { t } = useAppLanguage();
  return (
    <>
      <div className="flex items-center justify-between border-b border-edge px-4 py-3 shrink-0">
        <div className="flex items-center gap-2 min-w-0">
          <button
            type="button"
            onClick={onBack}
            className="flex h-7 w-7 items-center justify-center rounded-md text-muted hover:text-primary hover:bg-surface-hover transition-colors shrink-0"
            title={t("assistant.proposals.back")}
            aria-label={t("assistant.proposals.back")}
          >
            <Icon name="chevron-left" size={16} />
          </button>
          <div className="flex h-7 w-7 items-center justify-center rounded-md text-action shrink-0">
            <Icon name="diff" size={16} />
          </div>
          <h2 className="truncate text-body font-medium text-primary">
            {t("assistant.proposals.title")}
          </h2>
          {proposals.length > 0 && (
            <span className="inline-flex min-w-[1.25rem] shrink-0 items-center justify-center rounded-full bg-action px-1.5 py-0.5 text-[10px] font-semibold leading-none text-action-text">
              {proposals.length}
            </span>
          )}
        </div>
      </div>
      <div className="flex-1 overflow-y-auto px-3 py-3">
        {proposals.length === 0 ? (
          <div className="flex h-full flex-col items-center justify-center px-4 text-center">
            <p className="text-xs text-muted">
              {t("assistant.proposals.empty")}
            </p>
          </div>
        ) : (
          <ul className="space-y-2" data-testid="pending-edit-proposals">
            {proposals.map((proposal) => (
              <li
                key={proposal.proposal_id}
                className="rounded-lg border border-edge bg-surface-raised p-3"
              >
                <p className="break-all text-xs font-medium text-primary">
                  {proposal.target}
                </p>
                {proposal.rationale && (
                  <p className="mt-1 text-xs leading-snug text-muted">
                    {proposal.rationale}
                  </p>
                )}
                <div className="mt-2 flex items-center justify-end">
                  <button
                    type="button"
                    onClick={() => onOpenProposal?.(proposal)}
                    disabled={!onOpenProposal}
                    className="rounded-md bg-action px-2.5 py-1 text-xs font-medium text-action-text transition-colors hover:bg-action-hover disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    {onOpenProposal
                      ? t("assistant.proposals.review")
                      : t("assistant.proposals.openUnavailable")}
                  </button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
    </>
  );
}

/* ================================================================== */
/*  Main Sidebar                                                       */
/* ================================================================== */

/**
 * AI Assistant sidebar with chat sessions, markdown-rendered responses,
 * voice recording (Whisper), suggestions, and session history.
 *
 * Designed to be the content of the right panel in EditorLayout.
 * Uses useAIAssistantSessions for localStorage-persisted sessions.
 */
export function AIAssistantSidebar({
  mundo,
  section,
  filePath,
  onGuidedReview,
  onEditProposal,
  onStructureProposal,
  structureRefreshKey,
  editsRefreshKey,
  onPendingEditsCount,
  onBusyChange,
}: AIAssistantSidebarProps) {
  const [screen, setScreen] = useState<Screen>("chat");
  const sessions = useAIAssistantSessions(mundo, section, filePath);
  const isSending = sessions.isSending;
  // Report the in-flight state to the shell (EditorLayout holds the expanded
  // panel while the answer is written). The parent passes a stable setter.
  useEffect(() => {
    onBusyChange?.(isSending);
  }, [isSending, onBusyChange]);
  // Structural proposals (folder creation / file moves): read-only cards the
  // author opens in the central review surface; nothing is applied here.
  const [structureProposals, setStructureProposals] = useState<StructureProposal[]>([]);
  const refreshStructureProposals = useCallback(() => {
    if (!mundo) {
      setStructureProposals([]);
      return;
    }
    void fetchStructureProposals(mundo)
      .then((response) => setStructureProposals(response.items))
      .catch(() => {
        /* fail-open: a missing list never breaks the assistant panel */
      });
  }, [mundo]);
  useEffect(() => {
    refreshStructureProposals();
  }, [refreshStructureProposals, structureRefreshKey]);

  // Pending ficha-edit proposals inbox: lists the world's pending proposals
  // from ANY channel (app or Telegram) on mount/focus/refresh, not only after
  // an in-app turn. Read-only: opening one routes to the existing Diff.
  const [pendingEdits, setPendingEdits] = useState<EditProposal[]>([]);
  const refreshPendingEdits = useCallback(() => {
    if (!mundo) {
      setPendingEdits([]);
      return;
    }
    void fetchPendingEdits(mundo, 0)
      .then((response) => setPendingEdits(response.items))
      .catch(() => {
        /* fail-open: a missing inbox never breaks the chat */
      });
  }, [mundo]);
  useEffect(() => {
    refreshPendingEdits();
  }, [refreshPendingEdits, editsRefreshKey]);
  useEffect(() => {
    if (!mundo) return;
    const onFocus = () => refreshPendingEdits();
    window.addEventListener("focus", onFocus);
    return () => window.removeEventListener("focus", onFocus);
  }, [mundo, refreshPendingEdits]);
  useEffect(() => {
    onPendingEditsCount?.(pendingEdits.length);
  }, [pendingEdits.length, onPendingEditsCount]);
  // Assistant-driven ficha edits: when a turn finishes, fetch the pending
  // proposal it produced (created at/after the turn start) and open its Diff.
  // Read-only here; the author still confirms the confirmation-gated write.
  const wasSendingRef = useRef(false);
  const turnStartedAtRef = useRef(0);
  useEffect(() => {
    if (isSending && !wasSendingRef.current) {
      turnStartedAtRef.current = Date.now();
    } else if (!isSending && wasSendingRef.current && mundo) {
      refreshStructureProposals();
      refreshPendingEdits();
      if (onEditProposal) {
        const since = turnStartedAtRef.current;
        void fetchPendingEdits(mundo, since)
          .then((response) => {
            const proposal = response.items[0];
            if (proposal) onEditProposal(proposal);
          })
          .catch(() => {
            /* fail-open: no proposal just means the chat stands alone */
          });
      }
    }
    wasSendingRef.current = isSending;
  }, [isSending, mundo, onEditProposal, refreshStructureProposals, refreshPendingEdits]);
  const [guidedMethods, setGuidedMethods] = useState<GuidedMethodOption[]>([]);
  const [guidedMethodDefault, setGuidedMethodDefault] = useState<
    { skill_id: string; version: string } | null
  >(null);
  const consentToken = sessions.activeSession?.consentToken;
  const consentFlow = sessions.activeSession?.consentFlow;
  const guidedMethodSkillId =
    sessions.activeSession?.guided?.methodology?.skill_id ?? null;
  const guidedFlowId =
    consentFlow?.flow_id ??
    sessions.activeSession?.guided?.flow?.flow_id ??
    "guided-character";

  /** Eligible methods are fetched when the consent card or a running guided
   *  session needs to render the method, scoped to the session's flow. */
  useEffect(() => {
    if (!consentToken && !guidedMethodSkillId) return;
    let cancelled = false;
    getGuidedMethods(mundo, guidedFlowId)
      .then((response) => {
        if (cancelled) return;
        setGuidedMethods(response.methods);
        setGuidedMethodDefault(response.default);
      })
      .catch(() => {
        /* The factory option stays; the server validates the choice. */
      });
    return () => {
      cancelled = true;
    };
  }, [consentToken, guidedMethodSkillId, guidedFlowId, mundo]);

  const whisper = useWhisper({
    onTranscribed: useCallback(
      (text: string) => {
        sessions.sendMessage(text);
      },
      // eslint-disable-next-line react-hooks/exhaustive-deps
      [sessions.sendMessage],
    ),
  });

  const switchToChat = useCallback(() => setScreen("chat"), []);
  const switchToHistory = useCallback(() => setScreen("history"), []);
  const switchToProposals = useCallback(() => {
    refreshPendingEdits();
    setScreen("proposals");
  }, [refreshPendingEdits]);

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      {screen === "chat" ? (
        <ChatScreen
          mundo={mundo}
          section={section}
          filePath={filePath}
          activeSession={sessions.activeSession}
          isSending={sessions.isSending}
          error={sessions.error}
          activity={sessions.activity}
          evidence={sessions.evidence}
          sendMessage={sessions.sendMessage}
          cancelSend={sessions.cancelSend}
          retryLastTurn={sessions.retryLastTurn}
          attachDocument={sessions.attachDocument}
          removeAttachment={sessions.removeAttachment}
          attaching={sessions.attaching}
          whisperStatus={whisper.status}
          whisperIsRecording={whisper.isRecording}
          whisperIsTranscribing={whisper.isTranscribing}
          whisperStartRecording={whisper.startRecording}
          whisperStopRecording={whisper.stopRecording}
          whisperError={whisper.error}
          onHistoryClick={switchToHistory}
          onNewChat={sessions.createSession}
          pendingEditCount={pendingEdits.length}
          onProposalsClick={switchToProposals}
          onGuidedReview={onGuidedReview}
          structureProposals={structureProposals}
          onStructureProposal={onStructureProposal}
          resolveGuidedProposal={sessions.resolveGuidedProposal}
          resolveGuidedConsent={sessions.resolveGuidedConsent}
          guidedMethods={guidedMethods}
          guidedMethodDefault={guidedMethodDefault}
          consentFlow={consentFlow}
          requestGuidedReview={sessions.requestGuidedReview}
          forkSession={sessions.forkSession}
          canEditLast={sessions.canEditLast}
          editLastMessage={sessions.editLastMessage}
          rewindLastTurn={sessions.rewindLastTurn}
        />
      ) : screen === "history" ? (
        <HistoryScreen
          sessions={sessions.sessions}
          activeSessionId={sessions.activeSessionId}
          switchSession={sessions.switchSession}
          createSession={sessions.createSession}
          onChatClick={switchToChat}
          forkSession={sessions.forkSession}
        />
      ) : (
        <ProposalsScreen
          proposals={pendingEdits}
          onOpenProposal={onEditProposal}
          onBack={switchToChat}
        />
      )}
    </div>
  );
}

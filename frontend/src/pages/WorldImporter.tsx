import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useWorlds } from "@/hooks/useWorlds";
import { WikiHomeLayout } from "@/components/templates/WikiHomeLayout";
import { Button } from "@/components/atoms/Button";
import { Icon } from "@/components/atoms/Icon";
import { Badge } from "@/components/atoms/Badge";
import { Spinner } from "@/components/atoms/Spinner";
import { ErrorBanner } from "@/components/organisms/ErrorBanner";
import { EmptyState } from "@/components/organisms/EmptyState";
import { ConfirmDialog } from "@/components/organisms/ConfirmDialog";
import { MarkdownViewer } from "@/components/organisms/MarkdownViewer";
import { getMediaUrl, startLocalDevSession } from "@/api/wiki";
import { ApiError } from "@/api/types";
import { VisionSuggestionCard } from "@/components/molecules/VisionSuggestionCard";
import type {
  AppLanguage,
  ClassificationSuggestion,
  EnrichmentStatus,
  FrontmatterState,
  ImportCandidate,
  ImportExecutionOutcome,
  ImportImagePlacement,
  ImportJob,
  ImportSuggestion,
  ImportSourceKind,
  MediaDiagnostic,
  RelationshipSuggestion,
  VisionSuggestion,
} from "@/api/types";
import {
  analyzeImportJob,
  approveImportGroups,
  cancelImportJob,
  createImportJob,
  deleteImportJob,
  executeImport,
  getImportJob,
  getImportReview,
  IMPORT_MAX_FILE_BYTES,
  IMPORT_MAX_JOB_BYTES,
  IMPORT_SYSTEM_DIRS,
  listImportJobs,
  postReviewDecisions,
  resumeImportJob,
  rollbackImportJob,
  streamImportFile,
  updateImportSections,
  waitForJobTerminal,
} from "@/api/importer";
import { VALID_SECTIONS } from "@/lib/constants";
import { cn } from "@/lib/utils";
import { localizeApiError } from "@/i18n/errors";
import { useAppLanguage } from "@/hooks/useAppLanguage";
import type { MessageKey, TFunction } from "@/i18n/messages";

// ---------------------------------------------------------------------------
// World Importer — accessible, preservation-first import workflow (slice 3).
//
// Flow: select sources → analyze (read-only) → review + grouped approval →
// gated import → result. Write actions stay disabled until an explicit
// approval binds the reviewed diagnosis; the server is the authority for
// every state and the UI never implies success early.
// ---------------------------------------------------------------------------

// Classifier (BLOQUE 1 piece 1): per-document section choice offered by the
// importer. Local on purpose — deliberately NOT shared with VALID_SECTIONS,
// which also carries the full set. The server validates the same allow-list
// (CLASSIFIER_SECTIONS in import_router.py); this constant only pre-fills the
// dropdown (advisory, D2).
export const CLASSIFIER_SECTIONS = ["lore", "personajes", "referencias"] as const;
export type ClassifierSection = (typeof CLASSIFIER_SECTIONS)[number];

/** Bytes of file head scanned by the classifier heuristic. */
/** Catalogue key for a classifier section's display label (values stay lowercase). */
const CLASSIFIER_SECTION_KEYS: Record<ClassifierSection, MessageKey> = {
  lore: "section.lore",
  personajes: "section.personajes",
  referencias: "section.referencias",
};

function sectionKey(section: string): MessageKey {
  return CLASSIFIER_SECTION_KEYS[section as ClassifierSection] ?? "section.lore";
}

type Step = "select" | "analyzing" | "review" | "result";
type ReviewStage = "review" | "destinations" | "import";

interface SelectedSource {
  file: File;
  relative: string;
  size: number;
}

interface ApprovalGroup {
  id: string;
  label: string;
  description: string;
  count: number;
  requiresReview?: boolean;
}

const STORAGE_PREFIX = "demiurgos-importer-job:";

function storageKey(mundo: string): string {
  return `${STORAGE_PREFIX}${mundo}`;
}

function formatBytes(bytes: number): string {
  if (bytes >= 1024 ** 3) return `${(bytes / 1024 ** 3).toFixed(2)} GB`;
  if (bytes >= 1024 ** 2) return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
  if (bytes >= 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${bytes} B`;
}

/** Locale-friendly date for history rows (slice 2, IM-2.5). */
function formatHistoryDate(iso: string, language: AppLanguage): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(language, {
    year: "numeric", month: "short", day: "2-digit",
    hour: "2-digit", minute: "2-digit",
  });
}

/** mm:ss elapsed counter for the live analysis/monitoring view. */
function formatElapsed(seconds: number): string {
  const m = Math.floor(seconds / 60);
  const s = seconds % 60;
  return `${m}:${s.toString().padStart(2, "0")}`;
}

/** Catalogue key for import-job states (server enum, kept honest). */
function historyStateKey(state: ImportJob["state"]): MessageKey {
  switch (state) {
    case "pending": return "importer.state.pending";
    case "intaking": return "importer.state.intaking";
    case "analyzing": return "importer.state.analyzing";
    case "review": return "importer.state.review";
    case "approved": return "importer.state.approved";
    case "executing": return "importer.state.executing";
    case "completed": return "importer.state.completed";
    case "cancelled": return "importer.state.cancelled";
    case "failed": return "importer.state.failed";
    case "rolled_back": return "importer.state.rolledBack";
  }
}

function historyStateVariant(state: ImportJob["state"]): "default" | "info" | "warning" | "success" | "error" {
  switch (state) {
    case "completed":
    case "approved":
      return "success";
    case "failed":
    case "rolled_back":
      return "error";
    case "cancelled":
      return "warning";
    case "review":
    case "executing":
    case "analyzing":
    case "intaking":
      return "info";
    case "pending":
    default:
      return "default";
  }
}

/** Catalogue key + badge variant for a candidate's frontmatter enrichment state. */
function frontmatterStateBadge(
  state: FrontmatterState,
): { labelKey: MessageKey; variant: "default" | "success" | "warning" } {
  switch (state) {
    case "generated":
      return { labelKey: "importer.frontmatter.generated", variant: "success" };
    case "fallback":
      return { labelKey: "importer.frontmatter.fallback", variant: "warning" };
    case "manual":
    default:
      return { labelKey: "importer.frontmatter.manual", variant: "default" };
  }
}

/** Unresolved reference-style media spans (``![][key]`` without definition). */
function unresolvedMedia(candidate: ImportCandidate): MediaDiagnostic[] {
  return candidate.media_diagnostics.filter((d) => d.status === "unresolved");
}

const ISSUE_MINIMUM_GROUPS: { tokens: string[]; labelKey: MessageKey }[] = [
  {
    tokens: ["date", "fecha", "orden", "temporal"],
    labelKey: "importer.issue.minimum.date",
  },
  {
    tokens: [
      "deseo",
      "motivacion",
      "motivación",
      "motivation",
      "desire",
      "goal",
      "objetivo",
    ],
    labelKey: "importer.issue.minimum.motivation",
  },
];

function issueText(
  issue: Record<string, unknown>,
  ...keys: string[]
): string {
  for (const key of keys) {
    const value = issue[key];
    if (typeof value === "string" && value.trim()) return value.trim();
  }
  return "";
}

/**
 * Translate a server OKF issue into actionable user copy. Backend messages
 * are English diagnostics with raw field lists; the UI never surfaces them
 * verbatim. Unknown codes fall back to the server message so nothing is lost.
 */
function humanizeIssue(
  issue: Record<string, unknown>,
  t: TFunction,
  typeHint?: string | null,
): string {
  const code = issueText(issue, "code");
  const field = issueText(issue, "field");
  const reference = issueText(issue, "reference");
  const rawType = typeHint?.trim() || issueText(issue, "entity_type");
  const type = rawType
    ? rawType.charAt(0).toUpperCase() + rawType.slice(1)
    : "?";

  switch (code) {
    case "missing-minimum": {
      const fields = field
        .toLowerCase()
        .split(/[^a-záéíóúñü]+/)
        .filter(Boolean);
      const group = ISSUE_MINIMUM_GROUPS.find((candidate) =>
        candidate.tokens.some((token) => fields.includes(token)),
      );
      if (group) {
        return t("importer.issue.minimumWithType", {
          type,
          field: t(group.labelKey),
        });
      }
      return t("importer.issue.minimumGeneric", {
        type,
        fields: field || t("importer.issue.unknownField"),
      });
    }
    case "identity-collision":
      return t("importer.issue.identityCollision", { reference });
    case "path-collision":
      return t("importer.issue.pathCollision", { reference });
    case "duplicate-target":
      return t("importer.issue.duplicateTarget", { reference });
    case "section-ambiguous":
      return t("importer.issue.sectionAmbiguous");
    case "section-move-old-copy":
      return t("importer.issue.sectionMoveOldCopy", { reference });
    case "version":
      return t("importer.issue.version");
    case "unresolved-reference":
      return t("importer.issue.unresolvedReference", { reference });
    case "ambiguous-reference":
      return t("importer.issue.ambiguousReference", { reference });
    case "identity":
      return t("importer.issue.identity");
    default: {
      const message = issueText(issue, "message");
      return message || t("importer.issue.generic");
    }
  }
}

function blockingIssues(
  candidate: ImportCandidate,
): Record<string, unknown>[] {
  return candidate.okf_issues.filter(
    (issue) =>
      !(
        issue &&
        typeof issue === "object" &&
        (issue as { advisory?: boolean }).advisory === true
      ),
  );
}

function candidateNeedsReview(candidate: ImportCandidate): boolean {
  return (
    candidate.status === "conflict" ||
    blockingIssues(candidate).length > 0 ||
    candidate.images.some((i) => i.placement_status === "ambiguous")
  );
}

function candidateReviewReason(
  candidate: ImportCandidate,
  t: TFunction,
): string {
  const blocking = blockingIssues(candidate);
  if (blocking.length > 0) {
    return humanizeIssue(blocking[0], t, candidate.frontmatter?.type);
  }
  if (candidate.images.some((i) => i.placement_status === "ambiguous")) {
    return t("importer.candidate.ambiguous");
  }
  return t("importer.issue.generic");
}

/**
 * Opción A — a history row is manually deletable only when it is terminal
 * (audit/debug kept by default but removable on demand) or an empty review.
 * A ``review`` with candidates is pending approval and is never deletable;
 * ``file_count`` mirrors the candidate count for a review job.
 */
function canDeleteHistoryJob(entry: ImportJob): boolean {
  return (
    entry.state === "completed" ||
    entry.state === "failed" ||
    entry.state === "rolled_back" ||
    (entry.state === "review" && entry.file_count === 0)
  );
}

/** System/transversal folders and hidden segments are never importable (W10/UI2). */
function isExcludedSourcePath(relative: string): boolean {
  const parts = relative.split("/").filter(Boolean);
  return parts.some(
    (part) =>
      part.startsWith(".") ||
      (IMPORT_SYSTEM_DIRS as readonly string[]).includes(part),
  );
}

/** Map a thrown error to honest, actionable copy for the importer flow. */
function importErrorMessage(err: unknown, t: TFunction): string {
  if (err instanceof ApiError) {
    if (err.status === 401) {
      return t("importer.error.sessionExpired");
    }
    if (err.status === 0) {
      return t("importer.error.connect");
    }
    return localizeApiError(err, t);
  }
  return err instanceof Error ? err.message : t("importer.error.generic");
}

/** Editor link for an executed target like `lore/ciudades/X.md`. */
function editorPathForTarget(mundo: string, target: string): string {
  const segments = target.split("/");
  const section = segments[0];
  if (section && (VALID_SECTIONS as readonly string[]).includes(section)) {
    const rest = segments
      .slice(1)
      .map((s) => encodeURIComponent(s))
      .join("/");
    return `/wiki/${encodeURIComponent(mundo)}/${section}/${rest}`;
  }
  return `/wiki/${encodeURIComponent(mundo)}`;
}

/** Typed folder-picker attributes (webkitdirectory is not in stock types). */
type FolderInputAttrs = React.InputHTMLAttributes<HTMLInputElement> & {
  webkitdirectory?: string;
  directory?: string;
};

/**
 * Phase checklist for the slow analysis step (Windows-10-installer style).
 *
 * The previous progress bar was misleading: it jumped to ~80% once the parallel
 * chunks finished, then sat frozen on "ficha 60 de 60" while the doc-wide
 * last-filter recovery ran (it never updated the counter). A checklist with
 * discrete phases + a ficha counter reads as real progress instead. The stage
 * comes straight from the server's `progress_stage` (the funnel emits
 * "Consultando asistente — ficha X de Y" per chunk and "Recuperando fichas
 * pendientes" when the last filter starts).
 */
function Checklist({
  stage,
}: {
  stage: string;
  pct: number | null;
}) {
  const { t } = useAppLanguage();
  const consulting = stage.includes("Consultando asistente");
  const recovering = stage.includes("Recuperando fichas pendientes");
  const fichaMatch = stage.match(/ficha (\d+) de (\d+)/);
  // Sub-step the assistant is on inside "Consultando asistente" (the server
  // emits "resumiendo fichas" / "generando metadatos y relaciones").
  const substep = stage.includes("generando metadatos")
    ? t("importer.checklist.generating")
    : stage.includes("resumiendo") || (consulting && !fichaMatch)
      ? t("importer.checklist.summarizing")
      : undefined;
  const consultDetail = [
    substep,
    fichaMatch
      ? t("importer.checklist.fichaProgress", { index: fichaMatch[1], total: fichaMatch[2] })
      : undefined,
  ]
    .filter(Boolean)
    .join(" · ");
  const steps = [
    { id: "analyze", label: t("importer.checklist.analyzing"), done: true, current: false, detail: undefined as string | undefined },
    {
      id: "consult",
      label: t("importer.checklist.consulting"),
      done: recovering,
      current: consulting && !recovering,
      detail: consultDetail || undefined,
    },
    {
      id: "recover",
      label: t("importer.checklist.recovering"),
      done: false,
      current: recovering,
      detail: recovering ? t("importer.checklist.lastFilter") : undefined,
    },
  ];

  return (
    <ul className="mt-4 space-y-2" role="status" aria-live="polite">
      {steps.map((s) => (
        <li key={s.id} className="flex items-center gap-2 text-small">
          <span
            aria-hidden
            className={cn(
              "flex h-4 w-4 shrink-0 items-center justify-center",
              s.done ? "text-status-success" : s.current ? "text-action" : "text-muted",
            )}
          >
            {s.done ? (
              <Icon name="check" size={14} />
            ) : s.current ? (
              <Spinner size="sm" />
            ) : (
              <span className="block h-1.5 w-1.5 rounded-full bg-muted/50" />
            )}
          </span>
          <span className={cn(s.current ? "text-primary" : "text-muted")}>
            {s.label}
            {s.detail && <span className="ml-1 text-muted">· {s.detail}</span>}
          </span>
        </li>
      ))}
    </ul>
  );
}

/** Relation-quality tags -> catalogue keys (the API sends the tag). */
const RELATION_QUALITY_LABEL_KEYS = {
  "false-orphan": "importer.candidate.quality.false-orphan",
  standalone: "importer.candidate.quality.standalone",
  "non-entity": "importer.candidate.quality.non-entity",
} as const;

export default function WorldImporter() {
  const navigate = useNavigate();
  const { language, t } = useAppLanguage();
  const { mundo } = useParams<{ mundo: string }>();
  const { worlds, isLoading: worldsLoading } = useWorlds();

  const [step, setStep] = useState<Step>("select");
  const [sourceKind, setSourceKind] = useState<ImportSourceKind>("loose");
  const [sources, setSources] = useState<SelectedSource[]>([]);
  const [excludedCount, setExcludedCount] = useState(0);
  const [precheckError, setPrecheckError] = useState<string | null>(null);

  const [job, setJob] = useState<ImportJob | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const [analyzing, setAnalyzing] = useState(false);
  const [importing, setImporting] = useState(false);
  const [phaseMessage, setPhaseMessage] = useState("");
  const [streamProgress, setStreamProgress] = useState<{
    fileIndex: number;
    fileCount: number;
    streamed: number;
    total: number;
  } | null>(null);
  /** Server-owned analysis progress (stage + honest coarse percent). */
  const [analysisProgress, setAnalysisProgress] = useState<{
    stage: string;
    pct: number | null;
  } | null>(null);
  /** True while monitoring a job whose analyze POST timed out/lost connection. */
  const [monitoringAfterTimeout, setMonitoringAfterTimeout] = useState(false);
  /** Elapsed seconds since the analysis step started (monitoring UX). */
  const [elapsedSec, setElapsedSec] = useState(0);

  const [candidates, setCandidates] = useState<ImportCandidate[]>([]);
  // Auto-section destination update in flight (candidate id or "__group__").
  const [sectionUpdatingId, setSectionUpdatingId] = useState<string | null>(null);
  // The review digest is never displayed; confirm closes the reviewed
  // diagnosis and approve + execute run as one explicitly confirmed action.
  const [confirmImportOpen, setConfirmImportOpen] = useState(false);
  const [confirmChangeSourcesOpen, setConfirmChangeSourcesOpen] =
    useState(false);
  const [reviewStageChoice, setReviewStageChoice] = useState<ReviewStage | null>(null);
  const [reviewDecisions, setReviewDecisions] = useState<
    Map<string, "include" | "exclude">
  >(new Map());
  const [openCandidateId, setOpenCandidateId] = useState<string | null>(null);
  const [scrollTargetId, setScrollTargetId] = useState<string | null>(null);
  const [outcomes, setOutcomes] = useState<ImportExecutionOutcome[]>([]);
  const [error, setError] = useState<string | null>(null);
  // A 401 means the local session is missing/expired (e.g., server restart):
  // offer one-click local sign-in instead of a dead-end error.
  const [sessionExpired, setSessionExpired] = useState(false);
  function reportImportError(cause: unknown): void {
    if (cause instanceof ApiError && cause.status === 401) {
      setSessionExpired(true);
      // Local-dev: silently re-establish the loopback session and return the
      // author to the flow (sources preserved) instead of stranding them.
      void startLocalDevSession()
        .then(() => {
          setSessionExpired(false);
          setError(null);
          if (!jobId) {
            setAnalyzing(false);
            setStep("select");
          }
        })
        .catch(() => {
          // Credentials mode or real auth failure: keep the visible prompt.
        });
    }
    setError(importErrorMessage(cause, t));
  }
  const [resumeNotice, setResumeNotice] = useState<string | null>(null);
  const [restoring, setRestoring] = useState(true);
  // True when the recovered job is stuck in "intaking" — the file is already
  // on the server spool, so the user can skip re-selection and go straight to
  // analyze. Cleared on resetAll or when the user picks new files.
  const [resumeIntaking, setResumeIntaking] = useState(false);
  // Enrichment (Hermes summaries/type/relationships) ALWAYS runs — it
  // produces the indexable OKF metadata the graph needs. There is no UI
  // opt-out: a checkbox the user could uncheck by accident would silently
  // strip fichas of type/relationships. (The API still honors an explicit
  // ``enrich: false`` for future power-user surfaces.)
  const [enrichmentStatus, setEnrichmentStatus] =
    useState<EnrichmentStatus>("disabled");
  /** Per-suggestion review state, indexed by suggestion id. */
  const [suggestionDecisions, setSuggestionDecisions] = useState<
    Map<string, "approved" | "rejected">
  >(new Map());
  /** Set of suggestion IDs the user has actually approved (used by execute). */
  const [approvedSuggestionIds, setApprovedSuggestionIds] = useState<string[]>(
    [],
  );
  /** True while a decisions POST is in flight (per-suggestion button disables). */
  const [decidingSuggestionId, setDecidingSuggestionId] = useState<string | null>(
    null,
  );

  // --- history (slice 2, IM-2.5) ----------------------------------------
  // Server-owned, principal-scoped history surfaced via GET /api/{m}/imports.
  // The server is authoritative; outage keeps the last good page and shows a
  // stale-banner so we never promote cached data as fresh.
  const [history, setHistory] = useState<ImportJob[]>([]);
  const [historyCursor, setHistoryCursor] = useState<string | null>(null);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyOutage, setHistoryOutage] = useState(false);
  // A 401 means the history endpoint needs a local session, not that the
  // server is down; surface the exact next step instead of a stale banner.
  const [historyNeedsAuth, setHistoryNeedsAuth] = useState(false);

  // Opción A — manual reaping of terminal jobs. The target is held in state
  // until the ConfirmDialog is confirmed; a pending delete disables the dialog.
  const [deleteTarget, setDeleteTarget] = useState<ImportJob | null>(null);
  const [deleting, setDeleting] = useState(false);

  const fileInputRef = useRef<HTMLInputElement>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);

  const worldExists = worlds.some((w) => w.name === mundo);

  // --- persisted job recovery (cancel/resume across reloads) ------------

  const persistJob = useCallback(
    (id: string, kind: ImportSourceKind) => {
      if (!mundo) return;
      try {
        sessionStorage.setItem(
          storageKey(mundo),
          JSON.stringify({ jobId: id, sourceKind: kind }),
        );
      } catch {
        // storage unavailable — the flow continues without reload recovery
      }
    },
    [mundo],
  );

  const clearPersistedJob = useCallback(() => {
    if (!mundo) return;
    try {
      sessionStorage.removeItem(storageKey(mundo));
    } catch {
      // ignore
    }
  }, [mundo]);

  /**
   * Monitor a job whose analysis is still processing on the server.
   *
   * Shared by two paths: (1) reload/recovery of a job found in
   * ``pending``/``analyzing``, and (2) the analyze POST that timed out or
   * lost connection. Both poll GET until the job leaves the processing
   * states, render the server-owned stage/percentage, and land on review
   * (or a terminal error) without asking the user to reselect sources.
   */
  const monitorJob = useCallback(
    async (id: string, message: string) => {
      if (!mundo) return;
      setAnalyzing(true);
      setMonitoringAfterTimeout(true);
      setPhaseMessage(message);
      try {
        const terminal = await waitForJobTerminal(mundo, id, (job) => {
          setAnalysisProgress({
            stage: job.progress_stage || "Analizando",
            pct: job.progress_pct ?? null,
          });
        });
        setJob(terminal);
        if (terminal.state === "failed") {
          setStep("result");
          setError(
            terminal.error || t("importer.error.analysisFailed"),
          );
          return;
        }
        const review = await getImportReview(mundo, id);
        setCandidates(review.candidates);
        setJob(review.job);
        setEnrichmentStatus(review.enrichment_status ?? "disabled");
        setResumeIntaking(false);
        setStep("review");
      } catch (monitorErr) {
        reportImportError(monitorErr);
        setPhaseMessage("");
        setStep("result");
      } finally {
        setAnalyzing(false);
        setMonitoringAfterTimeout(false);
      }
    },
    [mundo, t],
  );

  /**
   * Mirror live analysis progress from the server while the blocking ``analyze``
   * POST is in flight.
   *
   * The analyze endpoint is a long synchronous POST that only returns when the
   * analysis is terminal, but the server writes ``progress_stage`` /
   * ``progress_pct`` to the store as each phase completes. Without this loop the
   * Web App shows only a static spinner and then flashes a <1s progress bar from
   * the terminal job right before review. This poller reads the server-owned
   * progress during the POST and stops when the caller's ``finally`` runs. The
   * POST stays the authority for the terminal state; poll failures are ignored,
   * never treated as a server failure.
   */
  const startLiveProgressPoll = useCallback(
    (mundo: string, jobId: string): (() => void) => {
      let stopped = false;
      const poll = async () => {
        while (!stopped) {
          try {
            const { job: live } = await getImportJob(mundo, jobId);
            setAnalysisProgress({
              stage: live.progress_stage || "Analizando",
              pct: live.progress_pct ?? null,
            });
            if (
              live.state !== "pending" &&
              live.state !== "intaking" &&
              live.state !== "analyzing"
            ) {
              // Terminal — the POST is about to resolve; stop polling.
              break;
            }
          } catch {
            // Transient poll failure — the POST is the source of truth.
          }
          await new Promise((resolve) => setTimeout(resolve, 1_500));
        }
      };
      void poll();
      return () => {
        stopped = true;
      };
    },
    [],
  );

  /**
   * Drive the page into a known job's UI state from a server-confirmed job.
   * Shared between sessionStorage recovery and the "open from history"
   * handler so both paths go through the same branching on
   * ``ImportJob.state``. The server is the authority — if the job vanished
   * (404) the caller is responsible for clearing the local pointer.
   */
  const restoreJobState = useCallback(
    async (existing: ImportJob) => {
      if (!mundo) return;
      setJobId(existing.job_id);
      setSourceKind(existing.source_kind);
      setJob(existing);
      setResumeNotice(null);
      if (existing.state === "review" || existing.state === "approved") {
        try {
          const review = await getImportReview(mundo, existing.job_id);
          setCandidates(review.candidates);
          setStep("review");
        } catch (err) {
          reportImportError(err);
          setStep("result");
        }
      } else if (existing.state === "intaking") {
        // File is already on the server spool — the user can continue
        // analysis directly without re-selecting files.
        setStep("select");
        setResumeIntaking(true);
        setResumeNotice(
          t("importer.notice.intaking"),
        );
      } else if (existing.state === "pending" || existing.state === "analyzing") {
        // The server is still processing this job — monitor it live instead
        // of asking the user to reselect sources.
        setResumeIntaking(false);
        setStep("analyzing");
        void monitorJob(existing.job_id, t("importer.error.monitoringResume"));
      } else if (existing.state === "executing") {
        setResumeIntaking(false);
        setStep("select");
        setResumeNotice(
          t("importer.notice.interrupted"),
        );
      } else {
        // Terminal: completed / failed / cancelled / rolled_back.
        setOutcomes([]);
        setStep("result");
        // Terminal jobs must not keep prompting recovery on every reload.
        clearPersistedJob();
      }
    },
    [mundo, clearPersistedJob, monitorJob, t],
  );

  useEffect(() => {
    if (!mundo || worldsLoading) {
      return;
    }
    if (!worldExists) {
      setRestoring(false);
      return;
    }
    let stored: {
      jobId: string;
      sourceKind: ImportSourceKind;
      sections?: Record<string, string>;
    } | null = null;
    try {
      stored = JSON.parse(sessionStorage.getItem(storageKey(mundo)) ?? "null");
    } catch {
      stored = null;
    }
    if (!stored?.jobId) {
      setRestoring(false);
      return;
    }
    let cancelled = false;
    (async () => {
      try {
        const { job: existing } = await getImportJob(mundo, stored!.jobId);
        if (cancelled) return;
        await restoreJobState(existing);
      } catch (err) {
        // 404: the server no longer knows this job (deleted, expired, or
        // a different session cleared it). Drop the local pointer so we do
        // not keep retrying on every navigation.
        if (err instanceof ApiError && err.status === 404) {
          clearPersistedJob();
          setError(t("importer.error.savedJobGone"));
        }
        // Other failures (network / 5xx): leave sessionStorage intact so
        // the user can retry on the next mount.
      } finally {
        if (!cancelled) setRestoring(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [mundo, worldsLoading, worldExists, restoreJobState, clearPersistedJob, t]);

  // --- history loader (slice 2, IM-2.5) ----------------------------------
  //
  // The list is principal-scoped on the server. On outage we keep the last
  // successful page in state (the server already filtered it for this user)
  // and surface a "stale" indicator with a retry button — the UI never
  // promotes cached data as fresh.
  const loadHistory = useCallback(
    async (cursor: string | null = null) => {
      if (!mundo) return;
      setHistoryLoading(true);
      try {
        const page = await listImportJobs(mundo, { limit: 20, cursor });
        setHistory((prev) =>
          cursor ? [...prev, ...page.jobs] : page.jobs,
        );
        setHistoryCursor(page.next_cursor);
        setHistoryOutage(false);
        setHistoryNeedsAuth(false);
      } catch (err) {
        // Outage: keep the previous page in state so the user can still
        // browse what they last saw — but flag it as stale so we never
        // pretend cached data is authoritative. A 401 is not an outage:
        // it means this origin needs a local session before listing history.
        const authError = err instanceof ApiError && err.status === 401;
        setHistoryNeedsAuth(authError);
        if (authError) setSessionExpired(true);
        setHistoryOutage(true);
      } finally {
        setHistoryLoading(false);
      }
    },
    [mundo],
  );

  const handleStartLocalSession = useCallback(async () => {
    let started = false;
    try {
      await startLocalDevSession();
      started = true;
    } catch {
      // Keep the prompt visible: the author can retry or sign in from Profile.
    }
    if (started) {
      setSessionExpired(false);
      setHistoryNeedsAuth(false);
      setError(null);
      // A failed initial create/analyze has no recoverable job: return to
      // the selection step (sources are still selected) after signing in.
      if (!jobId) {
        setAnalyzing(false);
        setStep("select");
      }
    }
    await loadHistory(null);
  }, [loadHistory, jobId]);

  useEffect(() => {
    if (!mundo || worldsLoading || !worldExists) return;
    void loadHistory(null);
  }, [mundo, worldsLoading, worldExists, loadHistory]);

  /** Resume a job surfaced from the history list (slice 2, IM-2.5). */
  const handleOpenFromHistory = useCallback(
    async (entry: ImportJob) => {
      if (!mundo) return;
      persistJob(entry.job_id, entry.source_kind);
      await restoreJobState(entry);
    },
    [mundo, persistJob, restoreJobState],
  );

  /** Opción A — confirm-gated manual delete of a terminal job. */
  const handleDeleteJob = useCallback(
    async (entry: ImportJob) => {
      if (!mundo) return;
      setDeleting(true);
      setError(null);
      try {
        await deleteImportJob(mundo, entry.job_id);
        setDeleteTarget(null);
        // If the deleted job was the one being viewed, drop the local pointer
        // and return to a fresh selection; otherwise just refresh the history.
        if (jobId === entry.job_id) {
          clearPersistedJob();
          setJob(null);
          setJobId(null);
          setStep("select");
        }
        await loadHistory(null);
      } catch (err) {
        reportImportError(err);
        setDeleteTarget(null);
      } finally {
        setDeleting(false);
      }
    },
    [mundo, jobId, loadHistory, clearPersistedJob, t],
  );

  // --- focus management: the step heading receives focus on transitions ---
  useEffect(() => {
    headingRef.current?.focus();
  }, [step]);

  // --- analysis elapsed timer (monitoring UX) -----------------------------
  useEffect(() => {
    if (step !== "analyzing") {
      setElapsedSec(0);
      return;
    }
    const id = window.setInterval(() => {
      setElapsedSec((s) => s + 1);
    }, 1000);
    return () => window.clearInterval(id);
  }, [step]);

  const resetAll = useCallback(() => {
    setStep("select");
    setSources([]);
    setExcludedCount(0);
    setPrecheckError(null);
    setJob(null);
    setJobId(null);
    setCandidates([]);
    setConfirmImportOpen(false);
    setReviewDecisions(new Map());
    setOutcomes([]);
    setError(null);
    setResumeNotice(null);
    setPhaseMessage("");
    setStreamProgress(null);
    setAnalysisProgress(null);
    setMonitoringAfterTimeout(false);
    setElapsedSec(0);
    setAnalyzing(false);
    setImporting(false);
    setEnrichmentStatus("disabled");
    setSuggestionDecisions(new Map());
    setApprovedSuggestionIds([]);
    setDecidingSuggestionId(null);
    setResumeIntaking(false);
    clearPersistedJob();
  }, [clearPersistedJob]);

  // --- source selection ---------------------------------------------------

  const handleSourceKind = (kind: ImportSourceKind) => {
    setSourceKind(kind);
    setSources([]);
    setExcludedCount(0);
    setPrecheckError(null);
    setError(null);
    if (fileInputRef.current) fileInputRef.current.value = "";
  };

  const handleFilesChange = async (event: React.ChangeEvent<HTMLInputElement>) => {
    const list = Array.from(event.target.files ?? []);
    if (list.length === 0) return;
    // User picked new files — the resume-intaking shortcut no longer applies.
    setResumeIntaking(false);
    const selected: SelectedSource[] = [];
    let excluded = 0;
    for (const file of list) {
      const webkitRelative = (file as File & { webkitRelativePath?: string })
        .webkitRelativePath;
      const relative =
        sourceKind === "folder" && webkitRelative
          ? webkitRelative
          : file.name;
      if (isExcludedSourcePath(relative)) {
        excluded += 1;
        continue;
      }
      selected.push({ file, relative, size: file.size });
    }
    setExcludedCount(excluded);
    setSources(selected);
    setConfirmImportOpen(false);
    setReviewDecisions(new Map());
    // Mirror the server bounds for honest pre-flight; the server enforces.
    const aggregate = selected.reduce((sum, s) => sum + s.size, 0);
    const oversized = selected.find((s) => s.size > IMPORT_MAX_FILE_BYTES);
    if (oversized) {
      setPrecheckError(
        t("importer.precheck.fileTooLarge", { name: oversized.relative }),
      );
    } else if (aggregate > IMPORT_MAX_JOB_BYTES) {
      setPrecheckError(
        t("importer.precheck.jobTooLarge"),
      );
    } else {
      setPrecheckError(null);
    }
    // Reset the input value so re-selecting the same files fires change again.
    event.target.value = "";
    // Destination sections are classified per ficha on the server during the
    // read-only analysis and can be changed in review; no upfront choice.
  };

  const openPicker = () => fileInputRef.current?.click();

  // --- classifier (BLOQUE 1 piece 1) --------------------------------------

  // --- analyze (read-only) ------------------------------------------------

  const handleAnalyze = async () => {
    // Resume-intaking: the file is already on the server spool, so skip
    // create + stream and go straight to analyze.
    const isResumeIntaking = resumeIntaking && jobId && sources.length === 0;
    if (!mundo || precheckError) return;
    if (!isResumeIntaking && sources.length === 0) return;
    setAnalyzing(true);
    setError(null);
    setResumeNotice(null);
    setPhaseMessage(t("importer.phase.preparing"));
    setStep("analyzing");
    setStreamProgress(null);
    setAnalysisProgress(null);
    setMonitoringAfterTimeout(false);
    // Slice 2 — reset advisory state for a fresh analyze. Suggestions live
    // on the candidate row, so a re-analyze supersedes the prior list.
    setEnrichmentStatus("disabled");
    setSuggestionDecisions(new Map());
    setApprovedSuggestionIds([]);
    setDecidingSuggestionId(null);
    let activeJobId: string | null = null;
    let stopLiveProgress: (() => void) | null = null;
    try {
      if (isResumeIntaking) {
        // File already uploaded — skip create + stream, go to analyze.
        activeJobId = jobId!;
        setPhaseMessage(
          t("importer.phase.analyzingReadOnly"),
        );
      } else {
        // No upfront section map: the server classifies each ficha during
        // the read-only analysis and the author adjusts destinations in review.
        const { job: created } = await createImportJob(mundo, {
          source_kind: sourceKind,
          files: sources.map((s) => s.relative),
        });
        activeJobId = created.job_id;
        setJobId(created.job_id);
        setJob(created);
        persistJob(created.job_id, sourceKind);

        // Stream every file as durable chunks (idempotent at same offsets).
        const count = sources.length;
        for (let i = 0; i < count; i += 1) {
          const source = sources[i];
          setPhaseMessage(
            t("importer.phase.uploading", { relative: source.relative, index: i + 1, count }),
          );
          await streamImportFile(mundo, created.job_id, source.file, source.relative, (streamed, total) => {
            setStreamProgress({ fileIndex: i, fileCount: count, streamed, total });
          });
        }
        setStreamProgress(null);
        setPhaseMessage(
          t("importer.phase.analyzingReadOnly"),
        );
      }
      // Enrichment always runs (the graph needs the resulting metadata); the
      // flag is explicit for clarity and to honor a future ``enrich: false``.
      // Mirror live server progress while the long POST runs — the analyze
      // endpoint only returns at terminal, but the store carries each phase.
      stopLiveProgress = startLiveProgressPoll(mundo, activeJobId);
      const analysis = await analyzeImportJob(mundo, activeJobId, {
        enrich: true,
        // Vision (per-image content analysis) is a deliberate UX decision:
        // not exposed to the author and never requested for dense lore import.
        // Image PLACEMENT still works (DOCX position contract) — this only
        // skips the expensive image-content pass, which the backend also
        // disables by default (DEMIURGOS_IMPORT_VISION).
        vision: false,
      });
      setJob(analysis.job);
      setAnalysisProgress({
        stage: analysis.job.progress_stage || "Analizando",
        pct: analysis.job.progress_pct ?? null,
      });
      // Slice 2 — server-attributed enrichment status is batch-level; the
      // fail-open contract guarantees non-blocking even when the gateway
      // is unavailable (status === "error").
      if (analysis.enrichment_status) {
        setEnrichmentStatus(analysis.enrichment_status);
      }
      if (analysis.job.state === "failed") {
        setStep("result");
        setError(
          analysis.job.error || t("importer.error.analysisFailed"),
        );
        return;
      }
      const review = await getImportReview(mundo, activeJobId);
      setCandidates(review.candidates);
      setJob(review.job);
      // Review surfaces a server-rolled-up status; prefer it if the analyze
      // response was missing it (legacy callers or race with the lease).
      setEnrichmentStatus(review.enrichment_status ?? analysis.enrichment_status ?? "disabled");
      setResumeIntaking(false);
      setStep("review");
    } catch (err) {
      // A timeout/connection drop on the long synchronous analyze does NOT
      // mean the job failed — the server keeps working and reports
      // ``analyzing``. Monitor the same job by polling instead of declaring
      // a false server outage.
      stopLiveProgress?.();
      if (activeJobId) {
        await monitorJob(
          activeJobId,
          t("importer.error.connectionLostAnalyzing"),
        );
      } else {
        reportImportError(err);
        setPhaseMessage("");
        setStep("result");
      }
    } finally {
      stopLiveProgress?.();
      setAnalyzing(false);
    }
  };

  const handleRetryAnalyze = async () => {
    // Intake retry re-streams from 0 (idempotent); cancelled/failed jobs
    // reopen review via resume. The server decides what is allowed.
    if (!mundo || !jobId) return;
    setError(null);
    if (job?.state === "cancelled" || job?.state === "failed") {
      try {
        const { job: resumed } = await resumeImportJob(mundo, jobId);
        setJob(resumed);
        if (resumed.state === "review") {
          const review = await getImportReview(mundo, jobId);
          setCandidates(review.candidates);
          setStep("review");
        } else {
          setStep("select");
          setResumeNotice(
            t("importer.notice.reopened"),
          );
        }
      } catch (err) {
        reportImportError(err);
      }
      return;
    }
    if (sources.length === 0) {
      if (job?.state === "intaking") {
        // File already on the server spool — skip re-selection and
        // call analyze directly.
        setAnalyzing(true);
        setPhaseMessage(t("importer.phase.analyzingShort"));
        setStep("analyzing");
        const stopLiveProgress = startLiveProgressPoll(mundo, jobId);
        try {
          const analysis = await analyzeImportJob(mundo, jobId, {
            enrich: true,
            // Vision never requested (UX decision: not exposed to the author).
            vision: false,
          });
          setJob(analysis.job);
          if (analysis.enrichment_status) {
            setEnrichmentStatus(analysis.enrichment_status);
          }
          if (analysis.job.state === "failed") {
            setStep("result");
            setError(
              analysis.job.error || t("importer.error.analysisFailed"),
            );
            return;
          }
          const review = await getImportReview(mundo, jobId);
          setCandidates(review.candidates);
          setJob(review.job);
          setEnrichmentStatus(review.enrichment_status ?? analysis.enrichment_status ?? "disabled");
          setResumeIntaking(false);
          setStep("review");
        } catch (err) {
          reportImportError(err);
          setPhaseMessage("");
          setStep("result");
        } finally {
          stopLiveProgress();
          setAnalyzing(false);
        }
        return;
      }
      setStep("select");
      setResumeNotice(
        t("importer.notice.reselect"),
      );
      return;
    }
    await handleAnalyze();
  };

  const handleCancel = async () => {
    if (!mundo || !jobId) return;
    setError(null);
    try {
      const { job: cancelled } = await cancelImportJob(mundo, jobId);
      setJob(cancelled);
      setStep("result");
    } catch (err) {
      reportImportError(err);
    }
  };

  // --- grouped approval + gated execution ---------------------------------

  const groups = useMemo(() => {
    const fichas: ImportCandidate[] = [];
    const revisar: ImportCandidate[] = [];
    const rejected: ImportCandidate[] = [];
    for (const c of candidates) {
      if (c.status === "rejected") {
        rejected.push(c);
        continue;
      }
      if (candidateNeedsReview(c)) {
        revisar.push(c);
      } else {
        fichas.push(c);
      }
    }
    const imagePlacements = candidates
      .flatMap((c) => c.images)
      .filter(
        (i) =>
          i.placement_status !== "ambiguous" && i.placement_status !== "skip",
      );

    const result: ApprovalGroup[] = [
      {
        id: "fichas",
        label: t("importer.group.fichas.label"),
        description: t("importer.group.fichas.desc"),
        count: fichas.length,
      },
      {
        id: "imagenes",
        label: t("importer.group.images.label"),
        description: t("importer.group.images.desc"),
        count: imagePlacements.length,
      },
    ];
    // Candidates needing review count once — ambiguous image placements are
    // part of their candidate's review, never double-counted.
    const reviewCount = revisar.length;
    if (reviewCount > 0) {
      result.push({
        id: "revisar",
        label: t("importer.group.review.label"),
        description: t("importer.group.review.desc"),
        count: reviewCount,
        requiresReview: true,
      });
    }
    return { groups: result, rejected };
  }, [candidates, t]);

  const reviewCandidates = candidates.filter(
    (candidate) =>
      candidate.status !== "rejected" && candidateNeedsReview(candidate),
  );
  const isExcludedReview = (candidate: ImportCandidate): boolean =>
    candidateNeedsReview(candidate) &&
    reviewDecisions.get(candidate.candidate_id) === "exclude";
  const undecidedReviewCount = reviewCandidates.filter(
    (candidate) => !reviewDecisions.has(candidate.candidate_id),
  ).length;
  const includedCandidates = candidates.filter((candidate) => {
    if (candidate.status === "rejected") return false;
    if (!candidateNeedsReview(candidate)) return true;
    return reviewDecisions.get(candidate.candidate_id) === "include";
  });
  const includedCandidateIds = includedCandidates.map((c) => c.candidate_id);
  const includedReadyCount = includedCandidates.filter(
    (candidate) => !candidateNeedsReview(candidate),
  ).length;
  const includedDraftCount = includedCandidates.filter((candidate) =>
    candidateNeedsReview(candidate),
  ).length;
  const includedFichaCount = includedReadyCount + includedDraftCount;
  const excludedReviewCount = reviewCandidates.filter((candidate) =>
    isExcludedReview(candidate),
  ).length;
  const includedImageCount = includedCandidates
    .flatMap((candidate) => candidate.images)
    .filter(
      (image) =>
        image.placement_status !== "ambiguous" &&
        image.placement_status !== "skip",
    ).length;
  const selectedGroupIds = [
    ...(includedReadyCount > 0 ? ["fichas"] : []),
    ...(includedImageCount > 0 ? ["imagenes"] : []),
    ...(includedDraftCount > 0 ? ["revisar"] : []),
  ];
  const canImport =
    includedCandidateIds.length > 0 &&
    !importing &&
    sectionUpdatingId === null;
  const importButtonLabel =
    includedFichaCount > 0
      ? t(
          includedFichaCount === 1
            ? "importer.approval.importFichas.one"
            : "importer.approval.importFichas.many",
          { count: includedFichaCount },
        )
      : includedImageCount > 0
        ? t(
            includedImageCount === 1
              ? "importer.approval.importImages.one"
              : "importer.approval.importImages.many",
            { count: includedImageCount },
          )
        : t("importer.approval.nothingToImport");
  const confirmSummary =
    [
      ...(includedFichaCount > 0
        ? [
            t(
              includedFichaCount === 1
                ? "importer.approval.confirm.fichas.one"
                : "importer.approval.confirm.fichas.many",
              { count: includedFichaCount },
            ),
          ]
        : []),
      ...(includedImageCount > 0
        ? [
            t(
              includedImageCount === 1
                ? "importer.approval.confirm.images.one"
                : "importer.approval.confirm.images.many",
              { count: includedImageCount },
            ),
          ]
        : []),
    ].join(", ") || t("importer.approval.confirm.selected");

  // Stage choices and per-ficha exclusions reset when the job changes; they
  // survive suggestion decisions and destination edits.
  useEffect(() => {
    setReviewStageChoice(null);
    setReviewDecisions(new Map());
    setOpenCandidateId(null);
    setScrollTargetId(null);
  }, [jobId]);

  // One card open at a time: keep the current one if it still exists, or
  // surface the first flagged ficha that still waits for a decision.
  useEffect(() => {
    if (step !== "review" || !jobId) return;
    setOpenCandidateId((current) => {
      if (current && candidates.some((c) => c.candidate_id === current)) {
        return current;
      }
      const pending = candidates.find(
        (c) =>
          c.status !== "rejected" &&
          candidateNeedsReview(c) &&
          !reviewDecisions.has(c.candidate_id),
      );
      return pending?.candidate_id ?? null;
    });
  }, [step, jobId, candidates, reviewDecisions]);

  const setReviewDecision = (
    candidateId: string,
    decision: "include" | "exclude",
  ) => {
    const next = new Map(reviewDecisions);
    next.set(candidateId, decision);
    setReviewDecisions(next);
    // Deciding folds the card and moves to the next pending flagged ficha.
    const nextPending = reviewCandidates.find(
      (candidate) =>
        candidate.candidate_id !== candidateId &&
        !next.has(candidate.candidate_id),
    );
    setOpenCandidateId(nextPending?.candidate_id ?? null);
    setScrollTargetId(nextPending?.candidate_id ?? null);
  };

  const handleSectionsChange = async (
    candidateIds: string[],
    section: string,
  ) => {
    if (!mundo || !jobId || candidateIds.length === 0) return;
    setError(null);
    setSectionUpdatingId(candidateIds.length === 1 ? candidateIds[0] : "__group__");
    try {
      const result = await updateImportSections(
        mundo,
        jobId,
        candidateIds.map((candidate_id) => ({ candidate_id, section })),
      );
      const byId = new Map(
        result.candidates.map((candidate) => [candidate.candidate_id, candidate]),
      );
      setCandidates((prev) =>
        prev.map((candidate) => {
          const updated = byId.get(candidate.candidate_id);
          return updated ? { ...candidate, ...updated } : candidate;
        }),
      );
      if (result.job) setJob(result.job);
      // Targets changed → close any open confirmation; the effect reseeds the
      // default selection from the updated revision.
      setConfirmImportOpen(false);
    } catch (err) {
      reportImportError(err);
      // A failed/conflicting mutation may leave the server ahead of the UI:
      // close the confirmation and re-read the authoritative review.
      setConfirmImportOpen(false);
      try {
        const review = await getImportReview(mundo, jobId);
        setCandidates(review.candidates);
        setJob(review.job);
      } catch {
        // keep the current view; the error banner explains the failure
      }
    } finally {
      setSectionUpdatingId(null);
    }
  };

  /**
   * Slice 2 — toggle one suggestion's review_state via the decisions
   * endpoint. Failures revert the local state so the UI never lies about
   * what the server accepted; we also re-read the review so the candidate
   * row reflects server-truth on the next render.
   */
  const handleSuggestionDecision = async (
    candidateId: string,
    suggestionId: string,
    decision: "approve" | "reject",
  ) => {
    if (!mundo || !jobId) return;
    const priorDecision = suggestionDecisions.get(suggestionId) ?? null;
    setError(null);
    setDecidingSuggestionId(suggestionId);
    // Optimistic local state: reflect the user's choice immediately so the
    // UI stays responsive. We re-read the row on failure to reconcile.
    setSuggestionDecisions((prev) => {
      const next = new Map(prev);
      if (decision === "reject") {
        next.set(suggestionId, "rejected");
      } else {
        next.set(suggestionId, "approved");
      }
      return next;
    });
    setApprovedSuggestionIds((prev) => {
      const without = prev.filter((id) => id !== suggestionId);
      return decision === "approve" ? [...without, suggestionId] : without;
    });
    try {
      await postReviewDecisions(mundo, jobId, [
        { suggestion_id: suggestionId, decision },
      ]);
      // Refresh the row so the server's review_state is reflected (and any
      // sibling suggestion decisions stay in sync).
      try {
        const review = await getImportReview(mundo, jobId);
        setCandidates(review.candidates);
        setEnrichmentStatus(review.enrichment_status ?? enrichmentStatus);
      } catch {
        // network outage — keep the optimistic state, the next reload
        // will reconcile from the server
      }
    } catch (err) {
      // Revert optimistic state so the UI never claims a server failure
      // succeeded.
      setSuggestionDecisions((prev) => {
        const next = new Map(prev);
        if (priorDecision === null) {
          next.delete(suggestionId);
        } else {
          next.set(suggestionId, priorDecision);
        }
        return next;
      });
      setApprovedSuggestionIds((prev) => {
        if (decision !== "approve") return prev;
        // Remove the freshly-added ID; prior rejections don't matter here
        // because we only added an "approved" entry optimistically.
        return prev.filter((id) => id !== suggestionId);
      });
      reportImportError(err);
    } finally {
      setDecidingSuggestionId(null);
    }
    // candidateId is reserved for future row-scoped updates (e.g., bulk
    // approve-all-on-this-candidate); the current single-suggestion path
    // only needs suggestionId.
    void candidateId;
  };

  const handleConfirmImport = async () => {
    if (!mundo || !jobId || includedCandidateIds.length === 0) return;
    if (sectionUpdatingId !== null || importing) return;
    setConfirmImportOpen(false);
    setImporting(true);
    setError(null);
    setPhaseMessage(t("importer.phase.importing"));
    // The step stays "review" — the importing progress panel renders there.
    try {
      // Bind the approval to the suggestion IDs the reviewer actually
      // approved (defaults to empty = no enrichment). The server
      // re-validates each ID's review_state and digest before issuing the
      // single-use token; stale IDs surface as a 409 here.
      const granted = await approveImportGroups(
        mundo,
        jobId,
        selectedGroupIds,
        approvedSuggestionIds,
        includedCandidateIds,
      );
      // PR3+: approvedSuggestionIds carries BOTH text and vision suggestion
      // IDs, so approved vision images are bound to the token and reach
      // execute in the same request.
      const result = await executeImport(
        mundo,
        jobId,
        granted.digest,
        granted.token,
        approvedSuggestionIds,
      );
      setJob(result.job);
      setOutcomes(result.outcomes);
      setStep("result");
    } catch (err) {
      // Uncertain failure: ask the server what actually happened.
      let state = job?.state;
      try {
        const { job: current } = await getImportJob(mundo, jobId);
        state = current.state;
        setJob(current);
      } catch {
        // network is gone; keep the previous state
      }
      if (state === "completed") {
        // The server persisted the import even though the response was lost.
        // Report success honestly — never a false failure.
        setStep("result");
        return;
      }
      reportImportError(err);
      setStep("review");
      try {
        const review = await getImportReview(mundo, jobId);
        setCandidates(review.candidates);
      } catch {
        // keep current review data
      }
    } finally {
      setImporting(false);
    }
  };

  const handleResume = async () => {
    if (!mundo || !jobId) return;
    setError(null);
    try {
      const { job: resumed } = await resumeImportJob(mundo, jobId);
      setJob(resumed);
      if (resumed.state === "review") {
        const review = await getImportReview(mundo, jobId);
        setCandidates(review.candidates);
          setStep("review");
      } else {
        setStep("select");
        setResumeNotice(
          t("importer.notice.reselect"),
        );
      }
    } catch (err) {
      reportImportError(err);
    }
  };

  const handleRollback = async () => {
    if (!mundo || !jobId) return;
    setError(null);
    try {
      const { job: rolledBack } = await rollbackImportJob(mundo, jobId);
      setJob(rolledBack);
      setStep("result");
    } catch (err) {
      reportImportError(err);
    }
  };

  const handleChangeSources = async () => {
    if (mundo && jobId) {
      try {
        await cancelImportJob(mundo, jobId);
      } catch {
        // terminal jobs are already closed; proceed to a fresh selection
      }
    }
    resetAll();
  };

  // --- render -------------------------------------------------------------

  const headingText =
    step === "select"
      ? t("importer.heading.select")
      : step === "analyzing"
        ? t("importer.heading.analyzing")
        : step === "review"
          ? t("importer.heading.review")
          : t("importer.heading.result");

  const folderAttrs: FolderInputAttrs = { webkitdirectory: "", directory: "" };
  const importSteps = [
    { key: "sources", label: t("importer.steps.sources") },
    { key: "review", label: t("importer.review.stage.review") },
    { key: "destinations", label: t("importer.review.stage.destinations") },
    { key: "import", label: t("importer.review.stage.import") },
    { key: "result", label: t("importer.steps.result") },
  ];
  const totalSourceSize = sources.reduce((sum, s) => sum + s.size, 0);
  const selectButtonLabel =
    sourceKind === "folder"
      ? t("importer.selectFolder")
      : sourceKind === "zip"
        ? t("importer.selectZip")
        : t("importer.selectFiles");
  const sourceOptions: {
    kind: ImportSourceKind;
    label: string;
    hint: string;
    icon: "folder" | "file" | "package";
  }[] = [
    {
      kind: "folder",
      label: t("importer.source.folder"),
      hint: t("importer.source.folderHint"),
      icon: "folder",
    },
    {
      kind: "loose",
      label: t("importer.source.loose"),
      hint: t("importer.source.looseHint"),
      icon: "file",
    },
    {
      kind: "zip",
      label: t("importer.source.zip"),
      hint: t("importer.source.zipHint"),
      icon: "package",
    },
  ];
  const destinationCounts = {
    lore: candidates.filter((c) => c.section === "lore").length,
    personajes: candidates.filter((c) => c.section === "personajes").length,
    referencias: candidates.filter((c) => c.section === "referencias").length,
    unassigned: candidates.filter((c) => !c.section).length,
  };
  const destinationGroups = Array.from(
    candidates.reduce((map, candidate) => {
      const root = (
        candidate.canonical_id
        || candidate.display_title
        || candidate.normalized_identity
      ).split("::")[0] || candidate.normalized_identity;
      const sourcePath = candidate.provenance?.source_path || "";
      const key = `${sourcePath}::${root}`;
      const group = map.get(key) ?? { root, sourcePath, items: [] };
      group.items.push(candidate);
      map.set(key, group);
      return map;
    }, new Map<string, { root: string; sourcePath: string; items: ImportCandidate[] }>()),
  ).map(([, group]) => ({
    ...group,
    sections: Array.from(
      new Set(group.items.map((item) => item.section || "")),
    ),
  }));
  type DestinationBranch = {
    key: string;
    title: string;
    count: number;
    groups: typeof destinationGroups;
  };
  const destinationBranches: DestinationBranch[] = (() => {
    const order = [
      ...CLASSIFIER_SECTIONS,
      "unassigned",
      "mixed",
    ] as const;
    const buckets = new Map<string, typeof destinationGroups>();
    for (const group of destinationGroups) {
      const key =
        group.sections.length > 1
          ? "mixed"
          : group.sections[0] || "unassigned";
      const bucket = buckets.get(key) ?? [];
      bucket.push(group);
      buckets.set(key, bucket);
    }
    return order
      .filter((key) => buckets.has(key))
      .map((key) => {
        const groupsInBranch = buckets.get(key) ?? [];
        const title =
          key === "unassigned"
            ? t("importer.sections.unassigned")
            : key === "mixed"
              ? t("importer.sections.mixed")
              : t(sectionKey(key));
        return {
          key,
          title,
          count: groupsInBranch.reduce(
            (sum, group) => sum + group.items.length,
            0,
          ),
          groups: groupsInBranch,
        };
      });
  })();
  const reviewStages: { key: ReviewStage; label: string }[] = [
    { key: "review", label: t("importer.review.stage.review") },
    { key: "destinations", label: t("importer.review.stage.destinations") },
    { key: "import", label: t("importer.review.stage.import") },
  ];
  const activeStage: ReviewStage =
    reviewStageChoice &&
    reviewStages.some((stage) => stage.key === reviewStageChoice)
      ? reviewStageChoice
      : "review";
  const activeStageIndex = reviewStages.findIndex(
    (stage) => stage.key === activeStage,
  );
  const nextStage = reviewStages[activeStageIndex + 1];
  const currentStepIndex =
    step === "select"
      ? 0
      : step === "analyzing"
        ? 1
        : step === "review"
          ? activeStage === "review"
            ? 1
            : activeStage === "destinations"
              ? 2
              : 3
          : 4;

  const historySourceLabel = (kind: ImportSourceKind): string =>
    kind === "folder"
      ? t("importer.source.folder")
      : kind === "zip"
        ? t("importer.source.zip")
        : t("importer.source.loose");

  return (
    <WikiHomeLayout>
      <div className="col-span-full mx-auto flex w-full max-w-5xl flex-col">
      <header>
        <div className="flex flex-wrap items-center justify-between gap-2">
          {mundo ? (
            <Link
              to={`/wiki/${encodeURIComponent(mundo)}/import-export`}
              className="inline-flex items-center gap-1 text-small text-muted transition-colors hover:text-action"
            >
              <Icon name="chevron-left" size={16} />
              {t("importer.backToHub")}
            </Link>
          ) : (
            <span />
          )}
        </div>
        <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
          <h1
            ref={headingRef}
            tabIndex={-1}
            className="font-heading text-h3 text-primary focus:outline-none"
          >
            {headingText}
          </h1>
          {mundo && (
            <Badge variant="info">
              {t("importer.worldBadge", { mundo })}
            </Badge>
          )}
        </div>
        {step === "select" && (
          <p className="mt-2 text-body text-muted">
            {t("importer.subtitle")}
          </p>
        )}

        {/* Single progress trail for the whole import flow. On narrow
            screens the current step is spelled out instead of cramming five
            labels into the viewport. */}
        <ol
          data-testid="import-steps"
          className="mt-5 hidden items-center gap-2 text-small tablet:flex desktop:flex"
          aria-label={t("importer.steps.aria")}
        >
          {importSteps.map((item, index) => {
            const isCurrent = index === currentStepIndex;
            const isDone = index < currentStepIndex;
            const isLast = index === importSteps.length - 1;
            return (
              <li
                key={item.key}
                className={cn(
                  "flex items-center gap-2",
                  !isLast && "min-w-0 flex-1",
                )}
                aria-current={isCurrent ? "step" : undefined}
              >
                <span
                  className={cn(
                    "flex h-6 w-6 shrink-0 items-center justify-center rounded-full border text-xs font-medium",
                    isCurrent
                      ? "border-action bg-action text-action-text"
                      : isDone
                        ? "border-action/40 bg-action/10 text-action"
                        : "border-edge bg-surface text-muted",
                  )}
                >
                  {isDone ? <Icon name="check" size={12} /> : index + 1}
                </span>
                <span
                  className={cn(
                    "whitespace-nowrap",
                    isCurrent ? "font-medium text-primary" : "text-muted",
                  )}
                >
                  {item.label}
                </span>
                {!isLast && (
                  <span
                    aria-hidden
                    className="ml-1 h-px min-w-4 flex-1 bg-edge"
                  />
                )}
              </li>
            );
          })}
        </ol>
        <p
          data-testid="import-steps-compact"
          className="mt-4 text-small font-medium text-primary tablet:hidden desktop:hidden"
        >
          {t("importer.steps.position", {
            index: currentStepIndex + 1,
            total: importSteps.length,
            label: importSteps[currentStepIndex]?.label ?? "",
          })}
        </p>
      </header>

      {sessionExpired && (
        <div
          className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-status-error/40 bg-status-error/10 px-4 py-3 text-small text-primary"
          role="alert"
          data-testid="session-expired-banner"
        >
          <span>{t("importer.error.sessionExpired")}</span>
          <Button
            variant="secondary"
            size="sm"
            onClick={() => void handleStartLocalSession()}
          >
            <Icon name="corner-up-right" size={14} />
            {t("importer.history.startSession")}
          </Button>
        </div>
      )}

      {error && (
        <div className="mt-4">
          <ErrorBanner message={error} onRetry={() => setError(null)} />
        </div>
      )}

      {worldsLoading && (
        <div className="flex items-center justify-center py-24">
          <Spinner size="lg" />
        </div>
      )}

      {!worldsLoading && mundo && !worldExists && (
        <div className="mt-6">
          <EmptyState
            icon="error"
            message={t("importer.worldMissing")}
            actionLabel={t("importer.goHome")}
            onAction={() => navigate("/wiki")}
          />
        </div>
      )}

      {!worldsLoading && restoring && worldExists && (
        <div className="flex items-center justify-center py-24">
          <Spinner size="lg" />
        </div>
      )}

      {!worldsLoading && !restoring && mundo && worldExists && step === "select" && (
        <div className="mt-5 flex flex-col gap-4">
          {resumeNotice && (
            <div
              className="flex items-start gap-2 rounded-lg border border-action/40 bg-action/10 px-4 py-3 text-small text-primary"
              role="status"
            >
              <Icon name="lightbulb" size={16} className="mt-0.5 shrink-0" />
              <span>{resumeNotice}</span>
            </div>
          )}

          {/* Preservation-first messaging — quiet reassurance instead of a
              warning banner competing with the primary task. */}
          <div className="rounded-lg border border-edge bg-surface-raised px-4 py-3 text-small text-muted">
            <span className="font-medium text-primary">
              {t("importer.preservation.title")}
            </span>{" "}
            {t("importer.preservation.body")}
          </div>

          <section
            aria-labelledby="import-sources-title"
            className="rounded-xl border border-edge bg-surface-raised p-5"
          >
            <div className="flex items-start gap-3">
              <span
                aria-hidden
                className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-action/10 text-action"
              >
                <Icon name="upload" size={18} />
              </span>
              <div className="min-w-0">
                <h2
                  id="import-sources-title"
                  className="font-heading text-h4 text-primary"
                >
                  {t("importer.sources.title")}
                </h2>
                <p className="mt-1 text-small text-muted">
                  {t("importer.sources.intro")}
                </p>
              </div>
            </div>

            <div className="mt-5 border-t border-edge pt-4">
              <p className="text-small font-medium text-muted">
                {t("importer.sourceType")}
              </p>
              <div
                role="group"
                aria-label={t("importer.sourceType")}
                data-testid="source-kind-options"
                className="mt-2 grid grid-cols-1 gap-2 tablet:grid-cols-3 desktop:grid-cols-3"
              >
                {sourceOptions.map((option) => {
                  const selected = sourceKind === option.kind;
                  return (
                    <button
                      key={option.kind}
                      type="button"
                      aria-pressed={selected}
                      onClick={() => handleSourceKind(option.kind)}
                      className={cn(
                        "flex items-start gap-3 rounded-lg border p-3 text-left text-small transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-action/50",
                        selected
                          ? "border-action bg-action/10 text-primary"
                          : "border-edge bg-surface text-muted hover:border-action/40",
                      )}
                    >
                      <Icon
                        name={option.icon}
                        size={16}
                        className={cn(
                          "mt-0.5 shrink-0",
                          selected ? "text-action" : "text-icon-muted",
                        )}
                      />
                      <span className="min-w-0 flex-1">
                        <span className="block font-medium">{option.label}</span>
                        <span className="block text-xs text-muted">
                          {option.hint}
                        </span>
                      </span>
                      {selected && (
                        <Icon
                          name="check"
                          size={14}
                          className="mt-0.5 shrink-0 text-action"
                        />
                      )}
                    </button>
                  );
                })}
              </div>
            </div>

            <div className="mt-5">
              <input
                ref={fileInputRef}
                type="file"
                className="sr-only"
                multiple={sourceKind !== "zip"}
                accept={sourceKind === "zip" ? ".zip" : undefined}
                {...(sourceKind === "folder" ? folderAttrs : {})}
                onChange={handleFilesChange}
                aria-label={t("importer.sourcesAria")}
              />

              {sources.length === 0 && !resumeIntaking ? (
                <div className="flex flex-col items-center justify-center rounded-lg border border-dashed border-edge bg-surface px-4 py-8 text-center">
                  <span
                    aria-hidden
                    className="flex h-10 w-10 items-center justify-center rounded-full bg-action/10 text-action"
                  >
                    <Icon name="upload" size={20} />
                  </span>
                  <p className="mt-3 text-small font-medium text-primary">
                    {t("importer.select.emptyTitle")}
                  </p>
                  <p className="mt-1 text-xs text-muted">
                    {t("importer.select.emptyHint")}
                  </p>
                  <Button
                    variant="primary"
                    className="mt-4"
                    onClick={openPicker}
                    disabled={analyzing}
                  >
                    <Icon name="upload" size={16} />
                    {selectButtonLabel}
                  </Button>
                </div>
              ) : (
                <>
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <p className="text-small font-medium text-primary">
                      {sources.length > 0
                        ? t("importer.select.selectionTitle", {
                            count: sources.length,
                            size: formatBytes(totalSourceSize),
                          })
                        : t("importer.select.pendingTitle")}
                    </p>
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={openPicker}
                      disabled={analyzing}
                    >
                      <Icon name="upload" size={14} />
                      {selectButtonLabel}
                    </Button>
                  </div>

                  {sources.length > 0 && (
                    <ul className="mt-3 max-h-64 divide-y divide-edge overflow-y-auto rounded-lg border border-edge bg-surface">
                      {sources.map((s) => (
                        <li
                          key={s.relative}
                          className="flex items-center justify-between gap-3 px-3 py-2.5 text-small text-primary"
                        >
                          <span className="flex min-w-0 items-center gap-2">
                            <Icon
                              name="file"
                              size={14}
                              className="shrink-0 text-icon-muted"
                            />
                            <span
                              className="min-w-0 truncate"
                              title={s.relative}
                            >
                              {s.relative}
                            </span>
                          </span>
                          <span className="flex shrink-0 items-center gap-3">
                            <span className="text-xs text-muted">
                              {formatBytes(s.size)}
                            </span>
                          </span>
                        </li>
                      ))}
                    </ul>
                  )}
                  {sources.length > 0 && (
                    <p className="mt-2 text-xs text-muted">
                      {t("importer.select.autoSectionHint")}
                    </p>
                  )}
                </>
              )}

              {excludedCount > 0 && (
                <p className="mt-3 text-small text-muted">
                  {t(
                    excludedCount === 1
                      ? "importer.excluded.one"
                      : "importer.excluded.many",
                    { count: excludedCount },
                  )}
                </p>
              )}

              {precheckError && (
                <p className="mt-3 text-small text-status-error" role="alert">
                  {precheckError}
                </p>
              )}
            </div>

            <div className="mt-5 flex flex-wrap items-center justify-between gap-3 border-t border-edge pt-4">
              <div className="min-w-0 text-small text-muted">
                {sources.length === 0 && !resumeIntaking ? (
                  <p>{t("importer.select.needSources")}</p>
                ) : (
                  <>
                    {sources.length > 0 && (
                      <p>
                        {t("importer.filesSummary", {
                          count: sources.length,
                          noun: t(
                            sources.length === 1
                              ? "importer.fileOne"
                              : "importer.fileMany",
                          ),
                          size: formatBytes(totalSourceSize),
                        })}
                      </p>
                    )}
                    <p className="mt-0.5 text-xs text-muted">
                      {t("importer.select.readOnlyHint")}
                    </p>
                  </>
                )}
              </div>
              <Button
                variant="primary"
                onClick={handleAnalyze}
                disabled={
                  (!resumeIntaking && sources.length === 0) ||
                  Boolean(precheckError) ||
                  analyzing
                }
                data-testid={resumeIntaking ? "resume-analyze-btn" : undefined}
              >
                <Icon
                  name={resumeIntaking ? "corner-up-right" : "search"}
                  size={16}
                />
                {resumeIntaking
                  ? t("importer.continueAnalysis")
                  : t("importer.analyzeReadOnly")}
              </Button>
            </div>
          </section>

          {/* History (slice 2, IM-2.5): secondary to the main task, below it.
              The server is authoritative; during outage we keep the last good
              page and surface a stale indicator rather than promoting cached
              data as fresh. */}
          <section
            aria-labelledby="import-history-title"
            className="rounded-lg border border-edge bg-surface-raised p-4"
            data-testid="import-history"
          >
            <header className="flex flex-wrap items-center justify-between gap-2">
              <h2
                id="import-history-title"
                className="flex items-center gap-2 font-heading text-body text-primary"
              >
                <Icon name="history" size={16} className="text-icon-muted" />
                {t("importer.history.title")}
              </h2>
              {historyOutage && !historyNeedsAuth && (
                <span
                  className="flex items-center gap-2 text-small text-muted"
                  role="status"
                  aria-live="polite"
                  data-testid="history-outage"
                >
                  {t("importer.history.stale")}
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => void loadHistory(null)}
                    disabled={historyLoading}
                  >
                    <Icon name="refresh" size={14} />
                    {t("importer.retry")}
                  </Button>
                </span>
              )}
            </header>

            {historyNeedsAuth && (
              <div
                className="mt-3 flex flex-wrap items-center gap-3 text-small text-muted"
                data-testid="history-auth-required"
              >
                <span>{t("importer.history.authRequired")}</span>
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() => void handleStartLocalSession()}
                  disabled={historyLoading}
                >
                  <Icon name="corner-up-right" size={14} />
                  {t("importer.history.startSession")}
                </Button>
              </div>
            )}

            {historyLoading && history.length === 0 && (
              <div className="mt-3 flex items-center gap-2 text-small text-muted">
                <Spinner size="sm" />
                <span>{t("importer.history.loading")}</span>
              </div>
            )}

            {!historyLoading && history.length === 0 && !historyOutage && (
              <p
                className="mt-3 text-small text-muted"
                data-testid="history-empty"
              >
                {t("importer.history.empty")}
              </p>
            )}

            {history.length > 0 && (
              <ul
                className="mt-3 flex flex-col gap-2"
                data-testid="history-list"
              >
                {history.map((entry) => (
                  <li
                    key={entry.job_id}
                    className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-edge bg-surface px-3 py-2"
                  >
                    <div className="min-w-0 flex-1">
                      <p className="text-small font-medium text-primary">
                        {formatHistoryDate(entry.created_at, language)}{" "}
                        <Badge
                          variant={historyStateVariant(entry.state)}
                          className="ml-1"
                        >
                          {t(historyStateKey(entry.state))}
                        </Badge>
                      </p>
                      <p className="mt-0.5 text-xs text-muted">
                        {historySourceLabel(entry.source_kind)} ·{" "}
                        {entry.file_count}{" "}
                        {t(
                          entry.file_count === 1
                            ? "importer.history.candidateOne"
                            : "importer.history.candidateMany",
                        )}
                      </p>
                    </div>
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => void handleOpenFromHistory(entry)}
                      data-testid={`history-open-${entry.job_id}`}
                    >
                      <Icon name="corner-up-right" size={14} />
                      {t("importer.history.open")}
                    </Button>
                    {canDeleteHistoryJob(entry) && (
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => setDeleteTarget(entry)}
                        data-testid={`history-delete-${entry.job_id}`}
                        aria-label={t("importer.history.deleteAria", {
                          date: formatHistoryDate(entry.created_at, language),
                        })}
                      >
                        <Icon name="trash" size={14} />
                        {t("importer.history.delete")}
                      </Button>
                    )}
                  </li>
                ))}
              </ul>
            )}

            {historyCursor && (
              <div className="mt-3">
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => void loadHistory(historyCursor)}
                  disabled={historyLoading}
                  data-testid="history-load-more"
                >
                  {historyLoading
                    ? t("importer.history.loadingShort")
                    : t("importer.history.loadMore")}
                </Button>
              </div>
            )}
          </section>
        </div>
      )}

      {!worldsLoading && !restoring && mundo && worldExists && step === "analyzing" && (
        <div className="col-span-full mt-5">
          <div className="rounded-lg border border-edge bg-surface-raised p-6">
            <div className="flex items-center gap-3">
              <Spinner size="md" />
              <div role="status" aria-live="polite">
                <p className="text-body text-primary">{phaseMessage}</p>
                {streamProgress && (
                  <p className="mt-1 text-small text-muted">
                    {t("importer.streamSummary", {
                      streamed: formatBytes(streamProgress.streamed),
                      total: formatBytes(streamProgress.total),
                      index: streamProgress.fileIndex + 1,
                      count: streamProgress.fileCount,
                    })}
                  </p>
                )}
                {analysisProgress && !streamProgress && (
                  <>
                    <p className="mt-1 text-small text-muted">
                      {t("importer.stage", { stage: analysisProgress.stage })}
                    </p>
                    <p className="mt-1 text-small text-muted">
                      {monitoringAfterTimeout
                        ? t("importer.reconnecting")
                        : t("importer.elapsed", { elapsed: formatElapsed(elapsedSec) })}
                    </p>
                  </>
                )}
              </div>
            </div>
            {streamProgress && streamProgress.total > 0 && (
              <div
                className="mt-4 h-1.5 w-full overflow-hidden rounded-full bg-surface-raised"
                role="progressbar"
                aria-valuemin={0}
                aria-valuemax={streamProgress.total}
                aria-valuenow={streamProgress.streamed}
                aria-label={t("importer.uploadProgressAria")}
              >
                <div
                  className="h-full bg-action transition-all"
                  style={{
                    width: `${Math.round(
                      (streamProgress.streamed / streamProgress.total) * 100,
                    )}%`,
                  }}
                />
              </div>
            )}
            {analysisProgress && !streamProgress && (
              <Checklist
                stage={analysisProgress.stage}
                pct={analysisProgress.pct}
              />
            )}
            <div className="mt-5">
              <Button variant="ghost" onClick={handleCancel}>
                <Icon name="stop" size={16} />
                {t("importer.cancelAnalysis")}
              </Button>
            </div>
          </div>
        </div>
      )}

      {!worldsLoading && !restoring && mundo && worldExists && step === "review" && (
        <div className="col-span-full mt-5">
          <p className="text-body text-muted">
            {t("importer.review.intro")}
          </p>

          {/* Slice 2 — enrichment status banner. Mirrors the server-attributed
              state so reviewers never see a different answer than the audit
              log. "disabled" hides the banner entirely to keep the legacy
              copy clean. */}
          <EnrichmentStatusBanner status={enrichmentStatus} />

          {candidates.length === 0 && (
            <div className="mt-6">
              <EmptyState
                icon="empty"
                message={t("importer.empty.noContent")}
              />
              <div className="mt-4 flex flex-wrap gap-2">
                <Button
                  variant="danger"
                  data-testid="review-change-sources"
                  onClick={() => setConfirmChangeSourcesOpen(true)}
                >
                  <Icon name="chevron-left" size={16} />
                  {t("importer.changeSources")}
                </Button>
                {job && (
                  <Button
                    variant="ghost"
                    onClick={() => setDeleteTarget(job)}
                    data-testid="review-delete-job"
                  >
                    <Icon name="trash" size={16} />
                    {t("importer.deleteJob")}
                  </Button>
                )}
              </div>
            </div>
          )}

          {candidates.length > 0 && (
            <>
              {/* Forward-only review wizard: one module rendered at a
                  time; the header progress trail tracks the active stage. */}
              {activeStage === "review" && (
                <>
              {/* Stage 1 — ficha review (expandable). */}
              <h2 className="mt-6 font-heading text-h4 text-primary">
                {t("importer.candidates.title")}
              </h2>
              {reviewCandidates.length > 0 && (
                <p className="mt-1 text-small text-muted">
                  {t("importer.review.decision.intro")}
                </p>
              )}
              <div className="mt-2 flex flex-col gap-3">
                {candidates.map((candidate) => (
                  <CandidateCard
                    key={candidate.candidate_id}
                    candidate={candidate}
                    mundo={mundo}
                    suggestionDecisions={suggestionDecisions}
                    onSuggestionDecision={handleSuggestionDecision}
                    decidingSuggestionId={decidingSuggestionId}
                    onSectionChange={(section) => {
                      const cid = candidate.canonical_id || "";
                      const root = cid.split("::")[0];
                      // Moving an H1/root ficha cascades to its descendants in
                      // the same source document so the tree never splits
                      // across sections; a nested ficha moves alone.
                      const ids = cid.includes("::")
                        ? [candidate.candidate_id]
                        : candidates
                            .filter(
                              (item) =>
                                item.provenance.source_path ===
                                  candidate.provenance.source_path &&
                                (item.canonical_id || "").split("::")[0] === root,
                            )
                            .map((item) => item.candidate_id);
                      void handleSectionsChange(
                        ids.length > 0 ? ids : [candidate.candidate_id],
                        section,
                      );
                    }}
                    sectionUpdating={sectionUpdatingId !== null}
                    decision={
                      reviewDecisions.get(candidate.candidate_id) ?? null
                    }
                    onDecisionChange={(decision) =>
                      setReviewDecision(candidate.candidate_id, decision)
                    }
                    open={openCandidateId === candidate.candidate_id}
                    scrollOnOpen={scrollTargetId === candidate.candidate_id}
                    onOpenChange={(isOpen) => {
                      setOpenCandidateId((prev) =>
                        isOpen
                          ? candidate.candidate_id
                          : prev === candidate.candidate_id
                            ? null
                            : prev,
                      );
                      setScrollTargetId(isOpen ? candidate.candidate_id : null);
                    }}
                  />
                ))}
              </div>
                </>
              )}

              {activeStage === "destinations" && (
                <>
              {/* Stage 2 — destinations, grouped by branch. */}
              <section
                className="mt-4 rounded-lg border border-edge bg-surface-raised p-4"
                data-testid="import-destinations"
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <h2 className="font-heading text-h4 text-primary">
                      {t("importer.sections.title")}
                    </h2>
                    <p className="mt-1 text-small text-muted">
                      {t("importer.sections.intro")}
                    </p>
                  </div>
                  {sectionUpdatingId && <Spinner size="sm" />}
                </div>
                <p
                  data-testid="destination-summary"
                  className="mt-3 text-xs text-muted"
                >
                  {[
                    t(
                      candidates.length === 1
                        ? "importer.sections.groupCount.one"
                        : "importer.sections.groupCount",
                      { count: candidates.length },
                    ),
                    ...(["lore", "personajes", "referencias"] as const).map(
                      (section) =>
                        `${t(sectionKey(section))} ${destinationCounts[section]}`,
                    ),
                    ...(destinationCounts.unassigned > 0
                      ? [
                          `${t("importer.sections.unassigned")} ${destinationCounts.unassigned}`,
                        ]
                      : []),
                  ].join(" · ")}
                </p>
                <div className="mt-4 flex flex-col gap-3">
                  {destinationBranches.map((branch) => (
                    <div
                      key={branch.key}
                      data-testid={`destination-branch-${branch.key}`}
                      className="rounded-lg border border-edge bg-surface p-3"
                    >
                      <h3 className="flex items-baseline gap-2 font-heading text-small font-medium text-primary">
                        {branch.title}
                        <span className="text-xs font-normal text-muted">
                          ({branch.count})
                        </span>
                      </h3>
                      <div className="mt-2 flex flex-col gap-2">
                        {branch.groups.map((group) => {
                          const isMixed = group.sections.length > 1;
                          const common = isMixed ? "" : group.sections[0];
                          const movable = group.items.filter(
                            (item) => item.section_origin !== "author",
                          );
                          const sameRootCount = destinationGroups.filter(
                            (other) => other.root === group.root,
                          ).length;
                          const groupLabel = sameRootCount > 1
                            ? `${group.root} (${group.sourcePath})`
                            : group.root;
                          const mappingPaths = Array.from(
                            new Set(
                              group.items
                                .map(
                                  (item) =>
                                    item.target_resolution?.canonical_path,
                                )
                                .filter(
                                  (path): path is string =>
                                    typeof path === "string" &&
                                    path.length > 0,
                                ),
                            ),
                          );
                          const mappingPath =
                            mappingPaths.length > 0
                              ? `${mappingPaths[0]}${mappingPaths.length > 1 ? ` (+${mappingPaths.length - 1})` : ""}`
                              : null;
                          return (
                            <div
                              key={`${group.sourcePath}::${group.root}`}
                              className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-edge bg-surface-raised px-3 py-2 text-small"
                            >
                              <div className="min-w-0">
                                <div>
                                  <span className="font-medium text-primary">
                                    {group.root}
                                  </span>
                                  {group.sourcePath && (
                                    <span className="ml-2 text-xs text-muted">
                                      {group.sourcePath}
                                    </span>
                                  )}
                                  <span className="ml-2 text-xs text-muted">
                                    {t(
                                      group.items.length === 1
                                        ? "importer.sections.groupCount.one"
                                        : "importer.sections.groupCount",
                                      { count: group.items.length },
                                    )}
                                  </span>
                                </div>
                                {mappingPath && (
                                  <p
                                    data-testid={`destination-mapping-${group.items[0]?.candidate_id ?? ""}`}
                                    className="mt-1 flex items-center gap-1 text-xs text-muted"
                                    title={mappingPaths.join("\n")}
                                  >
                                    <Icon
                                      name="check"
                                      size={12}
                                      className="shrink-0 text-status-success"
                                    />
                                    <span className="break-all font-mono">
                                      {mappingPath}
                                    </span>
                                  </p>
                                )}
                              </div>
                              <label className="flex items-center gap-2 text-xs text-muted">
                                {t("importer.sections.groupLabel")}
                                <select
                                  value={common}
                                  onChange={(e) =>
                                    void handleSectionsChange(
                                      movable.map((item) => item.candidate_id),
                                      e.target.value,
                                    )
                                  }
                                  disabled={
                                    sectionUpdatingId !== null ||
                                    movable.length === 0
                                  }
                                  aria-label={t("importer.sections.groupAria", {
                                    group: groupLabel,
                                  })}
                                  className="rounded border border-edge bg-surface px-1.5 py-0.5 text-xs text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-action/50"
                                >
                                  {common === "" && (
                                    <option value="" disabled>
                                      {isMixed
                                        ? t("importer.sections.mixed")
                                        : t("importer.sections.unassigned")}
                                    </option>
                                  )}
                                  {CLASSIFIER_SECTIONS.map((section) => (
                                    <option key={section} value={section}>
                                      {t(sectionKey(section))}
                                    </option>
                                  ))}
                                </select>
                              </label>
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  ))}
                </div>
              </section>
                </>
              )}

              {activeStage === "import" && (
                <>
                  <h2 className="mt-4 font-heading text-h4 text-primary">
                    {t("importer.selection.title")}
                  </h2>
                  <div
                    className="mt-2 rounded-lg border border-edge bg-surface-raised p-4"
                    data-testid="import-summary"
                  >
                    <ul className="flex flex-col gap-1 text-small text-primary">
                      {includedReadyCount > 0 && (
                        <li>
                          {t(
                            includedReadyCount === 1
                              ? "importer.approval.summary.ready.one"
                              : "importer.approval.summary.ready.many",
                            { count: includedReadyCount },
                          )}
                        </li>
                      )}
                      {includedDraftCount > 0 && (
                        <li>
                          {t(
                            includedDraftCount === 1
                              ? "importer.approval.summary.draft.one"
                              : "importer.approval.summary.draft.many",
                            { count: includedDraftCount },
                          )}
                        </li>
                      )}
                      {includedImageCount > 0 && (
                        <li>
                          {t(
                            includedImageCount === 1
                              ? "importer.approval.summary.images.one"
                              : "importer.approval.summary.images.many",
                            { count: includedImageCount },
                          )}
                        </li>
                      )}
                      {excludedReviewCount > 0 && (
                        <li className="text-muted">
                          {t(
                            excludedReviewCount === 1
                              ? "importer.approval.summary.excluded.one"
                              : "importer.approval.summary.excluded.many",
                            { count: excludedReviewCount },
                          )}
                        </li>
                      )}
                      {undecidedReviewCount > 0 && (
                        <li className="text-muted">
                          {t(
                            undecidedReviewCount === 1
                              ? "importer.approval.summary.undecided.one"
                              : "importer.approval.summary.undecided.many",
                            { count: undecidedReviewCount },
                          )}
                        </li>
                      )}
                    </ul>
                    {includedFichaCount === 0 && includedImageCount === 0 && (
                      <p className="mt-2 text-small text-action">
                        {t("importer.approval.summary.empty")}
                      </p>
                    )}
                    {groups.rejected.length > 0 && (
                      <p className="mt-2 text-small text-muted">
                        {t(groups.rejected.length === 1 ? "importer.group.rejected.one" : "importer.group.rejected.many", { count: groups.rejected.length })}
                      </p>
                    )}
                  </div>

                  <div className="mt-4 rounded-lg border border-edge bg-surface-raised p-4">
                    <p className="text-small text-muted">
                      {t("importer.approval.bound")}
                    </p>
                    {approvedSuggestionIds.length > 0 && (
                      <p
                        className="mt-2 text-small text-primary"
                        data-testid="approved-suggestions-summary"
                      >
                        <Icon name="lightbulb" size={14} />
                        <span className="ml-2">
                          {t(approvedSuggestionIds.length === 1 ? "importer.approval.suggestions.one" : "importer.approval.suggestions.many", { count: approvedSuggestionIds.length })}
                        </span>
                      </p>
                    )}
                    <div className="mt-3">
                      <Button
                        variant="primary"
                        data-testid="import-cta"
                        onClick={() => setConfirmImportOpen(true)}
                        disabled={!canImport}
                        aria-describedby="import-write-warning"
                      >
                        <Icon name="save" size={16} />
                        {importButtonLabel}
                      </Button>
                    </div>
                    <p
                      id="import-write-warning"
                      className="mt-2 text-xs text-muted"
                    >
                      {t("importer.approval.permanent")}
                    </p>
                  </div>
                </>
              )}

              {/* Advanced reference — collapsed by default. */}
              <details
                className="mt-6 rounded-lg border border-edge bg-surface-raised"
                data-testid="authoring-guide"
              >
                <summary className="flex cursor-pointer items-center justify-between gap-2 px-4 py-3 text-small font-medium text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-action/50 [&::-webkit-details-marker]:hidden">
                  <span>{t("importer.guide.summary")}</span>
                  <Icon
                    name="chevron-down"
                    size={14}
                    className="transition-transform group-open:rotate-180"
                  />
                </summary>
                <div className="border-t border-edge px-4 py-3 text-xs text-muted">
                  <p className="text-primary">
                    {t("importer.guide.intro")}
                  </p>
                  <ul className="mt-2 list-disc space-y-1 pl-4">
                    <li>
                      <span className="text-primary">H1</span> {t("importer.guide.h1Body")}
                    </li>
                    <li>
                      <span className="text-primary">H2–H5</span> {t("importer.guide.h2Body")}
                    </li>
                    <li>
                      <span className="text-primary">{t("importer.guide.plainLabel")}</span>{" "}
                      {t("importer.guide.plainBody")}
                    </li>
                    <li>
                      <span className="text-primary">{t("importer.guide.noHeadingsLabel")}</span>{" "}
                      {t("importer.guide.noHeadingsBody")}
                    </li>
                  </ul>
                </div>
              </details>

              {/* Step navigation; changing the documents to import is a
                  destructive action pinned at the bottom-left, level with the
                  forward button, and always goes through the confirmation. */}
              <nav
                data-testid="review-footer"
                aria-label={t("importer.review.stage.navAria")}
                className="mt-4 flex flex-wrap items-center justify-between gap-3"
              >
                <div className="flex flex-wrap items-center gap-2">
                  <Button
                    variant="danger"
                    data-testid="review-change-sources"
                    onClick={() => setConfirmChangeSourcesOpen(true)}
                  >
                    {t("importer.changeSources")}
                  </Button>
                  {activeStageIndex > 0 && (
                    <Button
                      variant="secondary"
                      data-testid="review-back"
                      onClick={() => {
                        const previous = reviewStages[activeStageIndex - 1];
                        if (previous) setReviewStageChoice(previous.key);
                      }}
                    >
                      <Icon name="chevron-left" size={16} />
                      {t("importer.review.back")}
                    </Button>
                  )}
                </div>
                {nextStage && (
                  <div className="flex flex-col items-end gap-1">
                    <Button
                      variant="primary"
                      data-testid="review-continue"
                      disabled={
                        activeStage === "review" && undecidedReviewCount > 0
                      }
                      onClick={() => setReviewStageChoice(nextStage.key)}
                    >
                      {nextStage.key === "destinations"
                        ? t("importer.review.next.destinations")
                        : t("importer.review.next.import")}
                      <Icon name="chevron-right" size={16} />
                    </Button>
                    {activeStage === "review" && undecidedReviewCount > 0 && (
                      <p
                        data-testid="review-pending-hint"
                        className="text-right text-xs text-action"
                      >
                        {t("importer.review.decision.pending")}
                      </p>
                    )}
                  </div>
                )}
              </nav>
            </>
          )}


          {importing && (
            <div className="mt-4 rounded-lg border border-edge bg-surface-raised p-4" role="status" aria-live="polite">
              <div className="flex items-center gap-3">
                <Spinner size="md" />
                <span className="text-body text-primary">
                  {phaseMessage}
                </span>
              </div>
            </div>
          )}
        </div>
      )}

      {!worldsLoading && !restoring && mundo && worldExists && step === "result" && (
        <ResultPanel
          job={job}
          outcomes={outcomes}
          mundo={mundo}
          onResume={handleResume}
          onRetryAnalyze={
            sessionExpired
              ? () => void handleStartLocalSession()
              : handleRetryAnalyze
          }
          onRollback={handleRollback}
          onNewImport={resetAll}
          onNavigateEditor={(target) =>
            navigate(editorPathForTarget(mundo, target))
          }
        />
      )}

      {confirmChangeSourcesOpen && (
        <ConfirmDialog
          title={t("importer.changeSources.confirmTitle")}
          message={t("importer.changeSources.confirmMessage")}
          confirmLabel={t("importer.changeSources")}
          confirmVariant="danger"
          onConfirm={() => {
            setConfirmChangeSourcesOpen(false);
            void handleChangeSources();
          }}
          onClose={() => setConfirmChangeSourcesOpen(false)}
        />
      )}

      {confirmImportOpen && (
        <ConfirmDialog
          title={t("importer.approval.confirm.title")}
          message={t("importer.approval.confirm.message", {
            summary: confirmSummary,
          })}
          confirmLabel={importButtonLabel}
          isBusy={importing}
          onConfirm={() => void handleConfirmImport()}
          onClose={() => setConfirmImportOpen(false)}
        >
          <p className="text-xs text-muted">
            {t("importer.approval.writeWarning")}
          </p>
          {includedDraftCount > 0 && (
            <p className="mt-1 text-xs text-muted">
              {t(includedDraftCount === 1 ? "importer.approval.confirm.draft.one" : "importer.approval.confirm.draft.many", { count: includedDraftCount })}
            </p>
          )}
        </ConfirmDialog>
      )}

      {deleteTarget && (
        <ConfirmDialog
          title={t("importer.delete.title")}
          message={t("importer.delete.message", { id: deleteTarget.job_id })}
          confirmLabel={t("importer.delete.confirm")}
          confirmVariant="danger"
          isBusy={deleting}
          onConfirm={() => void handleDeleteJob(deleteTarget)}
          onClose={() => setDeleteTarget(null)}
        />
      )}
      </div>
    </WikiHomeLayout>
  );
}

// ---------------------------------------------------------------------------
// Small presentational pieces
// ---------------------------------------------------------------------------

function CandidateCard({
  candidate,
  mundo,
  suggestionDecisions,
  onSuggestionDecision,
  decidingSuggestionId,
  onSectionChange,
  sectionUpdating,
  decision,
  onDecisionChange,
  open,
  scrollOnOpen,
  onOpenChange,
}: {
  candidate: ImportCandidate;
  mundo: string;
  suggestionDecisions: Map<string, "approved" | "rejected">;
  onSuggestionDecision: (
    candidateId: string,
    suggestionId: string,
    decision: "approve" | "reject",
  ) => void;
  decidingSuggestionId: string | null;
  onSectionChange: (section: string) => void;
  sectionUpdating: boolean;
  decision: "include" | "exclude" | null;
  onDecisionChange: (decision: "include" | "exclude") => void;
  open: boolean;
  scrollOnOpen: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const { t } = useAppLanguage();
  const hasIssues = blockingIssues(candidate).length > 0;
  const needsReview = candidateNeedsReview(candidate);
  const reviewReason = needsReview
    ? candidateReviewReason(candidate, t)
    : "";

  const suggestions = candidate.enrichment_json ?? [];
  // PR3+ — vision suggestions ride in the same enrichment payload with
  // ``__type__: "vision"``. They render in their own card family (verdict +
  // per-image approval) below; the text family keeps classification and
  // relationship cards.
  const visionSuggestions = suggestions.filter(
    (s): s is VisionSuggestion & { __type__: "vision" } =>
      s.__type__ === "vision",
  );
  const textSuggestions = suggestions.filter(
    (s): s is Exclude<ImportSuggestion, VisionSuggestion & { __type__: "vision" }> =>
      s.__type__ !== "vision",
  );
  // Funnel candidates (generated/fallback) materialize the proposed metadata
  // from ``candidate.frontmatter``; text/relationship suggestions are advisory
  // and their approve/reject IDs are ignored by execute. Offering buttons for
  // them would be a dead decision. Legacy/manual candidates keep the controls.
  const readonlyTextSuggestions =
    candidate.frontmatter !== null && candidate.frontmatter.state !== "manual";
  // Importador-auto-frontmatter (Phase 4) — analyzed metadata for the ficha.
  const fmBadge = candidate.frontmatter
    ? frontmatterStateBadge(candidate.frontmatter.state)
    : null;
  const unresolvedMediaSpans = unresolvedMedia(candidate);
  const resolvedMediaCount =
    candidate.media_diagnostics.length - unresolvedMediaSpans.length;
  // Canonical identity: the ficha's stable ``::``-qualified identity. Prefer
  // the display title for the human label; fall back to the identity itself.
  const fichaTitle =
    candidate.display_title || candidate.normalized_identity;

  const decisionState = needsReview ? (decision ?? "pending") : "ready";
  const destinationControl = (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted">
      <label className="flex items-center gap-2 font-semibold uppercase tracking-wide">
        {t("importer.candidate.sectionLabel")}
        <select
          value={candidate.section || ""}
          onChange={(e) => onSectionChange(e.target.value)}
          disabled={sectionUpdating}
          aria-label={t("importer.candidate.sectionAria", {
            title: fichaTitle,
          })}
          className="rounded border border-edge bg-surface-raised px-2 py-0.5 text-xs font-normal normal-case tracking-normal text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-action/50"
        >
          {!candidate.section && (
            <option value="" disabled>
              {t("importer.sections.unassigned")}
            </option>
          )}
          {CLASSIFIER_SECTIONS.map((section) => (
            <option key={section} value={section}>
              {t(sectionKey(section))}
            </option>
          ))}
        </select>
      </label>
      {candidate.target_resolution &&
        typeof candidate.target_resolution.canonical_path === "string" &&
        candidate.target_resolution.canonical_path && (
          <span
            className="break-all font-mono"
            data-testid={`destination-path-${candidate.candidate_id}`}
          >
            {candidate.target_resolution.canonical_path}
          </span>
        )}
    </div>
  );
  const detailsRef = useRef<HTMLDetailsElement | null>(null);
  const wasOpen = useRef(open);
  // When a ficha opens (user accordion or auto-advance), bring its title into
  // view so the reviewer always knows which ficha they are looking at.
  useEffect(() => {
    if (open && !wasOpen.current && scrollOnOpen) {
      detailsRef.current?.scrollIntoView?.({
        behavior: "smooth",
        block: "start",
      });
    }
    wasOpen.current = open;
  }, [open, scrollOnOpen]);
  return (
    <details
      ref={detailsRef}
      open={open}
      onToggle={(event) => {
        if (event.currentTarget.open !== open) {
          onOpenChange(event.currentTarget.open);
        }
      }}
      data-decision={decisionState}
      className={cn(
        "group scroll-mt-20 rounded-lg border bg-surface-raised",
        needsReview
          ? decision === "exclude"
            ? "border-status-error bg-status-error/5"
            : decision === "include"
              ? "border-status-success bg-status-success/5"
              : "border-action/40"
          : "border-edge",
      )}
    >
      <summary
        data-testid={`candidate-summary-${candidate.candidate_id}`}
        className="flex cursor-pointer flex-wrap items-center justify-between gap-2 px-4 py-3 text-small font-medium text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-action/50 [&::-webkit-details-marker]:hidden"
      >
        <span className="min-w-0">
          <span className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
            <span
              role="heading"
              aria-level={3}
              className="truncate font-heading text-h3 font-semibold text-primary"
            >
              {fichaTitle}
            </span>
            <span className="text-xs font-normal text-muted">
              {candidate.provenance.source_path}
            </span>
          </span>
          {needsReview && (
            <span
              className={cn(
                "block text-xs font-normal group-open:hidden",
                decision === "exclude"
                  ? "text-status-error"
                  : decision === "include"
                    ? "text-status-success"
                    : "text-action",
              )}
            >
              {reviewReason}
            </span>
          )}
        </span>
        <span className="flex flex-wrap items-center gap-2">
          <Badge className="border-edge bg-surface text-primary">
            {candidate.section
              ? t(sectionKey(candidate.section))
              : t("importer.sections.unassigned")}
          </Badge>
          {needsReview ? (
            decision === "exclude" ? (
              <span data-testid={`candidate-state-${candidate.candidate_id}`}>
                <Badge className="border-status-error/40 bg-status-error/10 text-status-error">
                  {t("importer.candidate.leftOut")}
                </Badge>
              </span>
            ) : decision === "include" ? (
              <span data-testid={`candidate-state-${candidate.candidate_id}`}>
                <Badge variant="info">
                  {t("importer.candidate.asDraft")}
                </Badge>
              </span>
            ) : (
              <span data-testid={`candidate-state-${candidate.candidate_id}`}>
                <Badge variant="warning">
                  {t("importer.candidate.pendingDecision")}
                </Badge>
              </span>
            )
          ) : (
            <span className="text-xs font-normal text-status-success">
              {t("importer.candidate.ready")}
            </span>
          )}
          {candidate.images.length > 0 && (
            <Badge variant="info">{t("importer.candidate.imagesCount", { count: candidate.images.length })}</Badge>
          )}
          {suggestions.length > 0 && (
            <Badge variant="info">{t(suggestions.length === 1 ? "importer.candidate.suggestions.one" : "importer.candidate.suggestions.many", { count: suggestions.length })}</Badge>
          )}
          <Icon name="chevron-down" size={14} className="transition-transform group-open:rotate-180" />
        </span>
      </summary>
      <div className="border-t border-edge px-4 py-3">
        {needsReview && (
          <section
            data-testid={`review-decision-${candidate.candidate_id}`}
            aria-labelledby={`decision-title-${candidate.candidate_id}`}
            className={cn(
              "rounded-lg border-2 p-3",
              decision === "exclude"
                ? "border-status-error/60 bg-status-error/5"
                : decision === "include"
                  ? "border-status-success/60 bg-status-success/5"
                  : "border-action/50 bg-action/5",
            )}
          >
            <p
              className={cn(
                "text-xs font-semibold uppercase tracking-wide",
                decision === "exclude"
                  ? "text-status-error"
                  : decision === "include"
                    ? "text-status-success"
                    : "text-action",
              )}
            >
              {t("importer.review.decision.eyebrow")}
            </p>
            {hasIssues ? (
              <ul
                id={`decision-title-${candidate.candidate_id}`}
                data-testid={`issues-${candidate.candidate_id}`}
                className="mt-1 flex flex-col gap-0.5 text-small font-medium text-primary first-letter:uppercase"
              >
                {candidate.okf_issues.map((issue, index) => {
                  const advisory =
                    issue &&
                    typeof issue === "object" &&
                    (issue as { advisory?: boolean }).advisory === true;
                  return (
                    <li key={index}>
                      {advisory
                        ? `${t("importer.issue.advisoryLabel")}: `
                        : ""}
                      {humanizeIssue(issue, t, candidate.frontmatter?.type)}
                    </li>
                  );
                })}
              </ul>
            ) : reviewReason ? (
              <p
                id={`decision-title-${candidate.candidate_id}`}
                className="mt-1 text-small font-medium text-primary first-letter:uppercase"
              >
                {reviewReason}
              </p>
            ) : null}
            <div
              role="radiogroup"
              aria-label={t("importer.review.decision.aria", {
                title: fichaTitle,
              })}
              className="mt-2 grid grid-cols-1 gap-2 tablet:grid-cols-2 desktop:grid-cols-2"
            >
              <label
                className={cn(
                  "flex cursor-pointer items-start gap-2 rounded-md border p-2 transition-colors focus-within:ring-2 focus-within:ring-action/50",
                  decision === "include"
                    ? "border-status-success bg-status-success/10"
                    : "border-edge bg-surface hover:border-action/40",
                )}
              >
                <input
                  type="radio"
                  name={`decision-${candidate.candidate_id}`}
                  className={cn(
                    "mt-0.5 h-4 w-4",
                    decision === "include"
                      ? "accent-status-success"
                      : decision === "exclude"
                        ? "accent-status-error"
                        : "accent-action",
                  )}
                  checked={decision === "include"}
                  onChange={() => onDecisionChange("include")}
                />
                <span className="min-w-0">
                  <span className="block text-small font-medium text-primary">
                    {t("importer.review.decision.include")}
                  </span>
                  <span className="block text-xs text-muted">
                    {t("importer.review.decision.includeHint")}
                  </span>
                </span>
              </label>
              <label
                className={cn(
                  "flex cursor-pointer items-start gap-2 rounded-md border p-2 transition-colors focus-within:ring-2 focus-within:ring-action/50",
                  decision === "exclude"
                    ? "border-status-error bg-status-error/10"
                    : "border-edge bg-surface hover:border-action/40",
                )}
              >
                <input
                  type="radio"
                  name={`decision-${candidate.candidate_id}`}
                  className={cn(
                    "mt-0.5 h-4 w-4",
                    decision === "exclude"
                      ? "accent-status-error"
                      : decision === "include"
                        ? "accent-status-success"
                        : "accent-action",
                  )}
                  checked={decision === "exclude"}
                  onChange={() => onDecisionChange("exclude")}
                />
                <span className="min-w-0">
                  <span className="block text-small font-medium text-primary">
                    {t("importer.review.decision.exclude")}
                  </span>
                  <span className="block text-xs text-muted">
                    {t("importer.review.decision.excludeHint")}
                  </span>
                </span>
              </label>
            </div>
            {decision === null && (
              <p className="mt-2 text-xs font-medium text-action">
                {t("importer.review.decision.undecided")}
              </p>
            )}
            <div className="mt-2.5 border-t border-edge pt-2">
              {destinationControl}
            </div>
          </section>
        )}

        {!needsReview && <div className="mb-2">{destinationControl}</div>}

        {/* Información de solo lectura — sin controles, sin cajas de decisión. */}
        <section
          className="mt-3 border-t border-edge pt-2"
          aria-label={t("importer.candidate.infoTitle")}
        >
          <p className="text-xs font-semibold uppercase tracking-wide text-muted">
            {t("importer.candidate.infoTitle")}
          </p>
          {candidate.summary && (
            <p
              className="mt-1 text-small text-primary"
              data-testid={`summary-${candidate.candidate_id}`}
            >
              <span className="mr-1 text-xs text-muted">
                {t("importer.candidate.summary")}:
              </span>
              {candidate.summary}
            </p>
          )}
          {candidate.frontmatter && (
            <div
              className="mt-1"
              data-testid={`frontmatter-${candidate.candidate_id}`}
            >
              <span className="sr-only">
                {t("importer.candidate.frontmatter")}
              </span>
              <dl
                data-testid={`candidate-frontmatter-${candidate.candidate_id}`}
                className="grid grid-cols-1 gap-x-6 gap-y-1 text-small tablet:grid-cols-2 desktop:grid-cols-2"
              >
                <div className="flex gap-2">
                  <dt className="shrink-0 text-xs text-muted">
                    {t("importer.candidate.title")}
                  </dt>
                  <dd className="text-primary">{candidate.frontmatter.title}</dd>
                </div>
                <div className="flex gap-2">
                  <dt className="shrink-0 text-xs text-muted">
                    {t("importer.candidate.type")}
                  </dt>
                  <dd className="text-primary">
                    {candidate.frontmatter.type || "—"}
                  </dd>
                </div>
                {candidate.frontmatter.description && (
                  <div className="flex gap-2 tablet:col-span-2 desktop:col-span-2">
                    <dt className="shrink-0 text-xs text-muted">
                      {t("importer.candidate.description")}
                    </dt>
                    <dd className="text-primary">
                      {candidate.frontmatter.description}
                    </dd>
                  </div>
                )}
                {candidate.frontmatter.relaciones.length > 0 && (
                  <div className="flex gap-2 tablet:col-span-2 desktop:col-span-2">
                    <dt className="shrink-0 text-xs text-muted">
                      {t("importer.candidate.relations")}
                    </dt>
                    <dd className="flex flex-wrap gap-1">
                      {candidate.frontmatter.relaciones.map((rel) => (
                        <span
                          key={rel}
                          className="rounded-full border border-edge bg-surface-raised px-2 py-0.5 font-mono text-xs text-primary"
                        >
                          {rel}
                        </span>
                      ))}
                    </dd>
                  </div>
                )}
              </dl>
            </div>
          )}
        </section>

        {candidate.media_diagnostics.length > 0 && (
          <div className="mt-3" data-testid={`media-diagnostics-${candidate.candidate_id}`}>
            <p className="text-xs text-muted">
              {t("importer.candidate.referencedImages")}{" "}
              {resolvedMediaCount > 0 && (
                <span className="text-status-success">
                  · {t(resolvedMediaCount === 1 ? "importer.candidate.resolved.one" : "importer.candidate.resolved.many", { count: resolvedMediaCount })}
                </span>
              )}
              {unresolvedMediaSpans.length > 0 && (
                <span className="text-action">
                  {" "}
                  · {t(unresolvedMediaSpans.length === 1 ? "importer.candidate.unresolvedCount.one" : "importer.candidate.unresolvedCount.many", { count: unresolvedMediaSpans.length })}
                </span>
              )}
            </p>
            {unresolvedMediaSpans.length > 0 && (
              <p
                data-testid={`media-warning-${candidate.candidate_id}`}
                className="mt-1 text-xs text-action"
              >
                {t("importer.candidate.unresolvedMedia", {
                  count: unresolvedMediaSpans.length,
                })}
              </p>
            )}
            <ul className="mt-2 flex flex-col gap-2">
              {candidate.media_diagnostics.map((diag) => (
                <li
                  key={diag.image_key}
                  className="rounded-md border border-edge bg-surface px-3 py-2"
                >
                  <span className="font-mono text-xs text-primary">
                    {diag.reference}
                  </span>
                  {diag.status === "unresolved" && (
                    <span className="ml-2 text-xs text-action">
                      {t("importer.candidate.noDefinition")}
                    </span>
                  )}
                  {diag.status === "resolved" && (
                    <span className="ml-2 text-xs text-status-success">
                      {diag.target_path}
                    </span>
                  )}
                </li>
              ))}
            </ul>
          </div>
        )}

        {candidate.images.length > 0 && (
          <div className="mt-3">
            <p className="text-xs text-muted">
              {t("importer.candidate.imagesIntro")}
            </p>
            <ul className="mt-2 flex flex-col gap-2">
              {candidate.images.map((placement) => (
                <ImagePlacementRow
                  key={placement.gallery_asset_id}
                  placement={placement}
                  mundo={mundo}
                />
              ))}
            </ul>
          </div>
        )}

        {/* Slice 2 — advisory enrichment suggestions. Each card is an
            independent decision; visual distinction (border + badge) keeps
            suggested fields separate from the deterministic diagnosis. */}
        {textSuggestions.length > 0 && (
          <div className="mt-3" data-testid={`suggestions-${candidate.candidate_id}`}>
            <p className="text-xs text-muted">
              {t(
                readonlyTextSuggestions
                  ? "importer.candidate.textSuggestionsIntroAuto"
                  : "importer.candidate.textSuggestionsIntro",
              )}
            </p>
            <ul className="mt-2 flex flex-col gap-2">
              {textSuggestions.map((suggestion) => (
                <SuggestionCard
                  key={suggestion.id}
                  candidateId={candidate.candidate_id}
                  suggestion={suggestion}
                  decision={
                    suggestionDecisions.get(suggestion.id) ?? null
                  }
                  busy={decidingSuggestionId === suggestion.id}
                  readOnly={readonlyTextSuggestions}
                  onDecision={onSuggestionDecision}
                />
              ))}
            </ul>
          </div>
        )}

        {/* PR3+ — vision suggestions (media review). Advisory like the text
            family, but they approve/reject the IMAGE: approved originals are
            registered in the gallery at execute and the description becomes
            the markdown alt-text. Uses the same decisions endpoint + ID
            commitment as text suggestions. */}
        {visionSuggestions.length > 0 && (
          <div
            className="mt-3"
            data-testid={`vision-suggestions-${candidate.candidate_id}`}
          >
            <p className="text-xs text-muted">
              {t("importer.candidate.visionSuggestionsIntro")}
            </p>
            <ul className="mt-2 flex flex-col gap-2">
              {visionSuggestions.map((suggestion) => (
                <VisionSuggestionCard
                  key={suggestion.id}
                  candidateId={candidate.candidate_id}
                  suggestion={suggestion}
                  decision={suggestionDecisions.get(suggestion.id) ?? null}
                  busy={decidingSuggestionId === suggestion.id}
                  onDecision={onSuggestionDecision}
                />
              ))}
            </ul>
          </div>
        )}
        <details
          data-testid={`technical-details-${candidate.candidate_id}`}
          className="mt-3 rounded-md border border-edge bg-surface p-2"
        >
          <summary className="cursor-pointer px-1 py-1 text-xs font-medium text-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-action/50 [&::-webkit-details-marker]:hidden">
            {t("importer.candidate.technicalDetails")}
          </summary>
          <div className="mt-2 px-1 pb-1">
        {fmBadge && (
          <p
            data-testid={`frontmatter-state-${candidate.candidate_id}`}
            className="mb-2 px-1 text-xs text-muted"
          >
            {t("importer.candidate.metadataOrigin")}:{" "}
            <span className="text-primary">{t(fmBadge.labelKey)}</span>
          </p>
        )}
        <dl
          data-testid={`candidate-meta-${candidate.candidate_id}`}
          className="grid grid-cols-1 gap-x-6 gap-y-1 text-small tablet:grid-cols-2 desktop:grid-cols-2"
        >
          <div>
            <dt className="text-xs text-muted">{t("importer.candidate.origin")}</dt>
            <dd className="text-primary">{candidate.provenance.source_path}</dd>
          </div>
          {candidate.canonical_id && (
            <div data-testid={`canonical-id-${candidate.candidate_id}`}>
              <dt className="text-xs text-muted">{t("importer.candidate.canonicalId")}</dt>
              <dd className="break-words font-mono text-primary">
                {candidate.canonical_id}
              </dd>
            </div>
          )}
          {candidate.provenance.heading_path && (
            <div>
              <dt className="text-xs text-muted">{t("importer.candidate.originSection")}</dt>
              <dd className="text-primary">
                {candidate.provenance.heading_path}
              </dd>
            </div>
          )}
          {candidate.provenance.nearby_text_anchor && (
            <div>
              <dt className="text-xs text-muted">{t("importer.candidate.nearbyContext")}</dt>
              <dd className="truncate text-muted" title={candidate.provenance.nearby_text_anchor}>
                {candidate.provenance.nearby_text_anchor}
              </dd>
            </div>
          )}
          <div>
            <dt className="text-xs text-muted">{t("importer.candidate.size")}</dt>
            <dd className="text-primary">{formatBytes(candidate.size_bytes)}</dd>
          </div>
        </dl>

        {candidate.content_preview && (
          <div className="mt-3">
            <p className="text-xs text-muted">{t("importer.candidate.preview")}</p>
            <pre className="mt-1 max-h-40 overflow-y-auto whitespace-pre-wrap rounded-md border border-edge bg-surface p-3 text-xs text-muted">
              {candidate.content_preview}
            </pre>
          </div>
        )}

        {candidate.relation_quality && candidate.relation_quality.length > 0 && (
          <div
            className="mt-3"
            data-testid={`relation-quality-${candidate.candidate_id}`}
          >
            <p className="text-xs text-muted">
              {t("importer.candidate.relationQuality")}
            </p>
            <p className="mt-1 text-xs text-muted">
              {candidate.relation_quality
                .map((tag) =>
                  t(
                    RELATION_QUALITY_LABEL_KEYS[
                      tag as keyof typeof RELATION_QUALITY_LABEL_KEYS
                    ] ?? "importer.candidate.relationQuality",
                  ),
                )
                .join(" · ")}
            </p>
          </div>
        )}

          </div>
        </details>
      </div>
    </details>
  );
}

/** Slice 2 — visually distinct enrichment status banner. */
function EnrichmentStatusBanner({ status }: { status: EnrichmentStatus }) {
  const { t } = useAppLanguage();
  if (status === "disabled") return null;
  if (status === "ok") {
    return (
      <div
        className="mt-4 rounded-lg border border-status-success/40 bg-status-success/10 px-4 py-3 text-small text-primary"
        role="status"
        aria-live="polite"
        data-testid="enrichment-banner"
        data-enrichment-status="ok"
      >
        <Icon name="lightbulb" size={16} />
        <span className="ml-2 font-medium">
          {t("importer.enrich.ok.title")}
        </span>{" "}
        {t("importer.enrich.ok.body")}
      </div>
    );
  }
  if (status === "no_suggestions") {
    return (
      <div
        className="mt-4 rounded-lg border border-edge bg-surface px-4 py-3 text-small text-muted"
        role="status"
        aria-live="polite"
        data-testid="enrichment-banner"
        data-enrichment-status="no_suggestions"
      >
        <Icon name="lightbulb" size={16} />
        <span className="ml-2">{t("importer.enrich.none")}</span>
      </div>
    );
  }
  // error: gateway unavailable / timeout / malformed. Fail-open: analyze
  // already succeeded; the banner exists so reviewers know enrichment was
  // attempted but produced nothing.
  return (
    <div
      className="mt-4 rounded-lg border border-action/40 bg-action/5 px-4 py-3 text-small text-primary"
      role="status"
      aria-live="polite"
      data-testid="enrichment-banner"
      data-enrichment-status="error"
    >
      <Icon name="error" size={16} />
      <span className="ml-2 font-medium">
        {t("importer.enrich.error.title")}
      </span>{" "}
      {t("importer.enrich.error.body")}
    </div>
  );
}

/**
 * Human-readable target label for a relationship suggestion.
 *
 * Prefer the readable ``target_name`` over the internal ``target_candidate_id``
 * (a hex id that means nothing to a reviewer). Fall back to the id only when
 * the name is missing/blank, and to "?" when both are absent.
 */
function relationshipTargetLabel(rel: RelationshipSuggestion): string {
  const name = rel.target_name?.trim();
  if (name) return name;
  const id = rel.target_candidate_id?.trim();
  if (id) return id;
  return "?";
}

/**
 * Slice 2 — one advisory suggestion card. Visual distinction:
 * ``border-status-success/40 bg-status-success/5`` for classification, ``border-edge bg-surface``
 * for relationship. Approved/rejected states are persisted via the
 * decisions endpoint and reflected here from server truth.
 */
function SuggestionCard({
  candidateId,
  suggestion,
  decision,
  busy,
  readOnly = false,
  onDecision,
}: {
  candidateId: string;
  suggestion: ImportSuggestion;
  decision: "approved" | "rejected" | null;
  busy: boolean;
  readOnly?: boolean;
  onDecision: (
    candidateId: string,
    suggestionId: string,
    decision: "approve" | "reject",
  ) => void;
}) {
  const { t } = useAppLanguage();
  const isClassification = suggestion.__type__ === "classification";
  const cls = isClassification ? (suggestion as ClassificationSuggestion) : null;
  const rel = !isClassification ? (suggestion as RelationshipSuggestion) : null;
  const confidencePct = Math.round(
    (isClassification ? cls!.confidence : rel!.confidence) * 100,
  );
  const providerLabel =
    (isClassification ? cls!.provenance : rel!.provenance)?.provider ??
    t("importer.provider.assistant");
  const modelLabel =
    (isClassification ? cls!.provenance : rel!.provenance)?.model ?? "";

  return (
    <li
      className={cn(
        "flex flex-col gap-2 rounded-md border p-3",
        isClassification
          ? "border-status-success/40 bg-status-success/5"
          : "border-edge bg-surface",
        decision === "approved" && "ring-1 ring-status-success/40",
        decision === "rejected" && "opacity-70",
      )}
      data-testid={`suggestion-${suggestion.id}`}
      data-suggestion-state={decision ?? "pending"}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <Badge variant={isClassification ? "info" : "default"}>
            {isClassification ? t("importer.suggestion.kind.classification") : t("importer.suggestion.kind.relationship")}
          </Badge>
          <span className="text-small font-medium text-primary">
            {isClassification
              ? t("importer.suggestion.type", { type: cls!.type || t("importer.suggestion.noType") })
              : `${rel!.relationship_type} → ${relationshipTargetLabel(rel!)}`}
          </span>
          {isClassification && cls!.tags.length > 0 && (
            <span className="flex flex-wrap gap-1">
              {cls!.tags.map((tag) => (
                <Badge key={tag} variant="default">
                  #{tag}
                </Badge>
              ))}
            </span>
          )}
        </div>
        <span className="text-xs text-muted" title={t("importer.suggestion.confidenceTitle")}>
          {t("importer.suggestion.confidence", { pct: confidencePct })}
        </span>
      </div>
      {(isClassification ? cls!.evidence : rel!.evidence) && (
        isClassification ? (
          <p className="text-xs text-muted">{cls!.evidence}</p>
        ) : (
          <p className="text-sm font-medium text-primary">{rel!.evidence}</p>
        )
      )}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-xs text-muted">
          {t("importer.suggestion.origin", { provider: providerLabel })}
          {modelLabel && ` · ${modelLabel}`}
        </span>
        {!readOnly && (
          <div className="flex gap-2">
            <Button
              variant={decision === "approved" ? "primary" : "secondary"}
              size="sm"
              disabled={busy || decision === "approved"}
              onClick={() => onDecision(candidateId, suggestion.id, "approve")}
              aria-label={t("importer.suggestion.approveAria", { id: suggestion.id })}
              data-testid={`suggestion-approve-${suggestion.id}`}
            >
              <Icon name="check" size={14} />
              {t("importer.suggestion.approve")}
            </Button>
            <Button
              variant={decision === "rejected" ? "primary" : "ghost"}
              size="sm"
              disabled={busy || decision === "rejected"}
              onClick={() => onDecision(candidateId, suggestion.id, "reject")}
              aria-label={t("importer.suggestion.rejectAria", { id: suggestion.id })}
              data-testid={`suggestion-reject-${suggestion.id}`}
            >
              <Icon name="close" size={14} />
              {t("importer.suggestion.reject")}
            </Button>
          </div>
        )}
      </div>
      {!readOnly && decision === "rejected" && (
        <p className="text-xs text-muted">
          {t("importer.suggestion.rejected")}
        </p>
      )}
    </li>
  );
}

function ImagePlacementRow({
  placement,
  mundo,
}: {
  placement: ImportImagePlacement;
  mundo: string;
}) {
  const { t } = useAppLanguage();
  const ambiguous = placement.placement_status === "ambiguous";
  const markdown = `![${placement.alt_text || t("importer.image.altFallback")}](${placement.relative_media_path})`;
  const cleanPath = placement.relative_media_path.replace(
    /#(left|right|center|sm|lg)(?:-(sm|lg))?$/i,
    "",
  );

  // PR2 (docx-image-extraction): the DOCX position contract is additive and
  // optional — legacy/markdown placements simply omit these fields.
  const documentOrder = placement.document_order ?? 0;
  const anchorType = placement.anchor_type ?? "";
  const structuralPath = placement.structural_path ?? "";
  const headingPath = placement.heading_path ?? "";
  const contextText = placement.context_text ?? "";
  const warnings = placement.warnings ?? [];
  const anchorLabel =
    anchorType === "inline"
      ? t("importer.image.anchor.inline")
      : anchorType === "anchor"
        ? t("importer.image.anchor.block")
        : "";

  return (
    <li
      className={cn(
        "flex flex-col gap-2 rounded-md border p-3 tablet:flex-row tablet:items-start desktop:flex-row desktop:items-start",
        ambiguous ? "border-action/50 bg-action/5" : "border-edge bg-surface",
      )}
    >
      <div className="shrink-0 overflow-hidden rounded-md border border-edge bg-surface-raised">
        <img
          src={getMediaUrl(mundo, cleanPath)}
          alt={placement.alt_text || placement.relative_media_path}
          className="h-16 w-24 object-cover"
        />
      </div>
      <div className="min-w-0 flex-1">
        <p className="text-xs text-primary">
          {placement.relative_media_path}
          {ambiguous && (
            <Badge variant="warning" className="ml-2">
              {t("importer.image.needsReview")}
            </Badge>
          )}
        </p>
        {(documentOrder > 0 || anchorLabel || structuralPath) && (
          <div className="mt-1 flex flex-wrap items-center gap-1.5 text-xs text-muted">
            {documentOrder > 0 && (
              <span aria-label={t("importer.image.sourceOrderAria", { order: documentOrder })}>
                #{documentOrder}
              </span>
            )}
            {anchorLabel && (
              <Badge variant={anchorType === "inline" ? "info" : "default"}>
                {anchorLabel}
              </Badge>
            )}
            {structuralPath && (
              <code className="rounded bg-surface-raised px-1.5 py-0.5 text-muted">
                {structuralPath}
              </code>
            )}
          </div>
        )}
        {headingPath && (
          <p className="mt-1 text-xs text-muted">
            {t("importer.image.section", { path: headingPath })}
          </p>
        )}
        {contextText && (
          <p className="mt-1 truncate text-xs text-muted" title={contextText}>
            {t("importer.image.context", { text: contextText })}
          </p>
        )}
        <p className="mt-1 text-xs text-muted">
          {placement.target_ficha
            ? t("importer.image.target", { target: placement.target_ficha })
            : t("importer.image.targetPending")}
        </p>
        {warnings.length > 0 && (
          <ul
            className="mt-2 flex flex-col gap-1 rounded-md border border-action/40 bg-action/5 p-2"
            aria-label={t("importer.image.warningsAria")}
          >
            {warnings.map((warning, index) => (
              <li key={index} className="text-xs text-action">
                {warning}
              </li>
            ))}
          </ul>
        )}
        <p className="mt-2 text-xs text-muted">{t("importer.image.markdownResult")}</p>
        <code className="mt-0.5 block overflow-x-auto rounded bg-surface px-2 py-1 text-xs text-muted">
          {markdown}
        </code>
        <div className="mt-2 max-w-sm">
          <MarkdownViewer content={markdown} mundo={mundo} />
        </div>
      </div>
    </li>
  );
}

function ResultPanel({
  job,
  outcomes,
  mundo,
  onResume,
  onRetryAnalyze,
  onRollback,
  onNewImport,
  onNavigateEditor,
}: {
  job: ImportJob | null;
  outcomes: ImportExecutionOutcome[];
  mundo: string;
  onResume: () => void;
  onRetryAnalyze: () => void;
  onRollback: () => void;
  onNewImport: () => void;
  onNavigateEditor: (target: string) => void;
}) {
  const { t } = useAppLanguage();
  if (!job) {
    return (
      <div className="col-span-full mt-5">
        <div className="rounded-lg border border-edge bg-surface-raised p-6">
          <p className="text-body text-muted">
            {t("importer.result.noState")}
          </p>
          <div className="mt-4">
            <Button variant="secondary" onClick={onNewImport}>
              {t("importer.result.newImport")}
            </Button>
          </div>
        </div>
      </div>
    );
  }

  const state = job.state;
  const success = state === "completed";
  const cancelled = state === "cancelled";
  const failed = state === "failed";
  const rolledBack = state === "rolled_back";

  const summary = outcomes.reduce(
    (acc, o) => {
      if (o.written && o.action === "add") acc.added += 1;
      else if (o.written && o.action === "replace") acc.replaced += 1;
      else if (o.action === "keep") acc.kept += 1;
      else if (o.action === "skip") acc.skipped += 1;
      else if (o.action === "review") acc.needsReview += 1;
      if (!o.written && o.action !== "keep" && o.action !== "skip") {
        acc.errors += 1;
      }
      return acc;
    },
    { added: 0, replaced: 0, kept: 0, skipped: 0, needsReview: 0, errors: 0 },
  );
  const papeleraEntries = outcomes.filter((o) => o.papelera_entry);

  return (
    <div className="col-span-full mt-5">
      <div
        className={cn(
          "rounded-lg border p-6",
          success ? "border-status-success/40 bg-status-success/10" : "border-edge bg-surface-raised",
        )}
      >
        <h2 className="font-heading text-h4 text-primary">
          {success && t("importer.result.completed")}
          {cancelled && t("importer.result.cancelled")}
          {failed && t("importer.result.failed")}
          {rolledBack && t("importer.result.rolledBack")}
          {!success && !cancelled && !failed && !rolledBack && t("importer.result.intermediate")}
        </h2>

        {success && (
          <div className="mt-3" role="status" aria-live="polite">
            <p className="text-body text-primary">
              {t("importer.result.completedBody", { mundo })}
            </p>
            {outcomes.length > 0 && (
              <ul className="mt-3 flex flex-wrap gap-2 text-small">
                {summary.added > 0 && (
                  <li className="rounded bg-surface px-2 py-1 text-primary">
                    {t("importer.result.added", { count: summary.added })}
                  </li>
                )}
                {summary.replaced > 0 && (
                  <li className="rounded bg-surface px-2 py-1 text-primary">
                    {t("importer.result.replaced", { count: summary.replaced })}
                  </li>
                )}
                {summary.kept > 0 && (
                  <li className="rounded bg-surface px-2 py-1 text-muted">
                    {t("importer.result.kept", { count: summary.kept })}
                  </li>
                )}
                {summary.skipped > 0 && (
                  <li className="rounded bg-surface px-2 py-1 text-muted">
                    {t("importer.result.skipped", { count: summary.skipped })}
                  </li>
                )}
              </ul>
            )}
            {papeleraEntries.length > 0 && (
              <p className="mt-3 text-small text-muted">
                {t("importer.result.trashNotice")}
              </p>
            )}
          </div>
        )}

        {cancelled && (
          <p className="mt-3 text-body text-muted" role="status">
            {t("importer.result.cancelledBody")}
          </p>
        )}

        {failed && (
          <div className="mt-3">
            <p className="text-body text-muted">
              {job.error || t("importer.error.analysisOrImportFailed")}
            </p>
          </div>
        )}

        {rolledBack && (
          <p className="mt-3 text-body text-muted" role="status">
            {t("importer.result.rolledBackBody")}
          </p>
        )}

        {!success && !cancelled && !failed && !rolledBack && (
          <p className="mt-3 text-body text-muted">
            {t("importer.result.intermediateBody", { state })}
          </p>
        )}
      </div>

      {outcomes.length > 0 && (
        <div className="mt-4">
          <h3 className="font-heading text-h4 text-primary">
            {t("importer.result.perItem")}
          </h3>
          <ul className="mt-2 flex flex-col gap-2">
            {outcomes.map((outcome) => (
              <li
                key={outcome.candidate_id}
                className="rounded-lg border border-edge bg-surface-raised px-4 py-3 text-small text-primary"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="min-w-0 truncate">
                    {outcome.target || outcome.candidate_id}
                  </span>
                  <span className="flex items-center gap-2">
                    <Badge
                      variant={
                        outcome.written || outcome.action === "keep" || outcome.action === "skip"
                          ? "info"
                          : "warning"
                      }
                    >
                      {outcome.action}
                    </Badge>
                    {outcome.papelera_entry && (
                      <Badge variant="info">{t("importer.result.trashBadge")}</Badge>
                    )}
                  </span>
                </div>
                {outcome.detail && (
                  <p className="mt-1 text-xs text-muted">
                    {outcome.detail}
                  </p>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}

      {summary.errors > 0 && (
        <div className="mt-4 rounded-lg border border-action/40 bg-action/5 p-4" role="alert">
          <p className="text-small text-primary">
            {t(summary.errors === 1 ? "importer.result.errors.one" : "importer.result.errors.many", { count: summary.errors })}
          </p>
        </div>
      )}

      <div className="mt-5 flex flex-wrap gap-2">
        {success && outcomes.filter((o) => o.written).length > 0 && (
          <Button
            variant="secondary"
            onClick={() => {
              const firstTarget = outcomes.find((o) => o.written && o.target)?.target;
              if (firstTarget) onNavigateEditor(firstTarget);
            }}
          >
            <Icon name="corner-up-right" size={16} />
            {t("importer.result.goEditor")}
          </Button>
        )}
        {cancelled && (
          <Button variant="secondary" onClick={onResume}>
            <Icon name="corner-up-right" size={16} />
            {t("importer.result.resumeReview")}
          </Button>
        )}
        {failed && (
          <Button variant="secondary" onClick={onRetryAnalyze}>
            <Icon name="corner-up-right" size={16} />
            {t("importer.retry")}
          </Button>
        )}
        {(success || rolledBack) && (
          <Button variant="ghost" onClick={onRollback} disabled={rolledBack}>
            <Icon name="history" size={16} />
            {rolledBack ? t("importer.result.alreadyRolledBack") : t("importer.result.rollback")}
          </Button>
        )}
        <Button variant="ghost" onClick={onNewImport}>
          {t("importer.result.newImport")}
        </Button>
      </div>
    </div>
  );
}
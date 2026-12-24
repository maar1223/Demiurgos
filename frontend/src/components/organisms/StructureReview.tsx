import { useCallback, useEffect, useMemo, useState } from "react";
import { ApiError } from "@/api/types";
import type { FileNode } from "@/api/types";
import { getFileTree } from "@/api/wiki";
import {
  applyStructureProposal,
  dismissStructureProposal,
  requestStructureConfirmation,
  requestStructureUndoConfirmation,
  undoStructureProposal,
  type StructureApplyResult,
  type StructureOperation,
  type StructureProposal,
} from "@/api/structureProposals";
import { Icon } from "@/components/atoms/Icon";
import { useAppLanguage } from "@/hooks/useAppLanguage";

type FolderOp = Extract<StructureOperation, { kind: "create_folder" }>;
type MoveOp = Extract<StructureOperation, { kind: "move" }>;
type Phase =
  | "pending"
  | "applying"
  | "applied"
  | "undone"
  | "undoing"
  | "error"
  | "undoError";

const VISIBLE_MOVES = 5;

interface StructureReviewProps {
  mundo: string;
  proposal: StructureProposal;
  /** Close the review and return to the normal workspace content. */
  onClose: () => void;
  /** Called after apply/reject/undo so the tree and sidebar refresh. */
  onChanged?: () => void;
}

function flattenFilePaths(nodes: FileNode[], out: string[] = []): string[] {
  for (const node of nodes) {
    if (node.is_dir) {
      flattenFilePaths(node.children ?? [], out);
    } else {
      out.push(node.path);
    }
  }
  return out;
}

function basename(path: string): string {
  return path.split("/").pop() ?? path;
}

function depthOf(path: string): number {
  return Math.max(0, path.split("/").length - 2);
}

function sectionOf(operation: StructureOperation): string {
  const full = operation.kind === "create_folder" ? operation.path : operation.from;
  return full.split("/")[0] ?? "";
}

const BTN_GHOST =
  "inline-flex items-center justify-center rounded-lg border border-edge bg-transparent px-4 py-2 text-small font-semibold text-primary transition-colors hover:bg-surface-hover disabled:cursor-not-allowed disabled:opacity-40";
const BTN_PRIMARY =
  "inline-flex items-center justify-center gap-2 rounded-lg bg-action px-4 py-2 text-small font-semibold text-action-text transition-colors hover:bg-action-hover disabled:cursor-not-allowed disabled:opacity-40";

/**
 * Structural preview in the central workspace: the assistant proposal is
 * shown as a folder/move plan (never a write) and only the author's explicit
 * approval applies it through the single-use confirmation token.
 */
export default function StructureReview({
  mundo,
  proposal,
  onClose,
  onChanged,
}: StructureReviewProps) {
  const { t } = useAppLanguage();
  const [phase, setPhase] = useState<Phase>("pending");
  const [applied, setApplied] = useState<StructureApplyResult | null>(null);
  const [errorKind, setErrorKind] = useState<"stale" | "generic" | "undo">(
    "generic",
  );
  const [showAll, setShowAll] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [sectionFiles, setSectionFiles] = useState<string[] | null>(null);

  const folders = useMemo(
    () =>
      proposal.operations.filter(
        (op): op is FolderOp => op.kind === "create_folder",
      ),
    [proposal.operations],
  );
  const moves = useMemo(
    () =>
      proposal.operations.filter((op): op is MoveOp => op.kind === "move"),
    [proposal.operations],
  );
  const section = useMemo(
    () =>
      proposal.operations[0] ? sectionOf(proposal.operations[0]) : "lore",
    [proposal.operations],
  );

  useEffect(() => {
    setPhase("pending");
    setApplied(null);
    setShowAll(false);
    setExpanded(false);
    setSectionFiles(null);
  }, [proposal.proposal_id]);

  useEffect(() => {
    if (!showAll || sectionFiles !== null) return;
    let alive = true;
    getFileTree(mundo, section)
      .then((nodes) => {
        if (alive) setSectionFiles(flattenFilePaths(nodes));
      })
      .catch(() => {
        if (alive) setSectionFiles([]);
      });
    return () => {
      alive = false;
    };
  }, [showAll, sectionFiles, mundo, section]);

  const visibleMoves = expanded ? moves : moves.slice(0, VISIBLE_MOVES);
  const remaining = Math.max(0, moves.length - VISIBLE_MOVES);

  const unchanged = useMemo(() => {
    if (!showAll || !sectionFiles) return [];
    return sectionFiles.filter((rel) => {
      const full = `${section}/${rel}`;
      return !proposal.operations.some((op) => {
        if (op.kind === "create_folder") {
          return full === op.path || full.startsWith(`${op.path}/`);
        }
        return (
          full === op.from ||
          full.startsWith(`${op.from}/`) ||
          full === op.to ||
          full.startsWith(`${op.to}/`)
        );
      });
    });
  }, [showAll, sectionFiles, section, proposal.operations]);

  const approve = useCallback(async () => {
    if (phase === "applying" || phase === "undoing") return;
    setPhase("applying");
    setErrorKind("generic");
    try {
      const confirmation = await requestStructureConfirmation(
        mundo,
        proposal.proposal_id,
      );
      const result = await applyStructureProposal(
        mundo,
        proposal.proposal_id,
        confirmation.token,
      );
      setApplied(result);
      setPhase("applied");
      onChanged?.();
    } catch (err) {
      setErrorKind(
        err instanceof ApiError && err.status === 409 ? "stale" : "generic",
      );
      setPhase("error");
    }
  }, [mundo, proposal.proposal_id, phase, onChanged]);

  const reject = useCallback(async () => {
    try {
      await dismissStructureProposal(mundo, proposal.proposal_id);
    } catch {
      setErrorKind("generic");
      setPhase("error");
      return;
    }
    onChanged?.();
    onClose();
  }, [mundo, proposal.proposal_id, onChanged, onClose]);

  const undo = useCallback(async () => {
    if (!applied || phase === "undoing") return;
    setPhase("undoing");
    try {
      const confirmation = await requestStructureUndoConfirmation(
        mundo,
        applied.applied_id,
      );
      await undoStructureProposal(mundo, applied.applied_id, confirmation.token);
      setPhase("undone");
      onChanged?.();
    } catch {
      setErrorKind("undo");
      setPhase("undoError");
    }
  }, [applied, mundo, phase, onChanged]);

  const busy = phase === "applying" || phase === "undoing";
  const errorText =
    errorKind === "stale"
      ? t("structure.error.stale")
      : errorKind === "undo"
        ? t("structure.error.undo")
        : t("structure.error.generic");
  const showError = phase === "error" || phase === "undoError";

  let footerActions;
  if (phase === "pending") {
    footerActions = (
      <>
        <button
          type="button"
          className={BTN_GHOST}
          onClick={() => void reject()}
          data-testid="structure-reject"
        >
          {t("structure.actions.reject")}
        </button>
        <button
          type="button"
          className={BTN_PRIMARY}
          onClick={() => void approve()}
          data-testid="structure-approve"
        >
          {t("structure.actions.approve")}
        </button>
      </>
    );
  } else if (phase === "applying") {
    footerActions = (
      <>
        <button type="button" className={BTN_GHOST} disabled>
          {t("structure.actions.reject")}
        </button>
        <button type="button" className={BTN_PRIMARY} disabled>
          <span
            className="h-3 w-3 animate-spin rounded-full border-2 border-action-text/30 border-t-action-text"
            aria-hidden="true"
          />
          {t("structure.actions.applying")}
        </button>
      </>
    );
  } else if (phase === "error" || phase === "undoError") {
    footerActions = (
      <>
        <button
          type="button"
          className={BTN_GHOST}
          onClick={() => void reject()}
          data-testid="structure-discard"
        >
          {t("structure.actions.discard")}
        </button>
        {phase === "undoError" && applied ? (
          <button
            type="button"
            className={BTN_PRIMARY}
            onClick={() => void undo()}
            data-testid="structure-undo"
          >
            {t("structure.actions.undo")}
          </button>
        ) : (
          <button type="button" className={BTN_PRIMARY} disabled>
            {t("structure.actions.approve")}
          </button>
        )}
      </>
    );
  } else if (phase === "applied" || phase === "undoing") {
    footerActions = (
      <>
        <button
          type="button"
          className={BTN_GHOST}
          onClick={() => void undo()}
          disabled={busy}
          data-testid="structure-undo"
        >
          {phase === "undoing"
            ? t("structure.actions.undoing")
            : t("structure.actions.undo")}
        </button>
        <button
          type="button"
          className={BTN_PRIMARY}
          onClick={onClose}
          disabled={busy}
          data-testid="structure-done"
        >
          {t("structure.actions.done")}
        </button>
      </>
    );
  } else {
    footerActions = (
      <button
        type="button"
        className={BTN_PRIMARY}
        onClick={onClose}
        data-testid="structure-done"
      >
        {t("structure.actions.done")}
      </button>
    );
  }

  const footHint =
    phase === "applied"
      ? t("structure.applied.body")
      : phase === "undone"
        ? t("structure.undone.body")
        : t("structure.foot.hint");

  const statusPill =
    phase === "applied"
      ? { text: t("structure.status.applied"), cls: "border-status-success/40 bg-status-success/10 text-status-success" }
      : phase === "undone"
        ? { text: t("structure.status.undone"), cls: "border-edge bg-surface text-muted" }
        : showError
          ? { text: t("structure.status.error"), cls: "border-status-error/40 bg-status-error/10 text-status-error" }
          : { text: t("structure.status.pending"), cls: "border-action/35 bg-action/10 text-detail" };

  return (
    <section
      className="mx-auto w-full max-w-[880px] rounded-xl border border-edge bg-surface-raised p-6"
      aria-label={t("structure.kicker")}
      data-testid="structure-review"
    >
      <div className="flex items-start justify-between gap-4">
        <div>
          <div className="inline-flex items-center gap-2 font-heading text-xs font-semibold uppercase tracking-[0.14em] text-detail">
            <Icon name="folder-open" size={14} />
            {t("structure.kicker")}
          </div>
          <p className="mt-3 max-w-[62ch] text-body text-primary">
            “{proposal.rationale}”
          </p>
        </div>
        <span
          className={`inline-flex shrink-0 items-center whitespace-nowrap rounded-full border px-2.5 py-1 text-xs ${statusPill.cls}`}
          data-testid="structure-status"
        >
          {statusPill.text}
        </span>
      </div>

      <div className="mt-4 flex flex-wrap gap-2">
        <span className="inline-flex items-baseline rounded-lg border border-edge bg-surface px-3 py-2 text-small text-primary">
          {t("structure.chip.folders", { count: proposal.counts.create_folders })}
        </span>
        <span className="inline-flex items-baseline rounded-lg border border-edge bg-surface px-3 py-2 text-small text-primary">
          {t("structure.chip.moves", { count: proposal.counts.moves })}
        </span>
        <span className="inline-flex items-baseline rounded-lg border border-edge bg-surface px-3 py-2 text-small text-muted">
          {t("structure.chip.clean")}
        </span>
      </div>

      <hr className="my-4 border-0 border-t border-edge" />

      <div className="flex items-center justify-between gap-3">
        <span className="text-xs font-semibold uppercase tracking-[0.14em] text-muted">
          {phase === "applied"
            ? t("structure.result.appliedTitle")
            : t("structure.result.title")}
        </span>
        <div
          className="inline-flex rounded-lg border border-edge bg-surface p-0.5"
          role="group"
        >
          <button
            type="button"
            aria-pressed={!showAll}
            onClick={() => setShowAll(false)}
            className={`rounded-md px-3 py-1 text-xs ${
              !showAll ? "bg-surface-active font-medium text-primary" : "text-muted"
            }`}
          >
            {t("structure.filter.changes")}
          </button>
          <button
            type="button"
            aria-pressed={showAll}
            onClick={() => setShowAll(true)}
            className={`rounded-md px-3 py-1 text-xs ${
              showAll ? "bg-surface-active font-medium text-primary" : "text-muted"
            }`}
          >
            {t("structure.filter.all")}
          </button>
        </div>
      </div>

      <div
        className="mt-3 overflow-x-auto rounded-xl border border-edge bg-surface py-2"
        role="tree"
        aria-label={t("structure.result.title")}
        data-testid="structure-tree"
      >
        <div className="flex min-h-8 items-center gap-2 px-3">
          <Icon name="folder" size={14} className="text-muted" />
          <span className="text-small text-primary">{section}/</span>
        </div>
        {folders.map((op) => (
          <div
            key={`folder-${op.path}`}
            className="flex min-h-8 items-center gap-2 px-3"
            style={{ paddingLeft: 14 + depthOf(op.path) * 18 }}
            data-testid="structure-row-folder"
          >
            <Icon name="folder" size={14} className="text-action" />
            <span className="text-small font-medium text-primary">
              {basename(op.path)}/
            </span>
            <span className="ml-auto rounded-full border border-action/30 bg-action/10 px-2 py-0.5 text-[10px] uppercase tracking-[0.08em] text-detail">
              {phase === "applied"
                ? t("structure.tree.createdFolder")
                : t("structure.tree.newFolder")}
            </span>
          </div>
        ))}
        {visibleMoves.map((op) => (
          <div
            key={`move-${op.from}-${op.to}`}
            className="flex min-h-8 items-center gap-2 px-3"
            style={{ paddingLeft: 14 + depthOf(op.to) * 18 }}
            data-testid="structure-row-move"
          >
            <Icon name="file" size={14} className="text-muted" />
            <span className="text-small text-primary">{basename(op.to)}</span>
            <span className="ml-auto whitespace-nowrap pl-6 text-xs text-muted">
              <span className="mr-1 text-muted/70" aria-hidden="true">
                ←
              </span>
              {op.from}
            </span>
          </div>
        ))}
        {remaining > 0 && (
          <button
            type="button"
            className="ml-7 mt-1 rounded-md px-2 py-1 text-small text-detail hover:bg-surface-hover"
            onClick={() => setExpanded((value) => !value)}
            aria-expanded={expanded}
            data-testid="structure-more"
          >
            {expanded
              ? t("structure.tree.less")
              : t("structure.tree.more", { count: remaining })}
          </button>
        )}
        {showAll &&
          unchanged.map((rel) => (
            <div
              key={`unchanged-${rel}`}
              className="flex min-h-8 items-center gap-2 px-3 text-muted"
              style={{ paddingLeft: 14 + depthOf(`${section}/${rel}`) * 18 }}
            >
              <Icon name="file" size={14} className="text-muted" />
              <span className="text-small">{basename(rel)}</span>
              <span className="ml-auto pl-6 text-xs italic text-muted">
                {t("structure.tree.unchanged")}
              </span>
            </div>
          ))}
      </div>

      {phase !== "applied" && phase !== "undone" && (
        <div className="mt-4 flex gap-2.5 rounded-lg border border-edge bg-surface px-3 py-2.5 text-small text-muted">
          <span className="mt-0.5 shrink-0 text-detail" aria-hidden="true">
            ⓘ
          </span>
          <span>{t("structure.notice")}</span>
        </div>
      )}

      {phase === "applied" && (
        <div
          className="mt-4 flex gap-2.5 rounded-lg border border-status-success/40 bg-status-success/10 px-3 py-2.5 text-small text-primary"
          data-testid="structure-applied"
        >
          <Icon name="check" size={16} className="mt-0.5 text-status-success" />
          <div>
            <strong className="block font-semibold">
              {t("structure.applied.title")}
            </strong>
            {t("structure.applied.body")}
          </div>
        </div>
      )}

      {phase === "undone" && (
        <div
          className="mt-4 flex gap-2.5 rounded-lg border border-edge bg-surface px-3 py-2.5 text-small text-primary"
          data-testid="structure-undone"
        >
          <Icon name="check" size={16} className="mt-0.5 text-muted" />
          <div>
            <strong className="block font-semibold">
              {t("structure.undone.title")}
            </strong>
            {t("structure.undone.body")}
          </div>
        </div>
      )}

      {showError && (
        <div
          className="mt-4 flex gap-2.5 rounded-lg border border-status-error/45 bg-status-error/10 px-3 py-2.5 text-small text-primary"
          role="alert"
          data-testid="structure-error"
        >
          <Icon name="error" size={16} className="mt-0.5 text-status-error" />
          <div>
            <strong className="block font-semibold">
              {t("structure.error.title")}
            </strong>
            {errorText}
          </div>
        </div>
      )}

      <div className="mt-5 flex items-center justify-between gap-3 border-t border-edge pt-4">
        <span className="text-xs text-muted">{footHint}</span>
        <div className="flex shrink-0 items-center gap-2">{footerActions}</div>
      </div>
    </section>
  );
}

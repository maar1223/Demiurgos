import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useParams, useNavigate, useSearchParams } from "react-router-dom";
import { useWorlds } from "@/hooks/useWorlds";
import { WorldNotFound } from "@/components/organisms/WorldNotFound";
import { useFileTree } from "@/hooks/useFileTree";
import { useFileContent } from "@/hooks/useFileContent";
import { useImageUpload } from "@/hooks/useImages";
import { useAppLanguage } from "@/hooks/useAppLanguage";
import { locateFragment } from "@/lib/fragment";
import { EditorLayout } from "@/components/templates/EditorLayout";
import { FileTree } from "@/components/organisms/FileTree";
import { MarkdownViewer } from "@/components/organisms/MarkdownViewer";
import {
  SectionCards,
  findTreeNode,
  type CreateTarget,
} from "@/components/organisms/SectionCards";
import type { CardAction } from "@/components/organisms/CardMenu";
import { MoveModal } from "@/components/organisms/MoveModal";
import { MoveToSectionDialog } from "@/components/organisms/MoveToSectionDialog";
import { ExportPdfDialog } from "@/components/organisms/ExportPdfDialog";
import { ConfirmDialog } from "@/components/organisms/ConfirmDialog";
import { Toast } from "@/components/atoms/Toast";
import { EntitySearchPanel } from "@/components/organisms/EntitySearchPanel";
import { EntityRelations } from "@/components/organisms/EntityRelations";
import {
  AIAssistantSidebar,
} from "@/components/organisms/AIAssistantSidebar";
import StructureReview from "@/components/organisms/StructureReview";
import type { StructureProposal } from "@/api/structureProposals";
import { PapeleraPanel } from "@/components/organisms/PapeleraPanel";
import { HistoryPanel } from "@/components/organisms/HistoryPanel";
import { TabBar } from "@/components/molecules/TabBar";
import type { SidebarTab } from "@/components/molecules/TabBar";
import { SectionTabs } from "@/components/molecules/SectionTabs";
import { Breadcrumb } from "@/components/molecules/Breadcrumb";
import { StatusBadge } from "@/components/molecules/StatusBadge";
import { EmptyState } from "@/components/organisms/EmptyState";
import { ErrorBanner } from "@/components/organisms/ErrorBanner";
import { Spinner } from "@/components/atoms/Spinner";
import { Icon } from "@/components/atoms/Icon";
import { Button } from "@/components/atoms/Button";
import { ImagePicker } from "@/components/organisms/ImagePicker";
import { ImportImageModal } from "@/components/organisms/ImportImageModal";
import { VALID_SECTIONS, SECTION_LABELS, MOVE_DESTINATION_LABELS } from "@/lib/constants";
import type { MoveDestinationSection, Section } from "@/lib/constants";
import { decodePathSegment, getErrorMessage } from "@/lib/utils";
import { parentPath } from "@/lib/dnd";
import { getCurrentWorld, setCurrentWorld } from "@/lib/currentWorld";
import {
  splitFrontmatter,
  mergeFrontmatter,
  setPortada,
  parseFrontmatterStatus,
} from "@/lib/frontmatter";
import {
  createFileConfirmed,
  deleteFile,
  duplicateFile,
  exportFichaDocx,
  getFileContent,
  moveNode,
  saveFile,
  saveFileConfirmed,
  setFolderCover,
  setStatus,
} from "@/api/wiki";
import { fetchRelationQuality } from "@/api/graph";
import { dismissPendingEdit } from "@/api/assistantEdits";
import { downloadBlob } from "@/lib/downloadBlob";
import type {
  ApiError,
  EditProposal,
  FichaStatus,
  FileNode,
  FileContent,
  SearchResult,
} from "@/api/types";
import { useEditReview } from "@/hooks/useEditReview";
import type { MessageKey } from "@/i18n/messages";

/** P5 — one message per relation-health tag (same copy the importer shows). */
const QUALITY_MESSAGES: Record<string, MessageKey> = {
  "false-orphan": "importer.candidate.quality.false-orphan",
  standalone: "importer.candidate.quality.standalone",
  "non-entity": "importer.candidate.quality.non-entity",
};

// CodeMirror is heavy (~300KB) — load the live diff editor only when the
// preview is actually opened, keeping the initial bundle lean.
const LiveDiffEditor = lazy(() => import("@/components/organisms/LiveDiffEditor"));

// Type-only import of the imperative handle — erased at runtime, so it does
// not pull the lazy chunk into the initial bundle.
import type { LiveDiffEditorHandle } from "@/components/organisms/LiveDiffEditor";

/**
 * Wiki Editor page (`/wiki/:mundo/:section/*path`).
 *
 * States:
 * - 🔴 Invalid section: ErrorBanner with link back
 * - 🟡 Loading world list: Spinner
 * - 🟢 Ready: EditorLayout with FileTree sidebar + MarkdownViewer + Breadcrumb
 *
 * Edit mode: "Editar" switches to a textarea. The toolbar offers
 * [Cancelar] [Vista previa] [Guardar]. "Vista previa" swaps the textarea
 * for a live diff view — original on the left (red, read-only), editable
 * draft on the right (green): you click a line and type directly in the
 * diff, and it recomputes on every keystroke. Wikilinks from the Relaciones
 * panel insert at the caret of the focused diff line through the
 * imperative `insertText` handle (appended at the end when nothing is
 * focused). "Guardar" persists via POST /save and exits edit mode.
 *
 * The YAML frontmatter of wiki fichas is agent-only metadata: it never
 * appears in the editor, the diff, or the viewer. Only the body is
 * displayed/edited; the raw block is re-merged on save so the file on
 * disk stays byte-identical.
 */
export default function WikiEditor() {
  const navigate = useNavigate();
  const { t } = useAppLanguage();
  const { mundo, section, "*": splatPath } = useParams<{
    mundo: string;
    section: string;
    "*"?: string;
  }>();

  // Edit mode state
  const [isEditing, setIsEditing] = useState(false);
  const [editedContent, setEditedContent] = useState<string | null>(null);

  // Split preview state — toggles the LiveDiffEditor merge view
  const [previewOpen, setPreviewOpen] = useState(false);

  // Save state
  const [isSaving, setIsSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saveSuccess, setSaveSuccess] = useState(false);
  const [qualityTags, setQualityTags] = useState<string[]>([]);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [pendingNewFile, setPendingNewFile] = useState<{ path: string } | null>(
    null,
  );

  // Structural proposal review (assistant folder creation / file moves)
  const [structureProposal, setStructureProposal] =
    useState<StructureProposal | null>(null);
  const [structureRefreshKey, setStructureRefreshKey] = useState(0);
  const [editsRefreshKey, setEditsRefreshKey] = useState(0);
  const [pendingEditCount, setPendingEditCount] = useState(0);

  // Textarea ref for wikilink cursor insertion
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  // Live diff imperative handle — wikilink insertion while the preview is open
  const liveDiffRef = useRef<LiveDiffEditorHandle>(null);

  // Image picker modal state — reachable only from the editing toolbar
  const [showPicker, setShowPicker] = useState(false);

  // Import image modal state — reachable from the file bar in view mode
  const [showImportModal, setShowImportModal] = useState(false);

  // Focus mode — hides both side panels for distraction-free editing
  const [focusMode, setFocusMode] = useState(false);

  // Papelera (trash) panel — restore / purge / empty of deleted entries
  const [trashOpen, setTrashOpen] = useState(false);

  // File-bar options dropdown (⋯) for ficha-level actions like delete.
  // Controlled open state + ref for the outside-click/Escape close pattern
  // (mirrors CardMenu). Sits between the status chip and the focus button.
  const [optionsOpen, setOptionsOpen] = useState(false);
  const optionsRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!optionsOpen) return;
    const handleMousedown = (e: MouseEvent) => {
      if (optionsRef.current && !optionsRef.current.contains(e.target as Node)) {
        setOptionsOpen(false);
      }
    };
    const handleKeydown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOptionsOpen(false);
    };
    document.addEventListener("mousedown", handleMousedown);
    document.addEventListener("keydown", handleKeydown);
    return () => {
      document.removeEventListener("mousedown", handleMousedown);
      document.removeEventListener("keydown", handleKeydown);
    };
  }, [optionsOpen]);

  // ── Card action state (⋯ menu flows) ──────────────────────────────────
  // Cards view (browsingDir) is mutually exclusive with edit mode — the
  // editor only renders SectionCards when no file is selected, so none of
  // these flows can ever run against an unsaved draft (S33).
  const [coverTarget, setCoverTarget] = useState<{
    path: string;
    isDir: boolean;
  } | null>(null);
  const [moveSource, setMoveSource] = useState<{
    section: string;
    path: string;
  } | null>(null);
  /** "Mover a sección…" dialog target (cross-section move, no undo). */
  const [moveSectionTarget, setMoveSectionTarget] = useState<{
    section: string;
    path: string;
  } | null>(null);
  /** Transient move feedback — auto-cleared after a short delay. */
  const [toast, setToast] = useState<{
    message: string;
    kind: "success" | "error";
  } | null>(null);
  /** Path of the node that briefly highlights (fade-slide-in) after a move. */
  const [movedPath, setMovedPath] = useState<string | null>(null);
  const [trashTarget, setTrashTarget] = useState<string | null>(null);
  /** "Exportar Ficha a PDF" dialog target — content + basename of the open ficha. */
  const [exportTarget, setExportTarget] = useState<{
    content: string;
    fileName: string;
  } | null>(null);
  const [renamingPath, setRenamingPath] = useState<string | null>(null);
  const [createTarget, setCreateTarget] = useState<CreateTarget | null>(null);
  /** Path of the node whose request is in flight — its menu actions disable (S14). */
  const [busyPath, setBusyPath] = useState<string | null>(null);
  /** Latest action error (ApiError.detail mapped) — shown inline, tree untouched (S34/S36). */
  const [actionError, setActionError] = useState<string | null>(null);

  // Image upload (DropZone in view mode) — uploads + revalidates the gallery
  const { upload, isUploading, uploadError } = useImageUpload(mundo ?? "");

  // Sidebar tab state — persisted in sessionStorage by TabBar
  const [sidebarTab, setSidebarTab] = useState<SidebarTab>(() => {
    if (typeof window === "undefined") return "asistente";
    const stored = sessionStorage.getItem("sidebar-tab");
    if (stored === "asistente" || stored === "contexto") return stored;
    return "asistente";
  });

  /** Assistant response in flight — the shell holds the panel expanded. */
  const [assistantBusy, setAssistantBusy] = useState(false);

  // Decode the path from URL encoding
  const filePath = splatPath ? decodePathSegment(splatPath) : undefined;
  const reviewPath = pendingNewFile?.path ?? filePath;

  // Validate section
  const sectionValid = section && VALID_SECTIONS.includes(section as typeof VALID_SECTIONS[number]);

  // Worlds (for world validation — the Navbar selector is hoisted to AppLayout)
  const { worlds, isLoading: worldsLoading } = useWorlds();

  // World not found (loaded worlds, but this one doesn't exist)
  const worldExists = worlds.some((w) => w.name === mundo);

  // Opening a valid route marks `mundo` as the active world (same-tab
  // localStorage) without navigating back.
  useEffect(() => {
    if (mundo && worldExists && getCurrentWorld() !== mundo) {
      setCurrentWorld(mundo);
    }
  }, [mundo, worldExists]);

  // File tree for the sidebar
  const {
    nodes: treeNodes,
    isLoading: treeLoading,
    error: treeError,
    mutate: retryTree,
  } = useFileTree(mundo, sectionValid ? section : undefined);

  // File content for the markdown viewer
  const {
    file,
    revision,
    isLoading: contentLoading,
    error: contentError,
    mutate: retryContent,
  } = useFileContent(
    mundo,
    sectionValid ? section : undefined,
    filePath,
  );

  const review = useEditReview({
    mundo,
    section: sectionValid ? section : undefined,
    path: reviewPath,
  });

  const handleStructureProposal = useCallback(
    (proposal: StructureProposal) => {
      setStructureProposal(proposal);
      setPreviewOpen(false);
      setSaveError(null);
    },
    [],
  );

  const handleStructureChanged = useCallback(() => {
    setStructureRefreshKey((key) => key + 1);
    void retryTree();
    if (filePath) void retryContent();
  }, [retryTree, retryContent, filePath]);

  useEffect(() => {
    setStructureProposal(null);
  }, [mundo, section]);

  // Content to display/edit — the YAML frontmatter is agent-only metadata
  // and is hidden from every user-facing surface (editor, diff, viewer).
  // `body` is the displayable baseline; the raw `frontmatter` block is kept
  // aside (re-derived only when the file content changes, so it survives
  // edits) and re-merged on save to keep the on-disk file byte-identical.
  const { frontmatter, body } = useMemo(
    () => splitFrontmatter(file?.content ?? ""),
    [file?.content],
  );

  // OKF status shown in the file-bar chip — parsed from the frontmatter of
  // the OPEN file. Files without a `status:` field default to Canon
  // (stable), coherent with OKF fichas. After a mutation the content is
  // revalidated so the chip always reflects the on-disk truth.
  const fichaStatus: FichaStatus = useMemo(
    () => parseFrontmatterStatus(file?.content ?? "") ?? "stable",
    [file?.content],
  );

  // Baseline body — used for change detection and as the diff `original`
  const currentContent = body;

  // S15 — a conflict deep link (`?highlight=<quote>`) lands in EDIT mode on the
  // fragment: the Author clicks a conflict to fix it, not to read it. Applied
  // once per file+quote, so typing never re-selects and cancelling edit mode
  // stays cancelled.
  const [searchParams, setSearchParams] = useSearchParams();
  const highlight = searchParams.get("highlight") ?? "";
  const appliedHighlightRef = useRef<string | null>(null);
  const autoEditRef = useRef<string | null>(null);
  // The quote survives the URL (which is cleaned after applying) so the
  // "select fragment" button can restore the selection after a stray click.
  const [conflictFragment, setConflictFragment] = useState<{
    path: string;
    quote: string;
  } | null>(null);
  const activeFragment =
    conflictFragment && conflictFragment.path === (filePath ?? "")
      ? conflictFragment.quote
      : "";
  const fragmentRange = useMemo(
    () =>
      activeFragment ? locateFragment(editedContent ?? "", activeFragment) : null,
    [activeFragment, editedContent],
  );

  /** Select a range in the textarea and scroll it near the top. */
  const applyRange = useCallback(
    (range: { start: number; end: number }) => {
      const textarea = textareaRef.current;
      if (!textarea) return;
      textarea.focus();
      textarea.setSelectionRange(range.start, range.end);
      const line =
        (editedContent ?? "").slice(0, range.start).split("\n").length - 1;
      const lineHeight =
        Number.parseFloat(window.getComputedStyle(textarea).lineHeight) || 20;
      textarea.scrollTop = Math.max(0, (line - 3) * lineHeight);
    },
    [editedContent],
  );

  useEffect(() => {
    if (!highlight) return;
    const key = `${filePath ?? ""}::${highlight}`;
    setConflictFragment((current) =>
      current && current.path === (filePath ?? "") && current.quote === highlight
        ? current
        : { path: filePath ?? "", quote: highlight },
    );

    if (!isEditing) {
      if (autoEditRef.current === key) return;
      autoEditRef.current = key;
      if (editedContent === null && file) setEditedContent(currentContent);
      setIsEditing(true);
      return;
    }

    if (editedContent === null) return;
    if (appliedHighlightRef.current === key) return;
    const range = locateFragment(editedContent, highlight);
    if (!range) return;
    const frame = window.requestAnimationFrame(() => {
      if (!textareaRef.current) return;
      applyRange(range);
      appliedHighlightRef.current = key;
      // The link did its job: drop the param so a reload or a cancel does not
      // re-trigger it.
      setSearchParams(
        (previous) => {
          const next = new URLSearchParams(previous);
          next.delete("highlight");
          return next;
        },
        { replace: true },
      );
    });
    return () => window.cancelAnimationFrame(frame);
  }, [
    highlight,
    isEditing,
    editedContent,
    filePath,
    file,
    currentContent,
    setSearchParams,
    applyRange,
  ]);

  const baseRevision = revision ?? file?.revision ?? null;

  // Initialise edited content when file path actually changes.
  // MUST use useEffect + useRef, NOT setState during render:
  // React 18 StrictMode double-invokes the component function, and a
  // setState during render would overwrite the user's edits with the
  // original file content. Effect runs AFTER commit, outside StrictMode's
  // double-invocation path.
  const prevFilePathRef = useRef<string | undefined>();
  useEffect(() => {
    if (!filePath || filePath === prevFilePathRef.current || !currentContent) return;
    // An assistant/guided proposal owns side B until the author accepts or
    // rejects it. Navigating to the proposal's own ficha must NOT re-seed
    // `editedContent` with the on-disk file: doing so silently discarded the
    // proposal and opened the Diff with both sides identical.
    const reviewingThisFile =
      review.status === "reviewing" &&
      review.proposal?.target === `${section}/${filePath}`;
    prevFilePathRef.current = filePath;
    if (!reviewingThisFile) setEditedContent(currentContent);
  }, [filePath, currentContent, review.status, review.proposal, section]);

  // Breadcrumb segments
  const breadcrumbSegments = useMemo(() => {
    const segs: string[] = [];
    if (mundo) segs.push(mundo);
    if (section) segs.push(section);
    if (filePath) {
      const parts = filePath.split("/");
      segs.push(...parts);
    }
    return segs;
  }, [mundo, section, filePath]);

  // Breadcrumb click handler: navigate to that directory level
  const handleBreadcrumbClick = useCallback(
    (index: number) => {
      if (!mundo || !section) return;

      if (index === 0) {
        // World chip → world page with the section cards
        navigate(`/wiki/${encodeURIComponent(mundo)}`);
        return;
      }
      if (index === 1) {
        // Section chip → section root (embedded section cards)
        navigate(`/wiki/${encodeURIComponent(mundo)}/${section}`);
        return;
      }

      const pathParts = breadcrumbSegments.slice(2, index + 1);
      const newPath = pathParts.map((s) => encodeURIComponent(s)).join("/");
      navigate(`/wiki/${encodeURIComponent(mundo)}/${section}/${newPath}`);
    },
    [mundo, section, navigate, breadcrumbSegments],
  );

  // File tree node click: navigate to the selected file
  const handleFileSelect = useCallback(
    (path: string) => {
      if (!mundo || !section) return;
      const encodedPath = path.split("/").map((s) => encodeURIComponent(s)).join("/");
      navigate(`/wiki/${encodeURIComponent(mundo)}/${section}/${encodedPath}`);
    },
    [mundo, section, navigate],
  );

  // ── Card ⋯ action flows (T16) ─────────────────────────────────────────
  // All mutation handlers follow the same contract (S34/S36): tree/content
  // state is untouched until the request succeeds (SWR keeps the stale
  // cache on failure); `busyPath` disables the node's actions while its
  // request is in flight (S14) and is cleared in `finally`.

  /** Duplicate a file (S21-S23): POST duplicate → refresh tree. */
  const handleDuplicate = useCallback(
    async (node: FileNode) => {
      if (!mundo || !section) return;
      setBusyPath(node.path);
      setActionError(null);
      try {
        await duplicateFile(mundo, node.path);
        await retryTree();
      } catch (err) {
        const apiErr = err as ApiError;
        setActionError(getErrorMessage(apiErr.status, apiErr.detail));
      } finally {
        setBusyPath(null);
      }
    },
    [mundo, section, retryTree],
  );

  /**
   * Rename commit (S8): rename is a same-parent move via POST move (D6).
   * If the currently open file lives under the renamed path, navigate back
   * to the section root — it no longer exists at the old location.
   */
  const handleRenameCommit = useCallback(
    async (node: FileNode, newName: string) => {
      if (!mundo || !section) return;
      // The tree returns section-relative paths (`node.path` has no `lore/`
      // prefix), but the move endpoint requires mundo-relative paths whose
      // first segment is a valid section. Prepend the active section so the
      // backend can resolve `from`/`to` instead of rejecting them (400).
      const from = section ? `${section}/${node.path}` : node.path;
      const parentDir = from.includes("/")
        ? from.slice(0, from.lastIndexOf("/"))
        : "";
      const to = parentDir ? `${parentDir}/${newName}` : newName;
      setBusyPath(from);
      setActionError(null);
      try {
        await moveNode(mundo, from, to);
        await retryTree();
        if (
          filePath &&
          (filePath === from || filePath.startsWith(from + "/"))
        ) {
          navigate(`/wiki/${encodeURIComponent(mundo)}/${section}`);
        }
      } catch (err) {
        const apiErr = err as ApiError;
        setActionError(getErrorMessage(apiErr.status, apiErr.detail));
      } finally {
        setBusyPath(null);
        setRenamingPath(null);
      }
    },
    [mundo, section, filePath, navigate, retryTree],
  );

  /**
   * Move confirm (S9): POST move with the mundo-relative destination.
   * `destPath` is a destination DIRECTORY (section root or section/folder,
   * as MoveModal emits) — the source basename is appended so the backend
   * receives the final target path (e.g. `lore/ciudades/Cultura.md`).
   * Moving to the folder the node already lives in is a no-op.
   */
  const handleMoveConfirm = useCallback(
    async (destPath: string) => {
      if (!mundo || !section || !moveSource) return;
      const from = `${moveSource.section}/${moveSource.path}`;
      const movedPath = moveSource.path;
      const name = moveSource.path.split("/").pop() ?? "";
      const to = `${destPath}/${name}`;
      if (to === from) {
        setMoveSource(null);
        setToast({
          message: t("wikiEditor.moveSameFolder"),
          kind: "success",
        });
        return;
      }
      setMoveSource(null);
      setBusyPath(movedPath);
      setActionError(null);
      try {
        await moveNode(mundo, from, to);
        await retryTree();
        if (
          filePath &&
          (filePath === movedPath || filePath.startsWith(movedPath + "/"))
        ) {
          navigate(`/wiki/${encodeURIComponent(mundo)}/${section}`);
        }
      } catch (err) {
        const apiErr = err as ApiError;
        setActionError(getErrorMessage(apiErr.status, apiErr.detail));
      } finally {
        setBusyPath(null);
      }
    },
    [mundo, section, moveSource, filePath, navigate, retryTree],
  );

  /**
   * Drag & drop move (tree + cards, same section): from/to are
   * section-relative paths; the world-relative form is `${section}/{path}`.
   * The destination is a FULL path (folder + name) — the move endpoint
   * treats `to` as the target location and rejects existing destinations.
   * On success: tree refresh, success toast, brief highlight of the node in
   * its new position, and the open-file navigation guard.
   */
  const handleDropMove = useCallback(
    async (from: string, to: string) => {
      if (!mundo || !section) return;
      setBusyPath(from);
      setActionError(null);
      try {
        await moveNode(mundo, `${section}/${from}`, `${section}/${to}`);
        await retryTree();
        const parent = parentPath(to);
        const targetLabel = parent
          ? `${parent}/`
          : `${t(SECTION_LABELS[section as Section])}/`;
        setToast({ message: t("wikiEditor.movedTo", { target: targetLabel }), kind: "success" });
        setMovedPath(to);
        if (
          filePath &&
          (filePath === from || filePath.startsWith(from + "/"))
        ) {
          navigate(`/wiki/${encodeURIComponent(mundo)}/${section}`);
        }
      } catch (err) {
        const apiErr = err as ApiError;
        const message = getErrorMessage(apiErr.status, apiErr.detail);
        setActionError(message);
        setToast({ message, kind: "error" });
      } finally {
        setBusyPath(null);
      }
    },
    [mundo, section, filePath, navigate, retryTree],
  );

  /**
   * Cross-section move confirm (⋯ menu "Mover a sección…"): the relative
   * path is preserved inside the destination section. Irreversible — the
   * dialog warns before this handler can run.
   */
  const handleMoveToSectionConfirm = useCallback(
    async (destSection: MoveDestinationSection) => {
      if (!mundo || !section || !moveSectionTarget) return;
      const { path } = moveSectionTarget;
      setMoveSectionTarget(null);
      setBusyPath(path);
      setActionError(null);
      try {
        await moveNode(mundo, `${section}/${path}`, `${destSection}/${path}`);
        await retryTree();
        setToast({
          message: t("wikiEditor.movedTo", {
            target: `${t(MOVE_DESTINATION_LABELS[destSection])}/`,
          }),
          kind: "success",
        });
        if (filePath && (filePath === path || filePath.startsWith(path + "/"))) {
          navigate(`/wiki/${encodeURIComponent(mundo)}/${section}`);
        }
      } catch (err) {
        const apiErr = err as ApiError;
        const message = getErrorMessage(apiErr.status, apiErr.detail);
        setActionError(message);
        setToast({ message, kind: "error" });
      } finally {
        setBusyPath(null);
      }
    },
    [mundo, section, moveSectionTarget, filePath, navigate, retryTree],
  );

  /** Delete confirm (S12): DELETE moves the node to the trash → refresh tree. */
  const handleTrashConfirm = useCallback(
    async () => {
      if (!mundo || !section || !trashTarget) return;
      const target = trashTarget;
      setBusyPath(target);
      setActionError(null);
      try {
        await deleteFile(mundo, section, target);
        setTrashTarget(null);
        await retryTree();
        if (
          filePath &&
          (filePath === target || filePath.startsWith(target + "/"))
        ) {
          // Item 10: land on the folder that contained the deleted node —
          // same parentDir pattern as handleRenameCommit — instead of the
          // section root. Empty parentDir falls back to the section root.
          const parentDir = target.includes("/")
            ? target.slice(0, target.lastIndexOf("/"))
            : "";
          const encodedParent = parentDir
            ? parentDir
                .split("/")
                .map((s) => encodeURIComponent(s))
                .join("/")
            : "";
          navigate(
            encodedParent
              ? `/wiki/${encodeURIComponent(mundo)}/${section}/${encodedParent}`
              : `/wiki/${encodeURIComponent(mundo)}/${section}`,
          );
        }
      } catch (err) {
        const apiErr = err as ApiError;
        setActionError(getErrorMessage(apiErr.status, apiErr.detail));
      } finally {
        setBusyPath(null);
      }
    },
    [mundo, section, trashTarget, filePath, navigate, retryTree],
  );

  /**
   * New file / new subfolder commit (S10, D7): reuse the existing
   * create_file endpoint; a subfolder is materialized by its invisible
   * `_README.md` placeholder (create_file writes text, so an empty folder
   * would fail; `_`-prefixed files stay invisible to tree/graph).
   * `createTarget.path` is the directory being browsed — empty at the
   * section root, so the target path is built without a prefix there.
   */
  const handleCreateCommit = useCallback(
    async (name: string) => {
      if (!mundo || !section || !createTarget) return;
      const dirPath = createTarget.path;
      const base = dirPath ? `${dirPath}/` : "";
      const targetPath =
        createTarget.kind === "subfolder"
          ? `${base}${name}/_README.md`
          : `${base}${name}`;
      setActionError(null);
      setCreateTarget(null);
      setPendingNewFile({ path: targetPath });
      setEditedContent("");
      setPreviewOpen(false);
      setIsEditing(true);
    },
    [createTarget, mundo, section],
  );

  /**
   * Folder cover: write the explicit `.portada` path, or pass `null` to
   * remove the cover entirely (the folder shows only its icon). Then
   * refresh the tree so the card reflects the change.
   */
  const handleFolderCover = useCallback(
    async (folderPath: string, portada: string | null) => {
      if (!mundo || !section) return;
      setBusyPath(folderPath);
      setActionError(null);
      try {
        await setFolderCover(mundo, `${section}/${folderPath}`, portada);
        await retryTree();
      } catch (err) {
        const apiErr = err as ApiError;
        setActionError(getErrorMessage(apiErr.status, apiErr.detail));
      } finally {
        setBusyPath(null);
      }
    },
    [mundo, section, retryTree],
  );

  /**
   * Set cover (S32): getFileContent (raw) → setPortada (line-preserving
   * frontmatter edit) → saveFile → refresh the tree so the card shows the
   * new cover. Cards view is mutually exclusive with edit mode (S33), so
   * there is never an unsaved draft in play here. For folders the cover is
   * the explicit `.portada` marker (handleFolderCover) instead of frontmatter.
   */
  const handleCoverSelect = useCallback(
    async (mediaPath: string) => {
      if (!mundo || !section || !coverTarget) return;
      const target = coverTarget;
      setCoverTarget(null);
      if (target.isDir) {
        await handleFolderCover(target.path, mediaPath);
        return;
      }
      setBusyPath(target.path);
      setActionError(null);
      try {
        const file = await getFileContent(mundo, section, target.path);
        const updated = setPortada(file.content, mediaPath);
        await saveFile(mundo, section, target.path, updated);
        await retryTree();
      } catch (err) {
        const apiErr = err as ApiError;
        setActionError(getErrorMessage(apiErr.status, apiErr.detail));
      } finally {
        setBusyPath(null);
      }
    },
    [mundo, section, coverTarget, retryTree, handleFolderCover],
  );

  /** Route a CardMenu action (S7) to its flow. */
  const handleCardAction = useCallback(
    (action: CardAction, node: FileNode) => {
      // Fresh error context for every action; the tree stays untouched.
      setActionError(null);
      switch (action) {
        case "open":
          handleFileSelect(node.path);
          break;
        case "set-cover":
          setCoverTarget({ path: node.path, isDir: node.is_dir });
          break;
        case "clear-cover":
          void handleFolderCover(node.path, null);
          break;
        case "rename":
          setRenamingPath(node.path);
          break;
        case "move":
          setMoveSource({ section: section!, path: node.path });
          break;
        case "move-section":
          setMoveSectionTarget({ section: section!, path: node.path });
          break;
        case "duplicate":
          void handleDuplicate(node);
          break;
        case "trash":
          setTrashTarget(node.path);
          break;
      }
    },
    [handleFileSelect, handleDuplicate, handleFolderCover, section],
  );

  // Resolve the current path against the tree. Directories are browsable —
  // the central area shows their contents as embedded section cards.
  const selectedNode = useMemo(
    () => (filePath ? findTreeNode(treeNodes, filePath) : undefined),
    [filePath, treeNodes],
  );

  // Browsing a directory (or the section root) renders visual cards in the
  // central area instead of the markdown viewer. Files are the only
  // editable/rendered entities — directories have no content of their own.
  const browsingDir = !pendingNewFile && (!filePath || selectedNode?.is_dir === true);
  const browsingNodes = selectedNode?.is_dir ? (selectedNode.children ?? []) : treeNodes;

  // Section tab click: navigate to the section root (resets file path).
  // The tree/content SWR keys include `section`, so both re-fetch on change.
  const handleSectionSelect = useCallback(
    (nextSection: string) => {
      if (!mundo) return;
      navigate(`/wiki/${encodeURIComponent(mundo)}/${nextSection}`);
    },
    [mundo, navigate],
  );

  /**
   * Auto-purge feedback from the trash panel — the lazy 30-day TTL purge
   * result (GET /papelera) surfaces as a toast, mirroring the move-success
   * pattern. Stable so the panel's fetch effect is not re-triggered.
   */
  const handleTtlPurged = useCallback(
    (count: number) => {
      setToast({
        message: t("wikiEditor.autoPurged", { count }),
        kind: "success",
      });
    },
    [t],
  );

  // Auto-clear the "Guardado ✓" feedback after a short delay
  useEffect(() => {
    if (!saveSuccess) return;
    const t = setTimeout(() => setSaveSuccess(false), 2500);
    return () => clearTimeout(t);
  }, [saveSuccess]);

  // Auto-clear the move toast after a short delay
  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(null), 2500);
    return () => clearTimeout(t);
  }, [toast]);

  // Auto-clear the post-move highlight once the entrance animation plays
  useEffect(() => {
    if (!movedPath) return;
    const t = setTimeout(() => setMovedPath(null), 600);
    return () => clearTimeout(t);
  }, [movedPath]);

  const startReview = useCallback(
    (proposal: EditProposal) => {
      review.startReview(proposal);
      setPreviewOpen(true);
    },
    [review],
  );

  // Manual drafts and new files enter the same review surface before any write.
  const handleSave = useCallback(() => {
    if (!mundo || !section || (!filePath && !pendingNewFile) || editedContent === null) {
      return;
    }
    const target = pendingNewFile?.path ?? filePath!;
    const proposedContent = pendingNewFile
      ? editedContent
      : mergeFrontmatter(frontmatter, editedContent);
    startReview({
      proposal_id: `manual-${Date.now()}`,
      target: `${section}/${target}`,
      base_revision: pendingNewFile ? "" : baseRevision ?? "",
      proposed_content: proposedContent,
      proposed_digest: "",
      rationale: pendingNewFile
        ? t("wiki.review.rationale.new")
        : t("wiki.review.rationale.manual"),
      is_new_file: pendingNewFile !== null,
    });
    setSaveError(null);
  }, [baseRevision, editedContent, filePath, frontmatter, mundo, pendingNewFile, section, startReview, t]);

  const handleReviewContentChange = useCallback(
    (nextContent: string) => {
      setEditedContent(nextContent);
      if (review.status === "reviewing") {
        review.updateProposal((proposal) => ({
          ...proposal,
          proposed_content: pendingNewFile
            ? nextContent
            : mergeFrontmatter(frontmatter, nextContent),
        }));
      }
    },
    [frontmatter, pendingNewFile, review.status, review.updateProposal],
  );

  /**
   * ONE review path for both assistant outcomes: a brand-new ficha and an edit
   * of an existing one. The target comes from the proposal (server-owned), so
   * the flow is not tied to the section the author happens to be looking at.
   *
   * - New file: navigate to the TARGET SECTION root (the file does not exist
   *   yet, so opening it would 404) and review there; the accept step lands on
   *   the created ficha.
   * - Edit: navigate to the target file (it exists) and open its diff.
   */
  const handleGuidedReview = useCallback(async (proposal: EditProposal) => {
    if (!mundo) return;
    const [targetSection, ...rest] = proposal.target.split("/");
    const targetPath = rest.join("/");
    if (!targetSection || !targetPath) {
      setSaveError(t("wiki.error.guidedOutsideSection"));
      return;
    }
    setSaveError(null);
    const encodedMundo = encodeURIComponent(mundo);
    const encodedSection = encodeURIComponent(targetSection);
    const encodedPath = rest.map((segment) => encodeURIComponent(segment)).join("/");
    if (proposal.is_new_file) {
      // The file does not exist yet: browse its section, never its path.
      if (section !== targetSection) {
        navigate(`/wiki/${encodedMundo}/${encodedSection}`);
      }
    } else if (section !== targetSection || filePath !== targetPath) {
      navigate(`/wiki/${encodedMundo}/${encodedSection}/${encodedPath}`);
    }
    setPendingNewFile(proposal.is_new_file ? { path: targetPath } : null);
    // Agent-owned frontmatter is hidden from the editor: an existing ficha's
    // proposal carries the current frontmatter (server-merged) plus the new
    // body, so only the body is shown/edited in the Diff. The stored proposal
    // keeps the full content, so accepting persists the original frontmatter.
    setEditedContent(
      proposal.is_new_file
        ? proposal.proposed_content
        : splitFrontmatter(proposal.proposed_content).body,
    );
    setIsEditing(true);
    setPreviewOpen(true);
    review.startReview(proposal);
  }, [filePath, mundo, navigate, review, section, t]);

  const handleRejectReview = useCallback(() => {
    const proposalId = review.proposal?.proposal_id;
    review.reject();
    setPendingNewFile(null);
    setEditedContent(null);
    setPreviewOpen(false);
    setIsEditing(false);
    setSaveError(null);
    // A rejected proposal must not stay in the pending inbox.
    if (mundo && proposalId) {
      void dismissPendingEdit(mundo, proposalId).catch(() => {
        /* fail-open: the review already closed */
      });
      setEditsRefreshKey((key) => key + 1);
    }
  }, [mundo, review]);

  const handleAcceptReview = useCallback(async () => {
    if (!mundo || !review.proposal || !reviewPath) return;
    const proposal = review.proposal;
    // The proposal owns the destination; the current route may be another
    // section entirely (guided creations target the flow's own section).
    const [targetSection, ...targetRest] = proposal.target.split("/");
    const targetPath = targetRest.join("/");
    if (!targetSection || !targetPath) {
      setSaveError(t("wiki.error.guidedOutsideSection"));
      return;
    }
    const kind = proposal.is_new_file ? "new" : "edit";
    setIsSaving(true);
    setSaveError(null);
    setSaveSuccess(false);
    setQualityTags([]);
    try {
      const confirmation = await review.requestConfirmation(proposal.proposal_id, kind);
      const request = {
        content: proposal.proposed_content,
        base_revision: proposal.base_revision || undefined,
        proposed_digest: confirmation.proposed_digest,
        edit_id: proposal.proposal_id,
        token: confirmation.token,
      };
      if (proposal.is_new_file) {
        await createFileConfirmed(mundo, targetSection, targetPath, request);
        await retryTree();
      } else {
        await saveFileConfirmed(mundo, targetSection, targetPath, request);
        await retryContent();
      }
      try {
        const report = await fetchRelationQuality(mundo, reviewPath);
        setQualityTags(report.tags);
      } catch {
        setQualityTags([]);
      }
      review.reset();
      // The approved proposal is no longer pending: drop it from the inbox.
      void dismissPendingEdit(mundo, proposal.proposal_id).catch(() => {
        /* fail-open: the write already succeeded */
      });
      setEditsRefreshKey((key) => key + 1);
      setPendingNewFile(null);
      setPreviewOpen(false);
      setIsEditing(false);
      setEditedContent(null);
      setSaveSuccess(true);
      // Land on the file the author just approved, new or edited — the same
      // destination the file tree uses.
      navigate(
        `/wiki/${encodeURIComponent(mundo)}/${encodeURIComponent(targetSection)}/${targetRest
          .map((segment) => encodeURIComponent(segment))
          .join("/")}`,
      );
    } catch (error) {
      const apiError = error as ApiError;
      if (apiError.status === 409) {
        const refreshed = await retryContent();
        const refreshedFile = refreshed as FileContent | undefined;
        const nextBody = refreshedFile?.content !== undefined
          ? splitFrontmatter(refreshedFile.content).body
          : currentContent;
        review.reset();
        setEditedContent(nextBody);
        setPreviewOpen(false);
        setIsEditing(true);
        setSaveError(t("wiki.error.staleReview"));
      } else {
        review.reset();
        setPreviewOpen(false);
        setIsEditing(true);
        setSaveError(getErrorMessage(apiError.status, apiError.detail));
      }
    } finally {
      setIsSaving(false);
    }
  }, [currentContent, mundo, navigate, retryContent, retryTree, review, reviewPath, t]);

  /**
   * Set OKF status (Borrador/Canon): a dedicated POST rewrites ONLY the
   * frontmatter — instant and independent of the save gate. The content is
   * revalidated on success so the chip reflects the on-disk truth (same
   * contract as the card flows: state untouched until the request succeeds).
   */
  const handleStatusChange = useCallback(
    async (next: FichaStatus) => {
      if (!mundo || !section || !filePath) return;
      await setStatus(mundo, section, filePath, next);
      await retryContent();
    },
    [mundo, section, filePath, retryContent],
  );

  /**
   * "Exportar Ficha a DOCX" (⋯ menu): fetch the open ficha through the DOCX
   * export endpoint and download the returned blob. The filename mirrors the
   * backend (`{basename}.docx` — the .md extension is swapped for .docx).
   * Unresolvable images are substituted server-side with the
   * `[imagen no disponible]` placeholder — no client-side logic needed.
   * Failures surface as an error toast (no file is downloaded).
   */
  const handleExportFichaDocx = useCallback(async () => {
    if (!mundo || !section || !filePath || !file) return;
    try {
      // The export endpoint expects a mundo-relative path whose first segment
      // is a valid section (e.g. `lore/capitulos/cap1.md`), but `filePath` is
      // section-relative. Prepend the active section so the backend can
      // resolve it instead of returning 400 "Ruta de ficha inválida".
      const blob = await exportFichaDocx(mundo, `${section}/${filePath}`);
      const basename = filePath.split("/").pop() ?? "ficha";
      downloadBlob(blob, `${basename.replace(/\.md$/i, "")}.docx`);
    } catch (err) {
      const apiError = err as ApiError;
      setToast({
        message: getErrorMessage(apiError.status, apiError.detail),
        kind: "error",
      });
    }
  }, [mundo, section, filePath, file]);

  // Toggle edit mode — exiting resets preview and transient state
  const handleToggleEdit = useCallback(() => {
    if (isEditing) {
      if (pendingNewFile) {
        handleRejectReview();
        return;
      }
      // Exiting edit mode — reset edited content to original body
      if (file) {
        setEditedContent(currentContent);
      }
      setPreviewOpen(false);
      setSaveError(null);
      setSaveSuccess(false);
    } else {
      // Entering edit mode — initialise content if needed
      if (editedContent === null && file) {
        setEditedContent(currentContent);
      }
    }
    setIsEditing((prev) => !prev);
  }, [currentContent, editedContent, file, handleRejectReview, isEditing, pendingNewFile]);

  // Insert a portable wikilink `[[<stem>|<Title>]]` at the cursor position.
  // The target is the destination file stem (Obsidian resolves by filename)
  // and the label is the visible entity name. While the preview is open the
  // live diff's side B is the writing surface — the imperative handle
  // splices the wikilink into the focused diff line (or appends at the end).
  // Otherwise insert into the textarea at its preserved caret. Read mode has
  // no writing surface, so the call is a no-op there.
  const handleInsertWikilink = useCallback(
    (result: SearchResult) => {
      const stem =
        result.path.split("/").pop()?.replace(/\.md$/i, "") ?? "";
      const target = stem || result.name;
      const label = result.name || target;
      const wikilink = label
        ? `[[${target}|${label}]]`
        : `[[${target}]]`;
      if (previewOpen) {
        liveDiffRef.current?.insertText(wikilink);
        return;
      }
      const ta = textareaRef.current;
      if (!ta) return;

      const start = ta.selectionStart;
      const end = ta.selectionEnd;
      const current = editedContent ?? "";

      const newContent =
        current.slice(0, start) + wikilink + current.slice(end);
      setEditedContent(newContent);

      // Restore cursor after the inserted wikilink
      requestAnimationFrame(() => {
        ta.focus();
        ta.selectionStart = ta.selectionEnd = start + wikilink.length;
      });
    },
    [editedContent, previewOpen],
  );

  // Insert an image markdown at the cursor position. Mirrors the wikilink
  // flow: while the preview is open the live diff is the writing surface
  // (imperative insertText), otherwise splice into the textarea caret.
  const insertMarkdown = useCallback(
    (path: string) => {
      const name = path.split("/").pop()?.split(".")[0] ?? "image";
      const md = `![${name}](${path})`;
      if (previewOpen) {
        liveDiffRef.current?.insertText(md);
        return;
      }
      const ta = textareaRef.current;
      if (!ta) return;

      const start = ta.selectionStart;
      const end = ta.selectionEnd;
      const current = editedContent ?? "";

      const newContent =
        current.slice(0, start) + md + current.slice(end);
      setEditedContent(newContent);

      // Restore cursor after the inserted markdown
      requestAnimationFrame(() => {
        ta.focus();
        ta.selectionStart = ta.selectionEnd = start + md.length;
      });
    },
    [editedContent, previewOpen],
  );

  // Handle file drop in view mode — upload and append markdown at the end
  const handleFileDrop = useCallback(
    async (file: File) => {
      if (!mundo) return;
      try {
        const result = await upload(file);
        const md = `![${result.path.split("/").pop()!.split(".")[0]}](${result.path})`;
        setEditedContent((prev) => (prev ?? "") + "\n" + md + "\n");
      } catch (err) {
        // Upload error — surfaced by the uploadError banner
        console.error("Upload failed:", err);
      }
    },
    [mundo, upload],
  );

  const hasChanges =
    editedContent !== null && editedContent !== currentContent;

  // Right panel content — always visible
  const rightPanelContent = (
    <div className="flex h-full flex-col">
      <TabBar
        onTabChange={setSidebarTab}
        assistantBadgeCount={pendingEditCount}
      />
      {sidebarTab === "asistente" ? (
        <AIAssistantSidebar
          mundo={mundo!}
          section={section}
          filePath={filePath}
          onEditProposal={handleGuidedReview}
          onGuidedReview={handleGuidedReview}
          onStructureProposal={handleStructureProposal}
          structureRefreshKey={structureRefreshKey}
          editsRefreshKey={editsRefreshKey}
          onPendingEditsCount={setPendingEditCount}
          onBusyChange={setAssistantBusy}
        />
      ) : (
        <div className="flex min-h-0 flex-1 flex-col">
          <EntityRelations
            mundo={mundo!}
            entityPath={filePath ? `${section}/${filePath}` : undefined}
            refreshKey={revision ?? file?.revision ?? undefined}
          />
          <div className="flex min-h-0 flex-1 flex-col border-t border-edge">
            <EntitySearchPanel
              mundo={mundo!}
              onInsert={handleInsertWikilink}
              insertEnabled={isEditing}
            />
          </div>
        </div>
      )}
    </div>
  );

  // Editor textarea — used standalone; the preview replaces it with the
  // live diff (side B of the diff is the writing surface while open)
  const editorTextarea = (
    <textarea
      ref={textareaRef}
      value={editedContent ?? ""}
      onChange={(e) => setEditedContent(e.target.value)}
      className="min-h-[400px] w-full resize-y rounded-lg border border-edge bg-surface-raised px-4 py-3 font-mono text-body text-primary placeholder:text-muted focus:border-action focus:outline-none focus:ring-1 focus:ring-action/50"
      aria-label={t("wikiEditor.contentEditorAria")}
      spellCheck={false}
    />
  );

  // --- Render states ---

  // Invalid section
  if (section && !sectionValid) {
    return (
      <EditorLayout
        sidebar={null}
      >
        <div className="flex flex-col items-center justify-center gap-4 py-24">
          <div className="flex h-16 w-16 items-center justify-center rounded-full bg-surface-raised text-status-error">
            <Icon name="error" size={32} />
          </div>
          <h2 className="font-heading text-h3 text-primary">
            {t("wikiEditor.invalidSection")}
          </h2>
          <p className="text-body text-muted">
            {t("wikiEditor.validSections")}{" "}
            {VALID_SECTIONS.map((s) => `"${s}"`).join(", ")}
          </p>
          <Button variant="secondary" onClick={() => navigate("/wiki")}>
            <Icon name="chevron-left" size={16} />
            {t("common.backHome")}
          </Button>
        </div>
      </EditorLayout>
    );
  }

  // Loading world list
  if (worldsLoading) {
    return (
      <EditorLayout
        sidebar={null}
      >
        <div className="flex items-center justify-center py-24">
          <Spinner size="lg" />
        </div>
      </EditorLayout>
    );
  }

  // Has issues that prevent rendering
  if (!mundo || !section) {
    return (
      <EditorLayout
        sidebar={null}
      >
        <EmptyState
          icon="error"
          message={t("wikiEditor.missingParams")}
          actionLabel={t("wikiEditor.goHome")}
          onAction={() => navigate("/wiki")}
        />
      </EditorLayout>
    );
  }

  if (!worldExists) {
    return (
      <EditorLayout
        sidebar={null}
      >
        <WorldNotFound mundo={mundo} />
      </EditorLayout>
    );
  }

  // Ready state
  return (
    <EditorLayout
      sidebar={
        <div className="flex h-full min-h-0 flex-col">
          <SectionTabs
            activeSection={section}
            onSelect={handleSectionSelect}
          />
          <div className="min-h-0 flex-1 overflow-y-auto pb-2">
            <FileTree
              key={section}
              nodes={treeNodes}
              selectedPath={filePath}
              onSelect={handleFileSelect}
              isLoading={treeLoading}
              error={treeError}
              onRetry={retryTree}
              onMove={handleDropMove}
              movedPath={movedPath}
            />
          </div>
        </div>
      }
      rightPanel={rightPanelContent}
      assistantPanel={sidebarTab === "asistente"}
      assistantBusy={assistantBusy}
      focusMode={focusMode}
    >
      <h1 className="sr-only">
        {t("wikiEditor.heading", {
          section: t(SECTION_LABELS[section as Section]),
        })}
      </h1>
      {/* Unified file bar — always visible so navigation never disappears:
          file name + badges (left), breadcrumb chips (middle), actions (right) */}
      <div className="sticky top-0 z-10 mb-4 flex flex-wrap items-center gap-x-4 gap-y-2 rounded-lg border border-edge bg-surface-raised px-4 py-2">
        {activeFragment ? (
          <button
            type="button"
            data-testid="back-to-conflicts"
            onClick={() =>
              navigate(
                `/taller-mundo/${encodeURIComponent(mundo ?? "")}/relaciones-canon/conflictos`,
              )
            }
            className="flex shrink-0 items-center gap-1 rounded-md border border-edge bg-surface px-3 py-1.5 text-small font-medium text-primary transition-colors hover:border-action hover:text-action"
          >
            <Icon name="chevron-left" size={16} />
            {t("wikiEditor.backToConflicts")}
          </button>
        ) : null}
        {pendingNewFile ? (
          <span className="min-w-0 max-w-[16rem] shrink-0 truncate text-small text-muted">
            {pendingNewFile.path}
            <span className="ml-2 rounded bg-action/10 px-2 py-0.5 text-xs text-action">
              {t("wiki.badge.newFileReview")}
            </span>
          </span>
        ) : filePath && file ? (
          <span className="min-w-0 max-w-[16rem] shrink-0 truncate text-small text-muted">
            {file.name}
            {isEditing && !activeFragment && (
              <span className="ml-2 rounded bg-action/10 px-2 py-0.5 text-xs text-action">
                {t("wikiEditor.editing")}
              </span>
            )}
            {saveSuccess && (
              <span className="ml-2 rounded bg-status-success/10 px-2 py-0.5 text-xs text-status-success">
                {t("wikiEditor.saved")}
              </span>
            )}
          </span>
        ) : null}

        {/* Breadcrumb chips — flexible middle: takes the leftover width so its
            internal collapse measurement gets a real constrained width. The
            min width keeps it readable: when the bar runs out of room it wraps
            the actions to a new row instead of stacking the chips vertically. */}
        <div className="flex min-w-[10rem] flex-1 items-center">
          <Breadcrumb
            segments={breadcrumbSegments}
            onSegmentClick={handleBreadcrumbClick}
          />
        </div>

        {/* Actions — creation buttons (browsing only) + focus toggle, rest only with a file selected */}
        <div className="ml-auto flex shrink-0 items-center gap-2">
          {/* Creation lives in the file bar, NOT in the card ⋯ menu: a card
              menu suggests "create inside this card", which is not how the
              directory scope works. Visible only while browsing (no open
              file); the target is the directory being viewed — the section
              root when no directory is open. */}
          {browsingDir && (
            <>
              <Button
                variant="ghost"
                size="sm"
                onClick={() =>
                  setCreateTarget({
                    path: selectedNode?.is_dir ? filePath! : "",
                    kind: "file",
                  })
                }
              >
                <Icon name="file" size={14} />
                {t("wikiEditor.newFile")}
              </Button>
              <Button
                variant="ghost"
                size="sm"
                onClick={() =>
                  setCreateTarget({
                    path: selectedNode?.is_dir ? filePath! : "",
                    kind: "subfolder",
                  })
                }
              >
                <Icon name="folder" size={14} />
                {t("wikiEditor.newFolder")}
              </Button>
              {/* Papelera — restore / purge / empty of deleted entries.
                  Trash management is world-scoped; visible only in the
                  cards view (browsing). The open-ficha bar swaps it for
                  'Eliminar Ficha' — the two are mutually exclusive. */}
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setTrashOpen(true)}
              >
                <Icon name="trash" size={14} />
                {t("trash.title")}
              </Button>
            </>
          )}
          {/* Status chip — file-only: it describes the open ficha's
              frontmatter, so it never renders on cards/browsing screens.
              Sits before the focus button in the right zone. */}
          {!browsingDir && filePath && file && (
            <StatusBadge
              status={fichaStatus}
              onStatusChange={handleStatusChange}
            />
          )}
          {isEditing && activeFragment ? (
            <button
              type="button"
              data-testid="select-conflict-fragment"
              aria-label={t("wikiEditor.selectFragment")}
              title={t("wikiEditor.selectFragmentHint")}
              disabled={fragmentRange === null}
              onClick={() => fragmentRange && applyRange(fragmentRange)}
              className="flex h-8 shrink-0 items-center gap-1.5 rounded-md border border-action/40 bg-action/10 px-2 text-small font-medium text-action transition-colors hover:bg-action/20 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <Icon name="search" size={14} />
              <span>{t("wikiEditor.selectFragmentShort")}</span>
            </button>
          ) : null}
          {/* File-bar options dropdown (⋯) — ficha-level actions. Sits right
              after the status chip and before the focus button so
              Edit/Import actions stay at the far right of the bar (the
              Author's first intent on an open ficha is to edit, not to
              delete). Visible only when a ficha is open and the editor
              is NOT in edit mode. */}
          {!browsingDir && filePath && file && !isEditing && (
            <div ref={optionsRef} className="relative inline-block">
              <button
                type="button"
                aria-label={t("wikiEditor.optionsAria")}
                aria-haspopup="menu"
                aria-expanded={optionsOpen}
                onClick={() => setOptionsOpen((o) => !o)}
                className="flex h-8 w-8 items-center justify-center rounded-md border border-edge bg-surface text-muted transition-colors hover:border-action/40 hover:text-primary"
              >
                <Icon name="dots" size={14} />
              </button>
              {optionsOpen && (
                <div
                  role="menu"
                  aria-label={t("wikiEditor.optionsAria")}
                  className="absolute top-full right-0 z-20 min-w-48 overflow-hidden rounded-lg border border-edge bg-surface-raised shadow-xl"
                >
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setExportTarget({
                        content: file?.content ?? "",
                        fileName: filePath.split("/").pop() ?? "",
                      });
                      setOptionsOpen(false);
                    }}
                    className="block w-full px-3 py-2 text-left text-small text-primary transition-colors hover:bg-surface-hover hover:text-action focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-action/50"
                  >
                    <span className="flex items-center gap-2">
                      <Icon name="file" size={14} className="shrink-0 text-muted" />
                      {t("exportPdf.title")}
                    </span>
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      void handleExportFichaDocx();
                      setOptionsOpen(false);
                    }}
                    className="block w-full px-3 py-2 text-left text-small text-primary transition-colors hover:bg-surface-hover hover:text-action focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-action/50"
                  >
                    <span className="flex items-center gap-2">
                      <Icon name="file" size={14} className="shrink-0 text-muted" />
                      {t("wikiEditor.exportDocx")}
                    </span>
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setHistoryOpen(true);
                      setOptionsOpen(false);
                    }}
                    className="block w-full px-3 py-2 text-left text-small text-primary transition-colors hover:bg-surface-hover hover:text-action focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-action/50"
                  >
                    <span className="flex items-center gap-2">
                      <Icon name="history" size={14} className="shrink-0 text-muted" />
                      {t("wiki.menu.history")}
                    </span>
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setTrashTarget(filePath);
                      setOptionsOpen(false);
                    }}
                    className="block w-full px-3 py-2 text-left text-small text-primary transition-colors hover:bg-surface-hover hover:text-action focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-action/50"
                  >
                    <span className="flex items-center gap-2">
                      <Icon name="trash" size={14} className="shrink-0 text-muted" />
                      {t("wikiEditor.deleteFicha")}
                    </span>
                  </button>
                </div>
              )}
            </div>
          )}
          <button
            type="button"
            onClick={() => setFocusMode((prev) => !prev)}
            title={
              focusMode
                ? t("wikiEditor.restorePanels")
                : t("wikiEditor.focusMode")
            }
            aria-label={
              focusMode
                ? t("wikiEditor.restorePanels")
                : t("wikiEditor.focusMode")
            }
            aria-pressed={focusMode}
            className="flex h-8 w-8 items-center justify-center rounded-md border border-edge bg-surface text-muted transition-colors hover:border-action/40 hover:text-primary"
          >
            <Icon name={focusMode ? "minimize" : "expand"} size={14} />
          </button>
          {/* Edit/import actions are file-only: they make no sense outside
              the file screen (browsing a directory has no draft to edit and
              no content to attach images to). Guarded by !browsingDir, not
              just filePath && file — the content hook may resolve a value
              for directory paths, which would leak the buttons elsewhere. */}
          {pendingNewFile && isEditing && (
            <>
              {!previewOpen && (
                <Button
                  variant="primary"
                  size="sm"
                  onClick={handleSave}
                  disabled={isSaving}
                >
                  {t("wikiEditor.reviewCreate")}
                </Button>
              )}
              <Button
                variant="ghost"
                size="sm"
                onClick={handleToggleEdit}
                disabled={isSaving}
              >
                {t("common.cancel")}
              </Button>
            </>
          )}
          {!browsingDir && filePath && file && (
            <>
              {isEditing ? (
              <>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => setShowPicker(true)}
                >
                  <Icon name="image" size={14} />
                  {t("common.image")}
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={handleToggleEdit}
                  disabled={isSaving}
                >
                  <Icon name="close" size={14} />
                  {t("common.cancel")}
                </Button>
                {hasChanges && (
                  <>
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={handleSave}
                    >
                      <Icon name="diff" size={14} />
                      {t("common.preview")}
                    </Button>
                    {!previewOpen && (
                      <Button
                        variant="primary"
                        size="sm"
                        onClick={handleSave}
                        disabled={isSaving}
                      >
                        <Icon name="save" size={14} />
                        {t("wikiEditor.reviewChanges")}
                      </Button>
                    )}
                  </>
                )}
              </>
              ) : (
              <>
                <Button
                  variant="primary"
                  size="sm"
                  onClick={() => setShowImportModal(true)}
                >
                  <Icon name="upload" size={14} />
                  {t("importImage.title")}
                </Button>
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={handleToggleEdit}
                >
                  <Icon name="edit" size={14} />
                  {t("common.edit")}
                </Button>
              </>
            )}
            </>
          )}
        </div>
      </div>

      {/* Save error banner */}
      {saveError && (
        <ErrorBanner message={saveError} className="mb-4" />
      )}

      {/* P5 — relation-health report for the ficha just saved */}
      {qualityTags.length > 0 ? (
        <div
          data-testid="relation-quality"
          className="mb-4 rounded-xl border border-edge bg-surface-raised px-4 py-3"
        >
          <p className="text-small font-medium text-primary">
            {t("relaciones.quality.title")}
          </p>
          <ul className="mt-1 text-small text-muted">
            {qualityTags.map((tag) => (
              <li key={tag}>
                {QUALITY_MESSAGES[tag] ? t(QUALITY_MESSAGES[tag]) : tag}
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {/* Content area: structural review (assistant organization proposal),
          section cards (no file / directory selected), live diff preview,
          textarea editor, or viewer */}
      {structureProposal ? (
        <StructureReview
          mundo={mundo!}
          proposal={structureProposal}
          onClose={() => setStructureProposal(null)}
          onChanged={handleStructureChanged}
        />
      ) : browsingDir ? (
        treeLoading ? (
          <div className="flex items-center justify-center py-24">
            <Spinner size="lg" />
          </div>
        ) : treeError ? (
          <div className="px-4 py-8">
            <ErrorBanner
              message={t("wikiEditor.treeLoadError")}
              onRetry={retryTree}
            />
          </div>
        ) : browsingNodes.length === 0 ? (
          <EmptyState icon="folder" message={t("wikiEditor.emptySection")} />
        ) : (
          <SectionCards
            nodes={browsingNodes}
            mundo={mundo}
            section={section}
            onSelect={handleFileSelect}
            onAction={handleCardAction}
            renamingPath={renamingPath}
            busyPath={busyPath}
            actionError={actionError}
            createTarget={createTarget}
            onMove={handleDropMove}
            browsingDirPath={selectedNode?.is_dir ? filePath! : ""}
            movedPath={movedPath}
            onRenameCommit={handleRenameCommit}
            onRenameCancel={() => {
              setRenamingPath(null);
              setActionError(null);
            }}
            onCreateCommit={handleCreateCommit}
            onCreateCancel={() => {
              setCreateTarget(null);
              setActionError(null);
            }}
          />
        )
      ) : isEditing && editedContent !== null ? (
        // The preview REPLACES the textarea — the diff's right side is the
        // writing surface. The textarea unmounts while the preview is open
        // and remounts (with the preserved draft) when it closes.
        previewOpen ? (
          <>
            <Suspense
              fallback={
                <div className="flex h-[70vh] items-center justify-center rounded-lg border border-edge bg-surface-raised">
                  <Spinner size="lg" />
                </div>
              }
            >
              <LiveDiffEditor
                ref={liveDiffRef}
                original={currentContent}
                value={editedContent}
                onChange={handleReviewContentChange}
              />
            </Suspense>
            {review.status === "reviewing" && (
              <div
                className="mt-4 flex items-center justify-end gap-2"
                role="group"
                aria-label={t("wiki.review.actionsAria")}
              >
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={handleRejectReview}
                  disabled={isSaving || review.isLoading}
                >
                  {t("wiki.review.reject")}
                </Button>
                <Button
                  variant="primary"
                  size="sm"
                  onClick={() => void handleAcceptReview()}
                  disabled={isSaving || review.isLoading}
                >
                  {t("wiki.review.accept")}
                </Button>
              </div>
            )}
          </>
        ) : (
          editorTextarea
        )
      ) : (
        <MarkdownViewer
          content={file ? body : null}
          fileName={file?.name}
          isLoading={contentLoading}
          error={contentError}
          onRetry={retryContent}
          mundo={mundo}
        />
      )}

      {/* Image picker modal — opened from the editing toolbar */}
      {showPicker && mundo && (
        <ImagePicker
          mundo={mundo}
          onSelect={(path) => {
            insertMarkdown(path);
            setShowPicker(false);
          }}
          onClose={() => setShowPicker(false)}
        />
      )}

      {/* Import image modal — opened from the file bar in view mode */}
      {showImportModal && (
        <ImportImageModal
          onFile={handleFileDrop}
          isUploading={isUploading}
          uploadError={uploadError}
          onClose={() => setShowImportModal(false)}
        />
      )}

      {/* Move modal — opened from a card ⋯ action (S9) */}
      {moveSource && (
        <MoveModal
          mundo={mundo}
          source={moveSource}
          onConfirm={handleMoveConfirm}
          onClose={() => {
            setMoveSource(null);
            setActionError(null);
          }}
        />
      )}

      {/* Move to section dialog — opened from a card ⋯ action. Cross-section
          moves keep no copy (no undo/trash entry) but can be reversed by
          moving the node back from its new section; the dialog explains it. */}
      {moveSectionTarget && (
        <MoveToSectionDialog
          source={moveSectionTarget}
          onConfirm={handleMoveToSectionConfirm}
          onClose={() => {
            setMoveSectionTarget(null);
            setActionError(null);
          }}
        />
      )}

      {/* Delete confirmation (S12) — cancel aborts, confirm moves to trash */}
      {trashTarget && (
        <ConfirmDialog
          title={t("common.delete")}
          message={t("common.deleteMessage", {
            name: trashTarget.split("/").pop() ?? trashTarget,
          })}
          confirmLabel={t("common.delete")}
          isBusy={busyPath === trashTarget}
          error={actionError}
          onConfirm={handleTrashConfirm}
          onClose={() => {
            setTrashTarget(null);
            setActionError(null);
          }}
        />
      )}

      {/* Export to PDF dialog — opened from the ⋯ options menu. Renders the
          ficha body (frontmatter stripped) into a hidden print portal and
          opens the browser print dialog; no server round-trip. */}
      {exportTarget && (
        <ExportPdfDialog
          open={!!exportTarget}
          onClose={() => setExportTarget(null)}
          content={exportTarget.content}
          fileName={exportTarget.fileName}
          mundo={mundo ?? ""}
        />
      )}

      {/* Set cover picker (S11/S32) — rawMode emits the bare media path */}
      {coverTarget && (
        <ImagePicker
          mundo={mundo}
          rawMode
          onSelect={handleCoverSelect}
          onClose={() => {
            setCoverTarget(null);
            setActionError(null);
          }}
        />
      )}

      {/* Papelera — restore / purge / empty (trash v2). Always mounted,
          `open` gates visibility; a successful restore revalidates the tree
          so restored files reappear in the sidebar immediately. */}
      {mundo && (
        <PapeleraPanel
          mundo={mundo}
          open={trashOpen}
          onClose={() => setTrashOpen(false)}
          onRestored={retryTree}
          onPurged={retryTree}
          onTtlPurged={handleTtlPurged}
        />
      )}

      {historyOpen && filePath && file && section && (
        <HistoryPanel
          mundo={mundo}
          section={section}
          path={filePath}
          currentRevision={revision}
          currentContent={file.content}
          open={historyOpen}
          onClose={() => setHistoryOpen(false)}
          onRestored={retryContent}
        />
      )}

      {/* Move feedback toast — success (action) or error (status-error) */}
      {toast && <Toast message={toast.message} kind={toast.kind} />}
    </EditorLayout>
  );
}

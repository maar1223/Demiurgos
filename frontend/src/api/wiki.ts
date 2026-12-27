import { apiFetch } from "@/api/client";
import { ApiError } from "@/api/types";
import type {
  AccountCreateResult,
  AiAskResponse,
  AuthSessionStatus,
  CredentialChangeResult,
  DiffPreview,
  DuplicateResponse,
  EmptyTrashResponse,
  EditConfirmation,
  EditConfirmationRequest,
  EditSuggestionRequest,
  EditSuggestionResponse,
  FichaStatus,
  FileContent,
  FileNode,
  GuidedCharacterSession,
  HistoryListResponse,
  LocalDevSessionStatus,
  MediaList,
  MoveResponse,
  ConfirmedEditRequest,
  ReauthIntervalResult,
  RecoveryTokenResponse,
  RestoreFileRequest,
  SuccessResponse,
  SystemControlResponse,
  SystemUninstallResponse,
  TrashEntry,
  TrashListResponse,
  UploadResponse,
  VaultConfig,
  VaultDisableResult,
  VaultEnableResult,
  WorldInfo,
} from "@/api/types";
import { API_BASE_URL } from "@/lib/constants";

// ---------------------------------------------------------------------------
// Local development authentication
// ---------------------------------------------------------------------------

/** GET /api/auth/local-dev/session — inspect the local session status. */
export function getLocalDevSession(): Promise<LocalDevSessionStatus> {
  return apiFetch<LocalDevSessionStatus>(
    apiUrl(["api", "auth", "local-dev", "session"]),
    { credentials: "same-origin" },
  );
}

const LOCAL_DEV_LOGOUT_KEY = "demiurgos-local-dev-logged-out";

/** True when the author explicitly signed out of the local-dev session. */
export function wasLocalDevLoggedOut(): boolean {
  try {
    return localStorage.getItem(LOCAL_DEV_LOGOUT_KEY) === "1";
  } catch {
    return false;
  }
}

/** Remember an explicit sign-out so boot auto-session does not undo it. */
export function markLocalDevLoggedOut(): void {
  try {
    localStorage.setItem(LOCAL_DEV_LOGOUT_KEY, "1");
  } catch {
    // storage unavailable — auto-session stays best-effort
  }
}

export function clearLocalDevLogoutMarker(): void {
  try {
    localStorage.removeItem(LOCAL_DEV_LOGOUT_KEY);
  } catch {
    // ignore
  }
}

/** POST /api/auth/local-dev/session — start a server-issued local session. */
export async function startLocalDevSession(): Promise<LocalDevSessionStatus> {
  const status = await apiFetch<LocalDevSessionStatus>(
    apiUrl(["api", "auth", "local-dev", "session"]),
    { method: "POST", credentials: "same-origin" },
  );
  clearLocalDevLogoutMarker();
  return status;
}

/** DELETE /api/auth/local-dev/session — clear the local session cookie. */
export async function logoutLocalDevSession(): Promise<LocalDevSessionStatus> {
  const status = await apiFetch<LocalDevSessionStatus>(
    apiUrl(["api", "auth", "local-dev", "session"]),
    { method: "DELETE", credentials: "same-origin" },
  );
  markLocalDevLoggedOut();
  return status;
}

// ---------------------------------------------------------------------------
// Vault authentication (credentials mode — DEMIURGOS_AUTH_MODE=credentials)
// ---------------------------------------------------------------------------

/** GET /api/auth/session/status — unified mode-aware session status. */
export function getAuthStatus(): Promise<AuthSessionStatus> {
  return apiFetch<AuthSessionStatus>(
    apiUrl(["api", "auth", "session", "status"]),
    { credentials: "same-origin" },
  );
}

/** POST /api/auth/credentials/account — create the single local account
 *  during onboarding (R-AC-01). Returns the recovery words in plaintext
 *  exactly once; the server persists only their hash. `password` is optional
 *  (a missing/null password marks the account passwordless). */
export function createAccount(
  username: string,
  password?: string,
): Promise<AccountCreateResult> {
  return apiFetch<AccountCreateResult>(
    apiUrl(["api", "auth", "credentials", "account"]),
    {
      method: "POST",
      credentials: "same-origin",
      body: JSON.stringify({ username, password: password || undefined }),
    },
  );
}

/** POST /api/auth/credentials/login — start a credentials session. Accounts
 *  with a password MUST send it; passwordless accounts pass an empty/absent
 *  password ("Enter" button, S-AC-02b). `remember_me` extends the TTL from 8h
 *  to 30d (R-AC-03). */
export function credentialsLogin(
  password: string | undefined,
  rememberMe: boolean,
): Promise<AuthSessionStatus> {
  return apiFetch<AuthSessionStatus>(
    apiUrl(["api", "auth", "credentials", "login"]),
    {
      method: "POST",
      credentials: "same-origin",
      body: JSON.stringify({ password: password || undefined, remember_me: rememberMe }),
    },
  );
}

/** POST /api/auth/credentials/recover — verify the recovery words (ownership
 *  proof) and issue the short-lived single-use recovery token (R-AC-05). */
export function recoverAccount(words: string): Promise<RecoveryTokenResponse> {
  return apiFetch<RecoveryTokenResponse>(
    apiUrl(["api", "auth", "credentials", "recover"]),
    {
      method: "POST",
      credentials: "same-origin",
      body: JSON.stringify({ words }),
    },
  );
}

/** POST /api/auth/credentials/recover/complete — consume the recovery token
 *  and set the new username/password (both optional, at least one required). */
export function completeRecovery(
  recoveryToken: string,
  newUsername?: string,
  newPassword?: string,
): Promise<CredentialChangeResult> {
  return apiFetch<CredentialChangeResult>(
    apiUrl(["api", "auth", "credentials", "recover", "complete"]),
    {
      method: "POST",
      credentials: "same-origin",
      body: JSON.stringify({
        recovery_token: recoveryToken,
        new_username: newUsername || undefined,
        new_password: newPassword || undefined,
      }),
    },
  );
}

/** POST /api/auth/credentials/password — change the password by proving
 *  ownership with the recovery words (R-AC-05a, requires a session). */
export function changePassword(
  words: string,
  newPassword: string,
): Promise<CredentialChangeResult> {
  return apiFetch<CredentialChangeResult>(
    apiUrl(["api", "auth", "credentials", "password"]),
    {
      method: "POST",
      credentials: "same-origin",
      body: JSON.stringify({ words, new_password: newPassword }),
    },
  );
}

/** POST /api/auth/credentials/password/remove — drop the password back to
 *  passwordless via the recovery words (R-AC-05b, requires a session). */
export function removePassword(words: string): Promise<CredentialChangeResult> {
  return apiFetch<CredentialChangeResult>(
    apiUrl(["api", "auth", "credentials", "password", "remove"]),
    {
      method: "POST",
      credentials: "same-origin",
      body: JSON.stringify({ words }),
    },
  );
}

/** POST /api/auth/credentials/username — change the username via the
 *  recovery words (R-AC-05c, requires a session). */
export function changeUsername(
  words: string,
  newUsername: string,
): Promise<CredentialChangeResult> {
  return apiFetch<CredentialChangeResult>(
    apiUrl(["api", "auth", "credentials", "username"]),
    {
      method: "POST",
      credentials: "same-origin",
      body: JSON.stringify({ words, new_username: newUsername }),
    },
  );
}

/** POST /api/auth/credentials/words/rotate — rotate the recovery words
 *  (R-ERK-01, requires a session AND the current recovery words as the
 *  ownership proof). Returns the new plaintext words once. */
export function rotateWords(words: string): Promise<{ new_words: string }> {
  return apiFetch<{ new_words: string }>(
    apiUrl(["api", "auth", "credentials", "words", "rotate"]),
    {
      method: "POST",
      credentials: "same-origin",
      body: JSON.stringify({ words }),
    },
  );
}

// ---------------------------------------------------------------------------
// Vault lifecycle (vault-settings-configure)
// ---------------------------------------------------------------------------

/** GET /api/auth/vault/config — vault lifecycle state. NOT auth-gated
 *  (read-only status; never carries secrets). */
export function getVaultConfig(): Promise<VaultConfig> {
  return apiFetch<VaultConfig>(
    apiUrl(["api", "auth", "vault", "config"]),
    { credentials: "same-origin" },
  );
}

/** POST /api/auth/vault/enable — activate the vault. With no account it
 *  creates one (username + optional password) and returns the recovery words
 *  exactly once; with an existing account it verifies the provided words
 *  (ownership proof) before enabling. */
export function enableVault(input: {
  username?: string;
  password?: string;
  words?: string;
}): Promise<VaultEnableResult> {
  return apiFetch<VaultEnableResult>(
    apiUrl(["api", "auth", "vault", "enable"]),
    {
      method: "POST",
      credentials: "same-origin",
      body: JSON.stringify({
        username: input.username || undefined,
        password: input.password || undefined,
        words: input.words || undefined,
      }),
    },
  );
}

/** POST /api/auth/vault/disable — deactivate the vault. Requires the recovery
 *  words (ownership proof) and is rate-limited server-side. */
export function disableVault(words: string): Promise<VaultDisableResult> {
  return apiFetch<VaultDisableResult>(
    apiUrl(["api", "auth", "vault", "disable"]),
    {
      method: "POST",
      credentials: "same-origin",
      body: JSON.stringify({ words }),
    },
  );
}

/** POST /api/auth/vault/reauth-interval — adjust the soft re-auth interval
 *  (days). Returns the effective value (an env override may win). */
export function setReauthInterval(
  reauthIntervalD: number,
): Promise<ReauthIntervalResult> {
  return apiFetch<ReauthIntervalResult>(
    apiUrl(["api", "auth", "vault", "reauth-interval"]),
    {
      method: "POST",
      credentials: "same-origin",
      body: JSON.stringify({ reauth_interval_d: reauthIntervalD }),
    },
  );
}

/** DELETE /api/auth/session — unified logout for any provider. */
export async function logoutSession(): Promise<AuthSessionStatus> {
  const status = await apiFetch<AuthSessionStatus>(
    apiUrl(["api", "auth", "session"]),
    { method: "DELETE", credentials: "same-origin" },
  );
  markLocalDevLoggedOut();
  return status;
}

/**
 * POST /api/system/{action} — dispatch a launcher-driven restart or shutdown
 * of the whole Demiurgos stack. The launcher takes a while to tear services
 * down and (for restart) bring them back, so this call MUST use an explicit
 * long timeout (≥90s) instead of the apiFetch default 5s. The local session
 * is expected to be closed (logout) BEFORE this call — the session does not
 * survive a restart.
 */
export function systemControlAction(
  action: "restart" | "shutdown",
): Promise<SystemControlResponse> {
  return apiFetch<SystemControlResponse>(
    apiUrl(["api", "system", action]),
    { method: "POST", credentials: "same-origin", timeout: 90_000 },
  );
}

/**
 * POST /api/system/uninstall — dispatch the detached uninstaller. Data (worlds,
 * ideas, .env) is kept unless `deleteData` is true. Same long timeout as the
 * restart/shutdown actions: the request must reach the server before the
 * staged uninstaller stops it.
 */
export function uninstallSystem(
  deleteData: boolean,
): Promise<SystemUninstallResponse> {
  return apiFetch<SystemUninstallResponse>(
    apiUrl(["api", "system", "uninstall"]),
    {
      method: "POST",
      body: JSON.stringify({ delete_data: deleteData }),
      credentials: "same-origin",
      timeout: 90_000,
    },
  );
}

/**
 * Builds a URL from segments and query params.
 * The base URL is empty when Vite proxies /api in dev via vite.config.ts.
 * Always prepends a leading `/` so the Vite proxy matches `/api/*`.
 */
function apiUrl(
  segments: string[],
  params?: Record<string, string>,
): string {
  const path = "/" + segments
    .map((s) => encodeURIComponent(s))
    .join("/");
  const url = `${API_BASE_URL}${path}`;
  if (!params) return url;
  const qs = new URLSearchParams(params).toString();
  return `${url}?${qs}`;
}

// ---------------------------------------------------------------------------
// Assistant ask
// ---------------------------------------------------------------------------

/**
 * POST /api/{mundo}/ai/ask — the AI assistant turn boundary.
 *
 * Returns either a legacy chat answer, a guided handoff envelope, or the
 * validated semantic decision envelope emitted by the server seam. The client
 * never interprets raw provider output: every state and continuation field is
 * server-owned and strictly validated on the backend.
 */
export async function askAssistant(
  mundo: string,
  request: {
    prompt: string;
    session_id: string;
    section?: string;
    file_path?: string;
    guided_session_id?: string;
    guided_revision?: number;
    attachment_ids?: string[];
    guided_handoff_token?: string;
  },
  signal?: AbortSignal,
): Promise<AiAskResponse> {
  const response = await fetch(
    `/api/${encodeURIComponent(mundo)}/ai/ask`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(request),
      signal,
    },
  );
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    const detail = isRecord(body) && typeof body.detail === "string" ? body.detail : undefined;
    const code = isRecord(body) && typeof body.code === "string" && body.code.length > 0
      ? body.code
      : undefined;
    let params: Record<string, string | number> | undefined;
    if (isRecord(body) && isRecord(body.params)) {
      const cleaned: Record<string, string | number> = {};
      for (const [key, value] of Object.entries(body.params)) {
        if (typeof value === "string" || typeof value === "number") cleaned[key] = value;
      }
      if (Object.keys(cleaned).length > 0) params = cleaned;
    }
    throw new ApiError(response.status, detail ?? `HTTP ${response.status}`, detail, code, params);
  }
  return (await response.json()) as AiAskResponse;
}

/**
 * POST /api/{mundo}/ai/edit-last: rewind the last turn before the edited
 * message is re-sent through the normal ask/stream boundary. For a guided
 * session the response carries the restored public state (previous revision).
 */
export async function rewindLastTurn(
  mundo: string,
  request: {
    prompt: string;
    session_id?: string;
    guided_session_id?: string;
    base_revision?: number;
  },
): Promise<{ ok: boolean; guided_state?: GuidedCharacterSession }> {
  return apiFetch(`/api/${encodeURIComponent(mundo)}/ai/edit-last`, {
    method: "POST",
    body: JSON.stringify(request),
  });
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

// ---------------------------------------------------------------------------
// Worlds
// ---------------------------------------------------------------------------

/** GET /api/worlds — list all available worlds. */
export async function listWorlds(): Promise<WorldInfo[]> {
  return apiFetch<WorldInfo[]>(apiUrl(["api", "worlds"]));
}

// ---------------------------------------------------------------------------
// File Tree
// ---------------------------------------------------------------------------

/** GET /api/{mundo}/{section}/tree — recursive file tree. */
export async function getFileTree(
  mundo: string,
  section: string,
  opts?: { covers?: boolean },
): Promise<FileNode[]> {
  const params: Record<string, string> = {};
  if (opts?.covers) params.covers = "true";
  return apiFetch<FileNode[]>(
    apiUrl(["api", mundo, section, "tree"], params),
  );
}

/**
 * POST /api/{mundo}/folder-cover — set a folder's explicit cover, or remove
 * it entirely with `null` (writes an empty `.portada` marker so no image is
 * shown, instead of falling back to the automatic child cover). `path` is
 * mundo-relative (e.g. `lore/ciudad`).
 */
export async function setFolderCover(
  mundo: string,
  path: string,
  portada: string | null,
): Promise<{ success: boolean; path: string; portada: string | null }> {
  return apiFetch(apiUrl(["api", mundo, "folder-cover"]), {
    method: "POST",
    body: JSON.stringify({ path, portada }),
  });
}

// ---------------------------------------------------------------------------
// File Content
// ---------------------------------------------------------------------------

/** GET /api/{mundo}/{section}/file?path= — read file content. */
export async function getFileContent(
  mundo: string,
  section: string,
  path: string,
): Promise<FileContent> {
  return apiFetch<FileContent>(
    apiUrl(["api", mundo, section, "file"], { path }),
  );
}

// ---------------------------------------------------------------------------
// Secure editing
// ---------------------------------------------------------------------------

/** POST /api/{mundo}/ai/edit-suggest — request a validated diskless proposal. */
export async function suggestEdit(
  mundo: string,
  request: EditSuggestionRequest,
): Promise<EditSuggestionResponse> {
  return apiFetch<EditSuggestionResponse>(
    apiUrl(["api", mundo, "ai", "edit-suggest"]),
    {
      method: "POST",
      body: JSON.stringify(request),
    },
  );
}

/**
 * POST /api/{mundo}/{section}/edit-confirmation?path= — issue a single-use
 * confirmation proof for a reviewed candidate.
 */
export async function requestConfirmation(
  mundo: string,
  section: string,
  path: string,
  request: EditConfirmationRequest,
): Promise<EditConfirmation> {
  return apiFetch<EditConfirmation>(
    apiUrl(["api", mundo, section, "edit-confirmation"], { path }),
    {
      method: "POST",
      body: JSON.stringify(request),
    },
  );
}

/** POST /api/{mundo}/{section}/save?path= — persist an existing reviewed edit. */
export async function saveFileConfirmed(
  mundo: string,
  section: string,
  path: string,
  request: ConfirmedEditRequest,
): Promise<SuccessResponse> {
  return apiFetch<SuccessResponse>(
    apiUrl(["api", mundo, section, "save"], { path }),
    {
      method: "POST",
      body: JSON.stringify(request),
    },
  );
}

/** POST /api/{mundo}/{section}/create?path= — create a reviewed new file. */
export async function createFileConfirmed(
  mundo: string,
  section: string,
  path: string,
  request: ConfirmedEditRequest,
): Promise<SuccessResponse> {
  return apiFetch<SuccessResponse>(
    apiUrl(["api", mundo, section, "create"], { path }),
    {
      method: "POST",
      body: JSON.stringify(request),
    },
  );
}

/** GET /api/{mundo}/history?path= — list valid snapshots newest first. */
export async function listHistory(
  mundo: string,
  path: string,
): Promise<HistoryListResponse> {
  return apiFetch<HistoryListResponse>(
    apiUrl(["api", mundo, "history"], { path }),
  );
}

/** POST /api/{mundo}/history/restore — restore through the gated pipeline. */
export async function restoreFile(
  mundo: string,
  request: RestoreFileRequest,
): Promise<SuccessResponse> {
  return apiFetch<SuccessResponse>(
    apiUrl(["api", mundo, "history", "restore"]),
    {
      method: "POST",
      body: JSON.stringify(request),
    },
  );
}

// ---------------------------------------------------------------------------
// Save
// ---------------------------------------------------------------------------

/** POST /api/{mundo}/{section}/save?path= — write file content. */
export async function saveFile(
  mundo: string,
  section: string,
  path: string,
  content: string,
): Promise<SuccessResponse> {
  return apiFetch<SuccessResponse>(
    apiUrl(["api", mundo, section, "save"], { path }),
    {
      method: "POST",
      body: JSON.stringify({ content }),
    },
  );
}

// ---------------------------------------------------------------------------
// Create
// ---------------------------------------------------------------------------

/** POST /api/{mundo}/{section}/create?path= — create a new file. */
export async function createFile(
  mundo: string,
  section: string,
  path: string,
  content?: string,
): Promise<SuccessResponse> {
  return apiFetch<SuccessResponse>(
    apiUrl(["api", mundo, section, "create"], { path }),
    {
      method: "POST",
      body: JSON.stringify({ content: content ?? "" }),
    },
  );
}

// ---------------------------------------------------------------------------
// Delete
// ---------------------------------------------------------------------------

/** DELETE /api/{mundo}/{section}/file?path= — delete a file. */
export async function deleteFile(
  mundo: string,
  section: string,
  path: string,
): Promise<SuccessResponse> {
  return apiFetch<SuccessResponse>(
    apiUrl(["api", mundo, section, "file"], { path }),
    { method: "DELETE" },
  );
}

// ---------------------------------------------------------------------------
// Move / Duplicate
// ---------------------------------------------------------------------------

/**
 * POST /api/{mundo}/move — rename or move a file/folder.
 * `from` and `to` are mundo-relative paths with forward slashes
 * (e.g. `lore/ciudades/planos.md` → `personajes/planos.md`).
 */
export async function moveNode(
  mundo: string,
  from: string,
  to: string,
): Promise<MoveResponse> {
  return apiFetch<MoveResponse>(apiUrl(["api", mundo, "move"]), {
    method: "POST",
    body: JSON.stringify({ from, to }),
  });
}

/** POST /api/{mundo}/duplicate — copy a file next to the original with an auto-name. */
export async function duplicateFile(
  mundo: string,
  from: string,
): Promise<DuplicateResponse> {
  return apiFetch<DuplicateResponse>(apiUrl(["api", mundo, "duplicate"]), {
    method: "POST",
    body: JSON.stringify({ from }),
  });
}

// ---------------------------------------------------------------------------
// Status
// ---------------------------------------------------------------------------

/**
 * POST /api/{mundo}/{section}/status — rewrite ONLY the frontmatter
 * `status:` line (Borrador → draft, Canon → stable). Instant and
 * independent of the save flow.
 */
export async function setStatus(
  mundo: string,
  section: string,
  path: string,
  status: FichaStatus,
): Promise<SuccessResponse> {
  return apiFetch<SuccessResponse>(
    apiUrl(["api", mundo, section, "status"]),
    {
      method: "POST",
      body: JSON.stringify({ path, status }),
    },
  );
}

// ---------------------------------------------------------------------------
// Diff
// ---------------------------------------------------------------------------

/** POST /api/{mundo}/{section}/diff?path= — compare proposed vs current. */
export async function getDiff(
  mundo: string,
  section: string,
  path: string,
  newContent: string,
): Promise<DiffPreview> {
  return apiFetch<DiffPreview>(
    apiUrl(["api", mundo, section, "diff"], { path }),
    {
      method: "POST",
      body: JSON.stringify({ content: newContent }),
    },
  );
}

// ---------------------------------------------------------------------------
// Media / Images
// ---------------------------------------------------------------------------

/** GET /api/{mundo}/media/list — list all images in a world. */
export async function listImages(mundo: string): Promise<MediaList> {
  return apiFetch<MediaList>(apiUrl(["api", mundo, "media", "list"]));
}

/** POST /api/{mundo}/media/upload — upload an image file. */
export async function uploadImage(
  mundo: string,
  file: File,
  overwrite?: boolean,
): Promise<UploadResponse> {
  const formData = new FormData();
  formData.append("file", file);

  // Build URL ourselves since this is multipart — apiFetch would set a
  // JSON content-type that breaks multipart boundary parsing.
  const basePath =
    "/" +
    ["api", mundo, "media", "upload"]
      .map((s) => encodeURIComponent(s))
      .join("/");

  let url = `${API_BASE_URL}${basePath}`;
  if (overwrite) {
    url += `?overwrite=true`;
  }

  const response = await fetch(url, {
    method: "POST",
    body: formData,
  });

  if (!response.ok) {
    let detail: string | undefined;
    try {
      const body = await response.json();
      detail = body.detail;
    } catch {
      // ignore parse errors
    }
    throw new ApiError(response.status, detail ?? `HTTP ${response.status}`, detail);
  }

  return (await response.json()) as UploadResponse;
}

/** DELETE /api/{mundo}/media?path= — delete an image from wiki/media/. */
export async function deleteImage(
  mundo: string,
  path: string,
): Promise<SuccessResponse> {
  return apiFetch<SuccessResponse>(
    apiUrl(["api", mundo, "media"], { path }),
    { method: "DELETE" },
  );
}

/**
 * Returns the full URL to serve an image.
 * Used directly in <img> tags and for thumbnails.
 *
 * ``path`` may arrive already percent-encoded: react-markdown percent-encodes
 * the non-ASCII characters of an image destination (``media/Áyagar-….png`` ->
 * ``media/%C3%81yagar-….png``) but leaves ``/`` raw. ``encodeURIComponent``
 * would then re-encode the ``%`` as ``%25`` (double encoding), producing a
 * ``path=media%2F...%C3%25B3n...`` that the media endpoint decodes to a
 * filename containing a literal ``%`` -> 404. Decode first so we always
 * single-encode the raw path.
 */
export function getMediaUrl(mundo: string, path: string): string {
  let normalized = path;
  try {
    normalized = decodeURIComponent(path);
  } catch {
    // Malformed %-sequence — treat as-is; encodeURIComponent still escapes it.
  }
  const encodedMundo = encodeURIComponent(mundo);
  const encodedPath = encodeURIComponent(normalized);
  return `${API_BASE_URL}/api/${encodedMundo}/media?path=${encodedPath}`;
}

// ---------------------------------------------------------------------------
// Export (DOCX)
// ---------------------------------------------------------------------------

/**
 * GET /api/{mundo}/export/docx?path= — download the open ficha's body
 * (frontmatter stripped, images embedded) as a `.docx` blob. The backend
 * converts via pandoc and returns the binary; the caller triggers the
 * download with `downloadBlob`.
 */
export async function exportFichaDocx(
  mundo: string,
  path: string,
): Promise<Blob> {
  const response = await fetch(
    apiUrl(["api", mundo, "export", "docx"], { path }),
    { credentials: "same-origin" },
  );

  if (!response.ok) {
    let detail: string | undefined;
    try {
      const body = await response.json();
      detail = body.detail;
    } catch {
      // ignore parse errors on error responses
    }
    throw new ApiError(response.status, detail ?? `HTTP ${response.status}`, detail);
  }

  return response.blob();
}

// ---------------------------------------------------------------------------
// Papelera (Trash)
// ---------------------------------------------------------------------------

/** GET /api/{mundo}/papelera — list every trashed entry in a world. */
export async function listTrash(
  mundo: string,
): Promise<{ entries: TrashEntry[]; purged: number }> {
  const res = await apiFetch<TrashListResponse>(
    apiUrl(["api", mundo, "papelera"]),
  );
  // `purged` is OPTIONAL — the backend omits it when the lazy 30-day TTL
  // purge removed nothing (keeps the empty envelope byte-identical).
  return { entries: res.entries, purged: res.purged ?? 0 };
}

/** POST /api/{mundo}/papelera/restore — move a trashed entry back to its original path. */
export async function restoreFromTrash(
  mundo: string,
  entry_id: string,
  section: string,
): Promise<{ restored_to: string }> {
  return apiFetch<{ restored_to: string }>(
    apiUrl(["api", mundo, "papelera", "restore"]),
    {
      method: "POST",
      body: JSON.stringify({ entry_id, section }),
    },
  );
}

/** DELETE /api/{mundo}/papelera?entry_id=&section= — permanently purge a single entry. */
export async function purgeTrashItem(
  mundo: string,
  entry_id: string,
  section: string,
): Promise<void> {
  await apiFetch(
    apiUrl(["api", mundo, "papelera"], { entry_id, section }),
    { method: "DELETE" },
  );
}

/** DELETE /api/{mundo}/papelera — permanently empty the whole trash. */
export async function emptyTrash(mundo: string): Promise<EmptyTrashResponse> {
  return apiFetch<EmptyTrashResponse>(apiUrl(["api", mundo, "papelera"]), {
    method: "DELETE",
  });
}

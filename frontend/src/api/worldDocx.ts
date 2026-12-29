import { apiFetch } from "@/api/client";
import { ApiError } from "@/api/types";
import { API_BASE_URL } from "@/lib/constants";

/**
 * Whole-world DOCX export client (world-docx-export S7–S8).
 *
 * The server converts markdown to DOCX with pandoc. Pandoc is provisioned
 * lazily in the background: opening the hub calls `preparePandoc`, which
 * starts the one-time download when no binary exists and returns the current
 * state (`missing | downloading | ready | failed`). The hub polls
 * `getPandocStatus` while the download is in progress.
 */

export type PandocState = "missing" | "downloading" | "ready" | "failed";

export interface PandocStatus {
  state: PandocState;
  platform?: string | null;
  version?: string;
  error?: string;
}

function apiUrl(segments: string[]): string {
  const path =
    "/" + segments.map((segment) => encodeURIComponent(segment)).join("/");
  return `${API_BASE_URL}${path}`;
}

/** POST /api/export/pandoc/prepare — idempotently start the lazy download. */
export function preparePandoc(): Promise<PandocStatus> {
  return apiFetch<PandocStatus>(`${API_BASE_URL}/api/export/pandoc/prepare`, {
    method: "POST",
    credentials: "same-origin",
  });
}

/** GET /api/export/pandoc/status — read-only provisioning state. */
export function getPandocStatus(): Promise<PandocStatus> {
  return apiFetch<PandocStatus>(`${API_BASE_URL}/api/export/pandoc/status`, {
    credentials: "same-origin",
  });
}

/**
 * GET /api/{mundo}/export/world.docx — download the whole world as one
 * navigable `.docx` blob (`Lore → Personajes → Referencias`).
 */
export async function exportWorldDocx(
  mundo: string,
  lang: "es" | "en",
): Promise<Blob> {
  const response = await fetch(
    `${apiUrl(["api", mundo, "export", "world.docx"])}?lang=${encodeURIComponent(lang)}`,
    { credentials: "same-origin" },
  );

  if (!response.ok) {
    let body: unknown;
    try {
      body = await response.json();
    } catch {
      // ignore parse errors on error responses
    }
    const detail =
      isRecord(body) && typeof body.detail === "string"
        ? body.detail
        : undefined;
    throw new ApiError(
      response.status,
      detail ?? `HTTP ${response.status}`,
      detail,
    );
  }

  return response.blob();
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

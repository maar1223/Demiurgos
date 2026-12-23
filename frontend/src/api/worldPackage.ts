import { apiFetch } from "@/api/client";
import { ApiError } from "@/api/types";
import type {
  WorldPackageImportResponse,
  WorldPackageInspectResponse,
} from "@/api/types";
import { API_BASE_URL } from "@/lib/constants";

/**
 * World package REST client (world-package S1–S4).
 *
 * A world package is a complete `.zip` of one world (fichas, media, history,
 * trash, relations, conflicts). Importing a package ALWAYS creates a NEW world:
 * the API never accepts an overwrite/merge target, and the server re-validates
 * names and package safety before publishing.
 */

/** Inspect/import work synchronously on the server; uploads need more than
 *  the default 5s apiFetch timeout. */
const WORLD_PACKAGE_TIMEOUT_MS = 120_000;

function apiUrl(segments: string[]): string {
  const path =
    "/" + segments.map((segment) => encodeURIComponent(segment)).join("/");
  return `${API_BASE_URL}${path}`;
}

/**
 * GET /api/worlds/{name}/package — download the complete world as a `.zip`
 * blob. The caller triggers the browser download with `downloadBlob`.
 */
export async function exportWorldPackage(mundo: string): Promise<Blob> {
  const response = await fetch(apiUrl(["api", "worlds", mundo, "package"]), {
    credentials: "same-origin",
  });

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
    const code =
      isRecord(body) && typeof body.code === "string" && body.code.length > 0
        ? body.code
        : undefined;
    throw new ApiError(
      response.status,
      detail ?? `HTTP ${response.status}`,
      detail,
      code,
    );
  }

  return response.blob();
}

/**
 * POST /api/worlds/package/inspect — read-only preview of an uploaded package.
 * Multipart field `file`; the server validates the zip, verifies the manifest
 * and returns metadata, counts, layers and collision info.
 */
export function inspectWorldPackage(
  file: File,
): Promise<WorldPackageInspectResponse> {
  const formData = new FormData();
  formData.append("file", file);
  return apiFetch<WorldPackageInspectResponse>(
    apiUrl(["api", "worlds", "package", "inspect"]),
    {
      method: "POST",
      credentials: "same-origin",
      body: formData,
      timeout: WORLD_PACKAGE_TIMEOUT_MS,
    },
  );
}

/**
 * POST /api/worlds/package/import — create a NEW world from an inspected
 * package. Success is HTTP 201; collisions return 409, invalid names 400 and
 * unsafe/invalid packages 4xx/422/413 (all as ApiError with `detail`).
 */
export function importWorldPackage(
  packageId: string,
  name: string,
): Promise<WorldPackageImportResponse> {
  return apiFetch<WorldPackageImportResponse>(
    apiUrl(["api", "worlds", "package", "import"]),
    {
      method: "POST",
      credentials: "same-origin",
      body: JSON.stringify({ package_id: packageId, name }),
      timeout: WORLD_PACKAGE_TIMEOUT_MS,
    },
  );
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

import { afterEach, describe, expect, it, vi } from "vitest";
import {
  exportWorldPackage,
  importWorldPackage,
  inspectWorldPackage,
} from "@/api/worldPackage";
import { ApiError } from "@/api/types";

function jsonResponse(body: unknown, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: vi.fn().mockResolvedValue(body),
    headers: new Headers(),
  };
}

function blobResponse(blob: Blob, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    blob: vi.fn().mockResolvedValue(blob),
    json: vi.fn().mockRejectedValue(new Error("not JSON")),
    headers: new Headers(),
  };
}

const inspectPayload = {
  package_id: "pkg-1",
  source: "package" as const,
  world_name: "Marescalia",
  suggested_name: "Marescalia",
  app_version: "0.42.0",
  created_at: "2026-12-01T10:00:00Z",
  layers: ["world"],
  counts: { lore: 3, personajes: 2, referencias: 1, media: 4, total: 10 },
  files_count: 12,
  bytes: 4096,
  collides: false,
};

const importPayload = {
  status: "created" as const,
  name: "Marescalia-nueva",
  counts: inspectPayload.counts,
};

describe("worldPackage API client", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("downloads a world package blob from GET /api/worlds/{name}/package", async () => {
    const blob = new Blob(["zip-bytes"], { type: "application/zip" });
    const fetchMock = vi.fn().mockResolvedValue(blobResponse(blob));
    globalThis.fetch = fetchMock as unknown as typeof globalThis.fetch;

    const result = await exportWorldPackage("Marescalia");

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/worlds/Marescalia/package",
      expect.objectContaining({ credentials: "same-origin" }),
    );
    expect(result).toBe(blob);
  });

  it("percent-encodes the world name in the export URL", async () => {
    const blob = new Blob(["zip-bytes"]);
    const fetchMock = vi.fn().mockResolvedValue(blobResponse(blob));
    globalThis.fetch = fetchMock as unknown as typeof globalThis.fetch;

    await exportWorldPackage("Mi Mundo");

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/worlds/Mi%20Mundo/package",
      expect.objectContaining({ credentials: "same-origin" }),
    );
  });

  it("maps export HTTP failures to ApiError with status and detail", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValue(jsonResponse({ detail: "Mundo no encontrado" }, 404));
    globalThis.fetch = fetchMock as unknown as typeof globalThis.fetch;

    await expect(exportWorldPackage("Nope")).rejects.toMatchObject({
      name: "ApiError",
      status: 404,
      detail: "Mundo no encontrado",
    });
  });

  it("inspects a package as multipart field 'file' with credentials and a long timeout", async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse(inspectPayload));
    globalThis.fetch = fetchMock as unknown as typeof globalThis.fetch;
    const file = new File(["zip"], "marescalia.zip", {
      type: "application/zip",
    });

    const result = await inspectWorldPackage(file);

    expect(result).toEqual(inspectPayload);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("/api/worlds/package/inspect");
    expect(init.method).toBe("POST");
    expect(init.credentials).toBe("same-origin");
    expect(init.body).toBeInstanceOf(FormData);
    expect((init.body as FormData).get("file")).toBe(file);
    // FormData must keep the browser-generated multipart boundary.
    expect((init.headers as Record<string, string>)["Content-Type"]).toBeUndefined();
  });

  it("maps inspect failures to ApiError", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValue(
        jsonResponse({ detail: "Paquete no válido" }, 422),
      );
    globalThis.fetch = fetchMock as unknown as typeof globalThis.fetch;

    await expect(
      inspectWorldPackage(new File(["bad"], "bad.zip")),
    ).rejects.toMatchObject({
      name: "ApiError",
      status: 422,
      detail: "Paquete no válido",
    });
  });

  it("imports a package with JSON {package_id, name}", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValue(jsonResponse(importPayload, 201));
    globalThis.fetch = fetchMock as unknown as typeof globalThis.fetch;

    const result = await importWorldPackage("pkg-1", "Marescalia-nueva");

    expect(result).toEqual(importPayload);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/worlds/package/import",
      expect.objectContaining({
        method: "POST",
        credentials: "same-origin",
        body: JSON.stringify({
          package_id: "pkg-1",
          name: "Marescalia-nueva",
        }),
      }),
    );
  });

  it("preserves a server collision as a typed 409 ApiError", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValue(
        jsonResponse({ detail: "Ya existe un mundo con ese nombre" }, 409),
      );
    globalThis.fetch = fetchMock as unknown as typeof globalThis.fetch;

    const error = await importWorldPackage("pkg-1", "Marescalia").catch(
      (cause: unknown) => cause,
    );
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({
      name: "ApiError",
      status: 409,
      detail: "Ya existe un mundo con ese nombre",
    });
  });
});

import { afterEach, describe, expect, it, vi } from "vitest";
import {
  AVATAR_MAX_FILE_BYTES,
  AVATAR_MAX_SIDE,
  AvatarImageError,
  avatarCropRect,
  avatarTargetSide,
  prepareAvatarDataUrl,
  validateAvatarFile,
} from "@/lib/avatarImage";

function pngFile(size = 4): File {
  return new File([new Uint8Array(size)], "avatar.png", { type: "image/png" });
}

class FakeImage {
  naturalWidth = 0;
  naturalHeight = 0;
  width = 0;
  height = 0;
  onload: (() => void) | null = null;
  onerror: (() => void) | null = null;

  constructor(
    private readonly dimensions: { width: number; height: number } = {
      width: 400,
      height: 200,
    },
    private readonly fail = false,
  ) {}

  set src(_value: string) {
    this.width = this.dimensions.width;
    this.height = this.dimensions.height;
    this.naturalWidth = this.dimensions.width;
    this.naturalHeight = this.dimensions.height;
    queueMicrotask(() => {
      if (this.fail) this.onerror?.();
      else this.onload?.();
    });
  }
}

function stubCanvas(options: { dataUrl?: string; hasContext?: boolean } = {}) {
  const drawImage = vi.fn();
  const canvas = {
    width: 0,
    height: 0,
    getContext: vi.fn(() =>
      options.hasContext === false ? null : { drawImage },
    ),
    toDataURL: vi.fn(() => options.dataUrl ?? "data:image/webp;base64,AAAA"),
  };
  const original = document.createElement.bind(document);
  vi.spyOn(document, "createElement").mockImplementation((tag: string) => {
    if (tag === "canvas") return canvas as unknown as HTMLElement;
    return original(tag);
  });
  return { canvas, drawImage };
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("avatar geometry helpers", () => {
  it("center-crops landscape and portrait images to the shorter side", () => {
    expect(avatarCropRect(400, 200)).toEqual({ sx: 100, sy: 0, size: 200 });
    expect(avatarCropRect(200, 400)).toEqual({ sx: 0, sy: 100, size: 200 });
    expect(avatarCropRect(90, 90)).toEqual({ sx: 0, sy: 0, size: 90 });
  });

  it("rejects non-positive dimensions", () => {
    expect(() => avatarCropRect(0, 10)).toThrow(AvatarImageError);
    expect(() => avatarCropRect(10, -1)).toThrow(AvatarImageError);
    expect(() => avatarCropRect(Number.NaN, 10)).toThrow(AvatarImageError);
  });

  it("downscales to the cap and never upscales small sources", () => {
    expect(avatarTargetSide(400)).toBe(AVATAR_MAX_SIDE);
    expect(avatarTargetSide(100)).toBe(100);
    expect(avatarTargetSide(1)).toBe(1);
  });
});

describe("validateAvatarFile", () => {
  it("accepts an image under the size cap", () => {
    expect(() => validateAvatarFile(pngFile())).not.toThrow();
  });

  it("rejects non-image files", () => {
    const text = new File(["hola"], "nota.txt", { type: "text/plain" });
    expect(() => validateAvatarFile(text)).toThrow(AvatarImageError);
  });

  it("rejects oversized files", () => {
    const huge = {
      type: "image/png",
      size: AVATAR_MAX_FILE_BYTES + 1,
    } as File;
    expect(() => validateAvatarFile(huge)).toThrow(AvatarImageError);
  });
});

describe("prepareAvatarDataUrl", () => {
  it("center-crops, downscales to 128x128 and encodes WebP", async () => {
    vi.stubGlobal("Image", FakeImage);
    const { canvas, drawImage } = stubCanvas();

    const result = await prepareAvatarDataUrl(pngFile());

    expect(result).toBe("data:image/webp;base64,AAAA");
    expect(canvas.width).toBe(128);
    expect(canvas.height).toBe(128);
    expect(drawImage).toHaveBeenCalledTimes(1);
    const args = drawImage.mock.calls[0];
    // Source rect: center square of the 400x200 image; destination: 128x128.
    expect(args.slice(1)).toEqual([100, 0, 200, 200, 0, 0, 128, 128]);
    expect(canvas.toDataURL).toHaveBeenCalledWith("image/webp", 0.85);
  });

  it("fails with encode-failed when the canvas has no 2D context", async () => {
    vi.stubGlobal("Image", FakeImage);
    stubCanvas({ hasContext: false });

    await expect(prepareAvatarDataUrl(pngFile())).rejects.toMatchObject({
      code: "encode-failed",
    });
  });

  it("fails with invalid when the image cannot be decoded", async () => {
    vi.stubGlobal(
      "Image",
      class extends FakeImage {
        constructor() {
          super({ width: 10, height: 10 }, true);
        }
      },
    );
    stubCanvas();

    await expect(prepareAvatarDataUrl(pngFile())).rejects.toMatchObject({
      code: "invalid",
    });
  });

  it("rejects non-image files before decoding", async () => {
    const text = new File(["hola"], "nota.txt", { type: "text/plain" });
    await expect(prepareAvatarDataUrl(text)).rejects.toMatchObject({
      code: "invalid",
    });
  });
});

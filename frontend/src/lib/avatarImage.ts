/**
 * Avatar image preparation (account-avatar).
 *
 * The account avatar must stay tiny and circular in the UI, so the browser
 * center-crops the chosen picture to a square and downscales it to at most
 * 128x128 before upload. The server re-validates and re-encodes the payload;
 * this module only keeps the wire payload small and gives the form a clear
 * error code when a file cannot be used.
 */

/** Largest stored side, in pixels (both axes). Mirrors the server cap. */
export const AVATAR_MAX_SIDE = 128;
/** Largest source file accepted from the file picker. */
export const AVATAR_MAX_FILE_BYTES = 5 * 1024 * 1024;
/** WebP encode quality for the client-side preview/upload. */
export const AVATAR_ENCODE_QUALITY = 0.85;

export type AvatarImageErrorCode = "invalid" | "too-large" | "encode-failed";

/** Typed failure so the form can map it to a localized message. */
export class AvatarImageError extends Error {
  readonly code: AvatarImageErrorCode;

  constructor(code: AvatarImageErrorCode) {
    super(code);
    this.name = "AvatarImageError";
    this.code = code;
  }
}

export interface AvatarCropRect {
  sx: number;
  sy: number;
  size: number;
}

/** Center square of a width x height image (the circle crops the corners). */
export function avatarCropRect(width: number, height: number): AvatarCropRect {
  if (
    !Number.isFinite(width) ||
    !Number.isFinite(height) ||
    width <= 0 ||
    height <= 0
  ) {
    throw new AvatarImageError("invalid");
  }
  const size = Math.min(width, height);
  return {
    sx: Math.floor((width - size) / 2),
    sy: Math.floor((height - size) / 2),
    size,
  };
}

/** Target side after downscaling (never upscales a small source). */
export function avatarTargetSide(
  sourceSide: number,
  maxSide: number = AVATAR_MAX_SIDE,
): number {
  return Math.max(1, Math.min(Math.round(sourceSide), maxSide));
}

/** Type and size gate applied before decoding anything. */
export function validateAvatarFile(file: File): void {
  if (!file.type.startsWith("image/")) {
    throw new AvatarImageError("invalid");
  }
  if (file.size > AVATAR_MAX_FILE_BYTES) {
    throw new AvatarImageError("too-large");
  }
}

function readFileAsDataUrl(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      if (typeof reader.result === "string") resolve(reader.result);
      else reject(new AvatarImageError("invalid"));
    };
    reader.onerror = () => reject(new AvatarImageError("invalid"));
    reader.readAsDataURL(file);
  });
}

function loadImage(dataUrl: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const image = new Image();
    image.onload = () => resolve(image);
    image.onerror = () => reject(new AvatarImageError("invalid"));
    image.src = dataUrl;
  });
}

/**
 * Turn a picked image file into the data URL sent to the server: center crop
 * to a square, downscale to at most 128x128, re-encode as WebP (browsers
 * without WebP encoding silently fall back to PNG, which the server accepts
 * and re-encodes).
 */
export async function prepareAvatarDataUrl(file: File): Promise<string> {
  validateAvatarFile(file);
  if (typeof document === "undefined") {
    throw new AvatarImageError("encode-failed");
  }
  const dataUrl = await readFileAsDataUrl(file);
  const image = await loadImage(dataUrl);
  const width = image.naturalWidth || image.width;
  const height = image.naturalHeight || image.height;
  const { sx, sy, size } = avatarCropRect(width, height);
  const side = avatarTargetSide(size);
  const canvas = document.createElement("canvas");
  canvas.width = side;
  canvas.height = side;
  const context = canvas.getContext("2d");
  if (!context) throw new AvatarImageError("encode-failed");
  context.drawImage(image, sx, sy, size, size, 0, 0, side, side);
  const encoded = canvas.toDataURL("image/webp", AVATAR_ENCODE_QUALITY);
  if (!encoded.startsWith("data:image/")) {
    throw new AvatarImageError("encode-failed");
  }
  return encoded;
}

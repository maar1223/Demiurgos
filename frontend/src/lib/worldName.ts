/**
 * World-name normalization mirroring ``world_authority.normalize_world_name``.
 *
 * A value already in the safe alphabet is kept verbatim (existing worlds keep
 * their identity). Friendly input is slugified automatically: "Mi Mundo" →
 * "mi-mundo", "Café del Sur" → "cafe-del-sur". Unsafe paths/traversal,
 * hidden/underscore-prefixed and reserved names return ``null``.
 */
const SAFE_WORLD_NAME = /^[A-Za-z0-9_-]+$/;
const RESERVED_CORE_NAMES = new Set(["ideas"]);

function reserved(name: string, extra?: ReadonlySet<string>): boolean {
  const folded = name.toLowerCase();
  return RESERVED_CORE_NAMES.has(folded) || Boolean(extra?.has(folded));
}

export function normalizeWorldName(
  raw: string,
  reservedNames?: ReadonlySet<string>,
): string | null {
  const name = raw.trim();
  if (!name) return null;
  if (name === "." || name === ".." || /^\.+$/.test(name)) return null;
  if (name.includes("/") || name.includes("\\")) return null;
  if (name.startsWith(".") || name.startsWith("_")) return null;
  if (reserved(name, reservedNames)) return null;
  if (SAFE_WORLD_NAME.test(name)) return name;

  const ascii = name
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/[^\x00-\x7F]/g, "");
  const slug = ascii
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
  if (!slug || reserved(slug, reservedNames)) return null;
  return slug;
}

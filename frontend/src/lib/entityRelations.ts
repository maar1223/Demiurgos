import type { GraphEntity } from "@/api/types";

/**
 * Derivation helpers for the read-only "Relaciones de esta ficha" block.
 *
 * The relations list is derived from the indexed graph, never written back:
 * it is the deduplicated union (by destination entity) of the frontmatter
 * `relaciones:` entries and the body `[[wikilinks]]`, resolved to the
 * destination's visible name and type. Only outgoing relations are used;
 * backlinks are unconfirmed. Resolution mirrors the graph indexer
 * (`_resolve_link`): canonical id first, then display name, then filename
 * stem, case-insensitive with underscores folded to spaces.
 */

const BODY_WIKILINK_RE = /\[\[([^\]\:;]+)\]\]/g;
const ANY_WIKILINK_RE = /\[\[([^\]]+)\]\]/;
const RELATION_KEY_FIELDS = ["target_id", "target", "id", "name"] as const;

export interface RelationLink {
  /** Graph identity of the link (canonical id or wikilink target). */
  target: string;
  /** Optional alias label from `[[target|label]]`. */
  label?: string;
}

export interface ResolvedRelation {
  key: string;
  name: string;
  type: string | null;
  path: string | null;
  resolved: boolean;
}

/** Split a wikilink body into its target and optional display label. */
export function splitWikilink(inner: string): RelationLink {
  const pipe = inner.indexOf("|");
  if (pipe < 0) {
    return { target: inner.trim() };
  }
  const target = inner.slice(0, pipe).trim();
  const label = inner.slice(pipe + 1).trim();
  return label ? { target, label } : { target };
}

function normalizeLookup(value: string): string {
  return value.toLowerCase().replace(/_/g, " ").trim();
}

function entityStem(path: string): string {
  return path.split("/").pop()?.replace(/\.md$/i, "") ?? "";
}

function relationKeys(entity: GraphEntity): RelationLink[] {
  const links: RelationLink[] = [];

  for (const entry of entity.relaciones ?? []) {
    if (typeof entry === "string") {
      const cleaned = entry.trim().replace(/^["']+|["']+$/g, "").trim();
      const wikilink = ANY_WIKILINK_RE.exec(cleaned);
      if (wikilink) {
        const parsed = splitWikilink(wikilink[1]);
        if (parsed.target) links.push(parsed);
      } else {
        const bare = cleaned.replace(/^\[+|\]+$/g, "").trim();
        if (bare) links.push({ target: bare });
      }
    } else if (entry && typeof entry === "object") {
      const record = entry as Record<string, unknown>;
      for (const field of RELATION_KEY_FIELDS) {
        const value = record[field];
        if (typeof value === "string" && value.trim()) {
          links.push({ target: value.trim() });
          break;
        }
      }
    }
  }

  for (const match of (entity.content ?? "").matchAll(BODY_WIKILINK_RE)) {
    const parsed = splitWikilink(match[1]);
    if (parsed.target) links.push(parsed);
  }

  return links;
}

function resolveTarget(
  entities: GraphEntity[],
  target: string,
): GraphEntity | undefined {
  const exactId = entities.find((entity) => entity.id && entity.id === target);
  if (exactId) return exactId;

  const wanted = normalizeLookup(target);
  return (
    entities.find((entity) => normalizeLookup(entity.name) === wanted) ??
    entities.find((entity) => normalizeLookup(entityStem(entity.path)) === wanted)
  );
}

/** Find the entity being viewed, by world-relative path or display name. */
export function findCurrentEntity(
  entities: GraphEntity[],
  options: { path?: string; name?: string },
): GraphEntity | undefined {
  if (options.path) {
    const byPath = entities.find((entity) => entity.path === options.path);
    if (byPath) return byPath;
  }
  if (!options.name) return undefined;

  const name = options.name;
  const wanted = normalizeLookup(name);
  return (
    entities.find((entity) => entity.id && entity.id === name) ??
    entities.find((entity) => normalizeLookup(entity.name) === wanted) ??
    entities.find((entity) => normalizeLookup(entityStem(entity.path)) === wanted) ??
    entities.find((entity) => entity.path === name)
  );
}

/**
 * Resolve the union of frontmatter relations and body wikilinks to their
 * destination entities, deduplicated by destination path. Self-links are
 * dropped; unresolved links survive as `resolved: false` for muted display.
 */
export function deriveEntityRelations(
  entities: GraphEntity[],
  current: GraphEntity | undefined,
): ResolvedRelation[] {
  if (!current) return [];

  const seen = new Set<string>();
  const relations: ResolvedRelation[] = [];

  for (const link of relationKeys(current)) {
    const destination = resolveTarget(entities, link.target);
    if (destination) {
      if (destination.path === current.path) continue;
      const dedupeKey = `path:${destination.path}`;
      if (seen.has(dedupeKey)) continue;
      seen.add(dedupeKey);
      relations.push({
        key: link.target,
        name: destination.name,
        type: destination.type,
        path: destination.path,
        resolved: true,
      });
      continue;
    }

    const dedupeKey = `raw:${link.target.toLowerCase()}`;
    if (seen.has(dedupeKey)) continue;
    seen.add(dedupeKey);
    relations.push({
      key: link.target,
      name: link.label ?? link.target,
      type: null,
      path: null,
      resolved: false,
    });
  }

  return relations;
}

import { useState, useEffect, useRef } from "react";
import { Link } from "react-router-dom";
import { searchEntities } from "@/api/graph";
import type { SearchResult } from "@/api/types";
import { Icon } from "@/components/atoms/Icon";
import { cn, encodePathSegment } from "@/lib/utils";
import { useAppLanguage } from "@/hooks/useAppLanguage";

// ---------------------------------------------------------------------------
// Module-level cache — survives across re-renders within the same page load.
// Each unique (world, target) pair is resolved once via the search API.
// The resolved entry keeps the entity's visible name so a stem target
// (`[[el-muelle-alto|El Muelle Alto]]`) still navigates to the entity page.
// ---------------------------------------------------------------------------
interface ResolvedEntry {
  alive: boolean;
  /** Resolved entity name when alive; the raw target when dead. */
  name: string;
  /** World-relative ficha path when alive (e.g. `personajes/ilse-farera.md`). */
  path: string | null;
}

const resolveCache = new Map<string, ResolvedEntry>();
const pendingCache = new Map<string, Promise<void>>();

function cacheKey(mundo: string, target: string): string {
  return `${mundo}\u0000${target}`;
}

function normalizeLookup(value: string): string {
  return value.toLowerCase().replace(/_/g, " ").trim();
}

function entityStem(path: string): string {
  return path.split("/").pop()?.replace(/\.md$/i, "") ?? "";
}

/**
 * Pick the destination entity for a wikilink target. Prefers an exact match
 * on the entity name or filename stem (the indexer resolution contract);
 * falls back to the first search hit to keep legacy prefix matching working.
 */
function pickResult(
  results: SearchResult[],
  target: string,
): SearchResult | undefined {
  const wanted = normalizeLookup(target);
  return (
    results.find(
      (result) =>
        normalizeLookup(result.name) === wanted ||
        normalizeLookup(entityStem(result.path)) === wanted,
    ) ?? results[0]
  );
}

interface WikiLinkProps {
  /**
   * The wikilink target: an entity name (`[[Kaelen]]`) or a filename stem
   * (`[[el-muelle-alto|El Muelle Alto]]`). Resolution and navigation use it.
   */
  name: string;
  /** Visible label (`label` of `[[target|label]]`); defaults to `name`. */
  label?: string;
  /** Current world name for constructing entity URLs */
  mundo: string;
}

/**
 * Renders a wikilink with dead/alive detection.
 *
 * **Alive** (entity exists): blue, clickable Link to
 * `/wiki/:mundo/<resolved ficha path>` (the central editor, not the legacy
 * entity page) showing the label.
 * **Dead** (entity not found): grey strikethrough label + "Crear" button
 * navigating to the entity page for the target.
 * **Resolving**: plain text while the search API call is in flight.
 *
 * Resolution uses a per-page-load cache keyed by world + target. On cache
 * miss, a single `searchEntities()` call resolves the target asynchronously.
 * Concurrent requests for the same target are deduplicated via a pending map.
 */
export function WikiLink({ name, label, mundo }: WikiLinkProps) {
  const { t } = useAppLanguage();
  const display = label ?? name;
  const key = cacheKey(mundo, name);
  const cached = resolveCache.get(key) ?? null;
  const [resolved, setResolved] = useState<{
    key: string;
    entry: ResolvedEntry;
  } | null>(cached ? { key, entry: cached } : null);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;

    const stored = resolveCache.get(key);
    if (stored) {
      setResolved({ key, entry: stored });
      return () => {
        mountedRef.current = false;
      };
    }

    const pending = pendingCache.get(key);
    const promise =
      pending ??
      searchEntities(mundo, name)
        .then((results) => {
          const hit = pickResult(results, name);
          const entry: ResolvedEntry = hit
            ? { alive: true, name: hit.name, path: hit.path || null }
            : { alive: false, name, path: null };
          resolveCache.set(key, entry);
          if (mountedRef.current) setResolved({ key, entry });
        })
        .catch(() => {
          // On error, treat as dead (graceful degradation)
          const entry: ResolvedEntry = { alive: false, name, path: null };
          resolveCache.set(key, entry);
          if (mountedRef.current) setResolved({ key, entry });
        })
        .finally(() => {
          pendingCache.delete(key);
        });

    if (!pending) {
      pendingCache.set(key, promise);
    } else {
      void promise.then(() => {
        const entry = resolveCache.get(key);
        if (mountedRef.current && entry) setResolved({ key, entry });
      });
    }

    return () => {
      mountedRef.current = false;
    };
  }, [key, mundo, name]);

  const entry =
    resolved && resolved.key === key ? resolved.entry : cached;

  // Alive links open the resolved ficha in the central editor by its
  // world-relative path, staying on the same file-tree + viewer surface.
  // Dead links keep the raw wikilink target on the entity route so "Crear"
  // creates the ficha the link expects.
  const encodedTarget = name
    .split("/")
    .map((s) => encodeURIComponent(s))
    .join("/");
  const entityUrl = `/wiki/${encodeURIComponent(mundo)}/entity/${encodedTarget}`;
  const editorUrl =
    entry?.alive && entry.path
      ? `/wiki/${encodeURIComponent(mundo)}/${encodePathSegment(entry.path)}`
      : entityUrl;

  // --- Resolving state ---
  if (entry === null) {
    return (
      <span className="text-muted" title={t("wikiLink.resolving", { name: display })}>
        {display}
      </span>
    );
  }

  // --- Alive state ---
  if (entry.alive) {
    return (
      <Link
        to={editorUrl}
        className={cn(
          "text-action hover:text-action-hover",
          "underline underline-offset-2 decoration-action/40 hover:decoration-action-hover",
          "transition-colors",
        )}
      >
        {display}
      </Link>
    );
  }

  // --- Dead state ---
  return (
    <span className="inline-flex items-center gap-1">
      <span className="text-muted line-through">{display}</span>
      <Link
        to={entityUrl}
        className={cn(
          "ml-1 inline-flex items-center gap-0.5",
          "rounded bg-surface-raised px-1.5 py-0.5",
          "text-xs text-action no-underline",
          "hover:bg-surface-hover transition-colors",
        )}
        title={t("wikiLink.createTitle", { name: display })}
      >
        <Icon name="plus" size={10} />
        {t("wikiLink.create")}
      </Link>
    </span>
  );
}

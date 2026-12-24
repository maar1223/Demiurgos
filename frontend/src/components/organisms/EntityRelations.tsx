import { Link } from "react-router-dom";
import { useGraphEntities } from "@/hooks/useGraphEntities";
import {
  deriveEntityRelations,
  findCurrentEntity,
  type ResolvedRelation,
} from "@/lib/entityRelations";
import { useAppLanguage } from "@/hooks/useAppLanguage";
import { useFichaHistory } from "@/hooks/useFichaHistory";
import { Icon } from "@/components/atoms/Icon";
import { Spinner } from "@/components/atoms/Spinner";
import { ErrorBanner } from "@/components/organisms/ErrorBanner";
import { cn, encodePathSegment } from "@/lib/utils";

interface EntityRelationsProps {
  /** Current world name. */
  mundo: string;
  /** World-relative path of the current ficha (preferred match). */
  entityPath?: string;
  /** Display name / canonical id fallback (entity view). */
  entityName?: string;
  /** Changing token triggers a refetch (e.g. file revision after save). */
  refreshKey?: string | number;
}

function capitalize(value: string): string {
  if (!value) return value;
  return value.charAt(0).toUpperCase() + value.slice(1);
}

/**
 * Read-only "Relaciones de esta ficha" block for the Relaciones sidebar tab.
 *
 * Derives the outgoing relations from the graph (frontmatter `relaciones:`
 * union body `[[wikilinks]]`, deduped by destination entity). Resolved
 * destinations link to their ficha in the central editor by world-relative
 * path; unresolved keys stay muted and non-clickable so the panel never
 * offers broken links.
 */
export function EntityRelations({
  mundo,
  entityPath,
  entityName,
  refreshKey,
}: EntityRelationsProps) {
  const { t } = useAppLanguage();
  const { canBack, canForward, goBack, goForward } = useFichaHistory();
  const { entities, isLoading, error, mutate } = useGraphEntities(
    mundo,
    refreshKey,
  );
  const current = findCurrentEntity(entities, {
    path: entityPath,
    name: entityName,
  });
  const relations = deriveEntityRelations(entities, current);

  return (
    <section
      className="flex min-h-0 shrink-0 flex-col"
      aria-label={t("relations.title")}
      data-testid="entity-relations"
    >
      <div className="px-3 pt-2 pb-2">
        <p className="text-xs font-medium uppercase tracking-wider text-muted">
          {t("relations.title")}
        </p>
        {/* Ficha history chips — same bronze navigation vocabulary as the
            breadcrumb, with the label visible so the affordance is not a
            guessing game. */}
        <div className="mt-2 grid grid-cols-2 gap-2">
          <button
            type="button"
            onClick={goBack}
            disabled={!canBack}
            aria-label={t("relations.back")}
            title={t("relations.back")}
            className={cn(
              "inline-flex h-8 items-center justify-center gap-1.5 rounded-full border px-3",
              "text-small font-medium transition-colors",
              "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-action/50",
              canBack
                ? "border-action/40 bg-action/10 text-action hover:border-action/70 hover:bg-action/20"
                : "cursor-not-allowed border-edge/60 bg-surface-raised/30 text-muted/50",
            )}
          >
            <Icon name="chevron-left" size={14} />
            <span>{t("relations.backShort")}</span>
          </button>
          <button
            type="button"
            onClick={goForward}
            disabled={!canForward}
            aria-label={t("relations.forward")}
            title={t("relations.forward")}
            className={cn(
              "inline-flex h-8 items-center justify-center gap-1.5 rounded-full border px-3",
              "text-small font-medium transition-colors",
              "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-action/50",
              canForward
                ? "border-action/40 bg-action/10 text-action hover:border-action/70 hover:bg-action/20"
                : "cursor-not-allowed border-edge/60 bg-surface-raised/30 text-muted/50",
            )}
          >
            <span>{t("relations.forwardShort")}</span>
            <Icon name="chevron-right" size={14} />
          </button>
        </div>
      </div>

      {isLoading ? (
        <div className="flex justify-center py-4">
          <Spinner size="sm" />
        </div>
      ) : error ? (
        <div className="px-3 py-2">
          <ErrorBanner
            message={error.message || t("relations.error")}
            onRetry={() => mutate()}
          />
        </div>
      ) : relations.length === 0 ? (
        <p className="px-3 pb-3 text-small text-muted">{t("relations.empty")}</p>
      ) : (
        <ul className="max-h-56 space-y-1 overflow-y-auto px-2 pb-2">
          {relations.map((relation) => (
            <RelationItem
              key={relation.resolved ? relation.path : `raw:${relation.key}`}
              relation={relation}
              mundo={mundo}
            />
          ))}
        </ul>
      )}
    </section>
  );
}

interface RelationItemProps {
  relation: ResolvedRelation;
  mundo: string;
}

function RelationItem({ relation, mundo }: RelationItemProps) {
  const { t } = useAppLanguage();
  const rowClass = cn(
    "flex items-center gap-2 rounded px-2 py-1.5 text-small",
    relation.resolved
      ? "text-primary hover:bg-surface-hover/50 transition-colors"
      : "text-muted",
  );

  if (!relation.resolved || !relation.path) {
    return (
      <li>
        <div className={rowClass} title={t("relations.unresolved")}>
          <Icon name="file" size={12} className="shrink-0 text-muted" />
          <span className="flex-1 truncate">{relation.name}</span>
          <span className="shrink-0 rounded bg-surface-raised px-1.5 py-0.5 text-xs text-muted">
            {t("relations.unresolved")}
          </span>
        </div>
      </li>
    );
  }

  const href = `/wiki/${encodeURIComponent(mundo)}/${encodePathSegment(relation.path)}`;
  return (
    <li>
      <Link to={href} className={cn(rowClass, "group")}>
        <Icon
          name="file"
          size={12}
          className="shrink-0 text-muted group-hover:text-icon-muted"
        />
        <span className="flex-1 truncate">{relation.name}</span>
        {relation.type && (
          <span className="shrink-0 rounded bg-surface-raised px-1.5 py-0.5 text-xs text-muted">
            {capitalize(relation.type)}
          </span>
        )}
      </Link>
    </li>
  );
}

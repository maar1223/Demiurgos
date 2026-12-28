import { Icon } from "@/components/atoms/Icon";
import { useAppLanguage } from "@/hooks/useAppLanguage";
import { useTheme } from "@/hooks/useTheme";
import { cn } from "@/lib/utils";

export type RailItemState = "done" | "current" | "todo" | "configured";

export interface RailItem {
  id: string;
  label: string;
  state: RailItemState;
}

export interface RailGroup {
  title: string;
  items: RailItem[];
}

export interface OnboardingRailProps {
  /** Top progress label, e.g. "Paso 2 de 4". */
  label: string;
  /** Secondary progress caption, e.g. "~3 minutos". */
  sub: string;
  /** Filled width of the progress bar, 0–100. */
  percent: number;
  groups: RailGroup[];
}

/**
 * Onboarding progress rail: brand, progress bar and the always-visible map of
 * required and optional steps. Presentational — the page owns the state.
 */
export function OnboardingRail({ label, sub, percent, groups }: OnboardingRailProps) {
  const { t } = useAppLanguage();
  const { resolvedTheme } = useTheme();
  return (
    <aside
      aria-label={t("onboarding.rail.aria")}
      className={cn(
        "flex flex-col gap-4 border-b border-edge bg-surface px-4 py-4",
        "md:sticky md:top-0 md:h-screen md:gap-6 md:overflow-y-auto md:border-b-0 md:border-r md:px-5 md:py-6",
      )}
    >
      <div className="flex items-center gap-2.5">
        <img
          src={resolvedTheme === "dark" ? "/favicon-dark.svg" : "/favicon-light.svg"}
          alt=""
          aria-hidden="true"
          className="h-10 w-10 shrink-0"
        />
        <div>
          <div className="font-heading text-h4 font-bold leading-tight text-primary">
            Demiurgos
          </div>
          <div className="text-xs text-muted">{t("onboarding.rail.brandSub")}</div>
        </div>
      </div>

      <div className="flex flex-col gap-2">
        <div className="flex items-baseline justify-between gap-2">
          <strong className="text-small font-semibold text-primary">{label}</strong>
          <span className="text-xs text-muted">{sub}</span>
        </div>
        <div className="h-1 overflow-hidden rounded-full bg-surface-hover">
          <div
            className="h-full rounded-full bg-action transition-all"
            style={{ width: `${Math.max(0, Math.min(100, percent))}%` }}
          />
        </div>
      </div>

      {groups.map((group) => (
        <div key={group.title}>
          <div className="mb-2 text-xs font-bold uppercase tracking-widest text-muted">
            {group.title}
          </div>
          <ol className="flex flex-col gap-0.5">
            {group.items.map((item) => (
              <li
                key={item.id}
                className={cn(
                  "flex items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-small",
                  item.state === "current" &&
                    "border border-edge bg-surface-raised font-semibold text-primary",
                  (item.state === "done" || item.state === "configured") && "text-primary",
                  item.state === "todo" && "text-muted",
                )}
              >
                <span
                  className={cn(
                    "flex h-5 w-5 shrink-0 items-center justify-center rounded-full border",
                    item.state === "current" && "border-action bg-action/10 text-action",
                    (item.state === "done" || item.state === "configured") &&
                      "border-status-success bg-status-success/10 text-status-success",
                    item.state === "todo" && "border-edge text-transparent",
                  )}
                >
                  {(item.state === "done" || item.state === "configured") && (
                    <Icon name="check" size={12} />
                  )}
                </span>
                <span className="min-w-0 flex-1 truncate">{item.label}</span>
                {item.state === "configured" && (
                  <span className="shrink-0 text-xs font-bold uppercase text-status-success">
                    {t("onboarding.rail.readyTag")}
                  </span>
                )}
              </li>
            ))}
          </ol>
        </div>
      ))}

      <p className="mt-auto hidden items-start gap-2 border-t border-edge pt-3.5 text-xs text-muted md:flex">
        <Icon name="save" size={15} className="mt-0.5 shrink-0" />
        <span>{t("onboarding.rail.note")}</span>
      </p>
    </aside>
  );
}

import { useEffect, useRef, useState, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { getContentRoot } from "@/api/contentRoot";
import { getLocale } from "@/api/config";
import { getReadiness } from "@/api/onboarding";
import { listWorlds } from "@/api/wiki";
import type { CardState, LocaleSettings, ReadinessSnapshot } from "@/api/types";
import { Button } from "@/components/atoms/Button";
import { Icon, type IconName } from "@/components/atoms/Icon";
import { cardLabel, cardState } from "@/pages/ConfigurationCenter";
import { regionLabel } from "@/lib/regionOptions";
import { getCurrentWorld } from "@/lib/currentWorld";
import { useAppLanguage } from "@/hooks/useAppLanguage";
import { cn } from "@/lib/utils";

export interface OptionalStatus {
  assistant: boolean;
  telegram: boolean;
  backup: boolean;
}

export interface OnboardingSummaryProps {
  /** World created or imported in this session, when known. */
  createdWorld?: string | null;
  /** Username created in this session, when known. */
  username?: string | null;
  onEnterWorld: (worldName: string | null) => void;
  /** Mirrors the optional card states so the rail can show them. */
  onOptionalStatus?: (status: OptionalStatus) => void;
}

interface OptionalItem {
  id: keyof OptionalStatus;
  cardKey: string;
  titleKey: "onboarding.summary.optional.assistant.title" | "onboarding.summary.optional.telegram.title" | "onboarding.summary.optional.backup.title";
  descKey: "onboarding.summary.optional.assistant.desc" | "onboarding.summary.optional.telegram.desc" | "onboarding.summary.optional.backup.desc";
  icon: IconName;
  to: string;
}

const OPTIONAL_ITEMS: readonly OptionalItem[] = [
  {
    id: "assistant",
    cardKey: "assistant",
    titleKey: "onboarding.summary.optional.assistant.title",
    descKey: "onboarding.summary.optional.assistant.desc",
    icon: "demiurgos",
    to: "/perfil?tab=conexiones",
  },
  {
    id: "telegram",
    cardKey: "telegram",
    titleKey: "onboarding.summary.optional.telegram.title",
    descKey: "onboarding.summary.optional.telegram.desc",
    icon: "corner-up-right",
    to: "/perfil?tab=conexiones",
  },
  {
    id: "backup",
    cardKey: "backup",
    titleKey: "onboarding.summary.optional.backup.title",
    descKey: "onboarding.summary.optional.backup.desc",
    icon: "save",
    to: "/perfil?tab=respaldo",
  },
];

/**
 * Onboarding terminal screen ("Lo esencial está listo"): separates the
 * required setup (4 of 4) from the optional capabilities (X of 3) and turns
 * each optional item into a direct entry to its Profile configuration section
 * (OC12: capabilities resume from the Configuration Center, never by replaying
 * onboarding). Card states come from GET /api/onboarding/readiness and are
 * rendered through the honest `cardState`/`cardLabel` helpers.
 */
export function OnboardingSummary({
  createdWorld,
  username,
  onEnterWorld,
  onOptionalStatus,
}: OnboardingSummaryProps) {
  const { t } = useAppLanguage();
  const navigate = useNavigate();
  const [locale, setLocale] = useState<LocaleSettings | null>(null);
  const [folderPath, setFolderPath] = useState<string | null>(null);
  const [worlds, setWorlds] = useState<string[]>([]);
  const [readiness, setReadiness] = useState<ReadinessSnapshot | null>(null);
  const optionalStatusRef = useRef(onOptionalStatus);
  optionalStatusRef.current = onOptionalStatus;

  useEffect(() => {
    let alive = true;
    void Promise.allSettled([
      getLocale(),
      getContentRoot(),
      listWorlds(),
      getReadiness(),
    ]).then(([localeResult, rootResult, worldsResult, readinessResult]) => {
      if (!alive) return;
      if (localeResult.status === "fulfilled" && localeResult.value) {
        setLocale(localeResult.value);
      }
      if (rootResult.status === "fulfilled" && rootResult.value) {
        setFolderPath(rootResult.value.path);
      }
      if (worldsResult.status === "fulfilled" && Array.isArray(worldsResult.value)) {
        setWorlds(worldsResult.value.map((world) => world.name));
      }
      if (readinessResult.status === "fulfilled" && readinessResult.value) {
        const snapshot = readinessResult.value;
        setReadiness(snapshot);
        const cards = snapshot.cards ?? {};
        const status: OptionalStatus = {
          assistant: cardState(cards, "assistant") === "configured",
          telegram: cardState(cards, "telegram") === "configured",
          backup: cardState(cards, "backup") === "configured",
        };
        optionalStatusRef.current?.(status);
      }
    });
    return () => {
      alive = false;
    };
  }, []);

  const cards: Record<string, CardState> = readiness?.cards ?? {};
  const configuredCount = OPTIONAL_ITEMS.filter(
    (item) => cardState(cards, item.cardKey) === "configured",
  ).length;
  const pendingCount = OPTIONAL_ITEMS.length - configuredCount;
  const activeWorld = getCurrentWorld();
  const worldName =
    createdWorld ||
    (activeWorld && worlds.includes(activeWorld) ? activeWorld : worlds[0]) ||
    null;
  const unavailable = t("onboarding.summary.valueUnavailable");

  const localeLine = (() => {
    if (!locale) return unavailable;
    const lang = locale.ui === "en" ? "English" : "Español";
    const parts = [lang];
    if (locale.region) {
      parts.push(regionLabel(locale.region.toUpperCase(), locale.ui === "en" ? "en" : "es"));
    }
    parts.push(locale.iana_timezone);
    return parts.join(" · ");
  })();

  function requiredRow(icon: IconName, title: string, sub: ReactNode) {
    return (
      <li className="flex items-center gap-3 border-t border-edge py-2.5 first:border-t-0">
        <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-status-success/10 text-status-success">
          <Icon name={icon} size={16} />
        </span>
        <div className="min-w-0 flex-1">
          <div className="text-small font-semibold text-primary">{title}</div>
          <div className="text-small text-muted">{sub}</div>
        </div>
        <span className="shrink-0 rounded-full border border-status-success bg-status-success/10 px-2.5 py-0.5 text-xs font-semibold text-status-success">
          {t("onboarding.summary.ready")}
        </span>
      </li>
    );
  }

  return (
    <div>
      <p className="mb-3 flex items-center gap-2 text-xs font-semibold uppercase tracking-widest text-action">
        <span className="h-1.5 w-1.5 rounded-full bg-action" aria-hidden="true" />
        {t("onboarding.summary.eyebrow")}
      </p>
      <h1 className="font-heading text-h2 text-primary">{t("onboarding.summary.title")}</h1>
      <p className="mt-2.5 max-w-[62ch] text-body text-muted">
        {t("onboarding.summary.intro")}
      </p>

      <div className="mt-6 rounded-xl border border-edge bg-surface-raised p-4 shadow-sm">
        <div className="flex flex-wrap gap-2">
          <span className="inline-flex items-center rounded-full border border-status-success bg-status-success/10 px-3 py-1 text-small font-semibold text-status-success">
            {t("onboarding.summary.requiredPill")}
          </span>
          <span
            className={cn(
              "inline-flex items-center rounded-full border px-3 py-1 text-small font-semibold",
              pendingCount > 0
                ? "border-action/40 bg-action/10 text-action"
                : "border-status-success bg-status-success/10 text-status-success",
            )}
          >
            {t("onboarding.summary.optionalPill", {
              configured: configuredCount,
              total: OPTIONAL_ITEMS.length,
            })}
          </span>
        </div>
        <p className="mt-2 text-small text-muted">
          {pendingCount > 0
            ? t("onboarding.summary.pendingNote")
            : t("onboarding.summary.completeNote")}
        </p>
      </div>

      <section className="mt-4 rounded-xl border border-edge bg-surface-raised p-5 shadow-sm">
        <h2 className="mb-3 font-heading text-body font-semibold text-primary">
          {t("onboarding.summary.requiredHeading")}
        </h2>
        <ul>
          {requiredRow("world", t("onboarding.summary.localeRow"), localeLine)}
          {requiredRow(
            "avatar",
            t("onboarding.summary.accountRow"),
            username
              ? t("onboarding.summary.accountUsername", { username })
              : t("onboarding.summary.accountCreated"),
          )}
          {requiredRow(
            "folder",
            t("onboarding.summary.folderRow"),
            <code className="font-mono">{folderPath ?? unavailable}</code>,
          )}
          {requiredRow(
            "markdown",
            t("onboarding.summary.worldRow"),
            worldName
              ? `${worldName} · ${t("onboarding.summary.worldReady")}`
              : unavailable,
          )}
        </ul>
      </section>

      <section
        aria-label={t("onboarding.summary.optionalAria")}
        className="mt-4 rounded-xl border border-edge bg-surface-raised p-5 shadow-sm"
      >
        <h2 className="mb-3 flex flex-wrap items-baseline gap-2.5 font-heading text-body font-semibold text-primary">
          {t("onboarding.summary.optionalHeading")}
          <span className="text-xs font-normal text-muted">
            {t("onboarding.summary.optionalSub")}
          </span>
        </h2>
        <ul>
          {OPTIONAL_ITEMS.map((item) => {
            const state = cardState(cards, item.cardKey);
            const configured = state === "configured";
            const label = cardLabel(item.cardKey, state, t);
            return (
              <li
                key={item.id}
                className="flex items-center gap-3 border-t border-edge py-2.5 first:border-t-0"
              >
                <span
                  className={cn(
                    "flex h-8 w-8 shrink-0 items-center justify-center rounded-lg",
                    configured
                      ? "bg-status-success/10 text-status-success"
                      : "bg-action/10 text-action",
                  )}
                >
                  <Icon name={item.icon} size={16} />
                </span>
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2 text-small font-semibold text-primary">
                    {t(item.titleKey)}
                    <span
                      className={cn(
                        "rounded-full border px-2 py-0.5 text-xs font-semibold",
                        configured
                          ? "border-status-success bg-status-success/10 text-status-success"
                          : "border-edge text-muted",
                      )}
                    >
                      {label}
                    </span>
                  </div>
                  <p className="text-small text-muted">{t(item.descKey)}</p>
                </div>
                <div className="shrink-0">
                  <Button
                    type="button"
                    size="sm"
                    variant={configured ? "ghost" : "secondary"}
                    onClick={() => navigate(item.to)}
                  >
                    {configured
                      ? t("onboarding.summary.review")
                      : t("onboarding.summary.configureNow")}
                  </Button>
                </div>
              </li>
            );
          })}
        </ul>
      </section>

      <div className="mt-5 flex justify-end">
        <Button type="button" onClick={() => onEnterWorld(worldName)}>
          {t("onboarding.summary.enterWorld")}
          <Icon name="chevron-right" size={16} />
        </Button>
      </div>
    </div>
  );
}

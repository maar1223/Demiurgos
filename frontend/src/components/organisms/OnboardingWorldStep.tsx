import { FormEvent, useState } from "react";
import { Button } from "@/components/atoms/Button";
import { Icon } from "@/components/atoms/Icon";
import { PackageImportPanel } from "@/components/organisms/PackageImportPanel";
import { useAppLanguage } from "@/hooks/useAppLanguage";
import { cn } from "@/lib/utils";

export interface OnboardingWorldStepProps {
  worldName: string;
  onWorldName: (value: string) => void;
  loreSkeleton: boolean;
  onLoreSkeleton: (value: boolean) => void;
  busy: boolean;
  error: unknown;
  onSubmit: (event: FormEvent) => void;
  onOpenImported: (name: string) => void;
  /** Returns to the previous step (content folder) to review or change it. */
  onBack?: () => void;
}

function slugify(value: string): string {
  return value
    .toLowerCase()
    .trim()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
}

/**
 * Onboarding step 4: the first world. Creating a new world and importing a
 * world package have equal hierarchy (two decision cards); the Lore structure
 * is explained in plain language; the created/imported world leads to the
 * summary screen.
 */
export function OnboardingWorldStep({
  worldName,
  onWorldName,
  loreSkeleton,
  onLoreSkeleton,
  busy,
  error,
  onSubmit,
  onOpenImported,
  onBack,
}: OnboardingWorldStepProps) {
  const { t } = useAppLanguage();
  const [mode, setMode] = useState<"create" | "import">("create");
  const previewSlug = slugify(worldName) || "mi-mundo";

  return (
    <div>
      <p className="mb-3 flex items-center gap-2 text-xs font-semibold uppercase tracking-widest text-action">
        <span className="h-1.5 w-1.5 rounded-full bg-action" aria-hidden="true" />
        {t("onboarding.world.eyebrow")}
      </p>
      <h1 className="font-heading text-h2 text-primary">{t("onboarding.world.title")}</h1>
      <p className="mt-2.5 max-w-[62ch] text-body text-muted">
        {t("onboarding.world.intro")}
      </p>

      <div
        role="radiogroup"
        aria-label={t("onboarding.world.modeAria")}
        className="mt-6 grid gap-3 tablet:grid-cols-2 desktop:grid-cols-2"
      >
        <label
          className={cn(
            "relative flex cursor-pointer flex-col gap-1 rounded-xl border p-4 transition-colors",
            mode === "create"
              ? "border-action bg-action/10 ring-1 ring-action/40"
              : "border-edge bg-surface-raised hover:border-muted",
          )}
        >
          <input
            type="radio"
            name="onboarding-world-mode"
            value="create"
            checked={mode === "create"}
            onChange={() => setMode("create")}
            className="sr-only"
          />
          <span className="mb-1 inline-flex h-8 w-8 items-center justify-center rounded-lg bg-action/10 text-action">
            <Icon name="world" size={18} />
          </span>
          <span className="font-heading text-body font-semibold text-primary">
            {t("onboarding.world.createTitle")}
          </span>
          <span className="text-small text-muted">{t("onboarding.world.createDesc")}</span>
        </label>
        <label
          className={cn(
            "relative flex cursor-pointer flex-col gap-1 rounded-xl border p-4 transition-colors",
            mode === "import"
              ? "border-action bg-action/10 ring-1 ring-action/40"
              : "border-edge bg-surface-raised hover:border-muted",
          )}
        >
          <input
            type="radio"
            name="onboarding-world-mode"
            value="import"
            checked={mode === "import"}
            onChange={() => setMode("import")}
            className="sr-only"
          />
          <span className="mb-1 inline-flex h-8 w-8 items-center justify-center rounded-lg bg-action/10 text-action">
            <Icon name="package" size={18} />
          </span>
          <span className="font-heading text-body font-semibold text-primary">
            {t("onboarding.world.importCardTitle")}
          </span>
          <span className="text-small text-muted">{t("onboarding.world.importCardDesc")}</span>
        </label>
      </div>

      {mode === "create" ? (
        <form
          onSubmit={onSubmit}
          className="mt-4 rounded-xl border border-edge bg-surface-raised p-5 shadow-sm"
        >
          <label htmlFor="onboarding-world-name" className="flex flex-col gap-1.5">
            <span className="text-small font-semibold text-primary">
              {t("onboarding.world.name")}
            </span>
            <input
              id="onboarding-world-name"
              value={worldName}
              onChange={(event) => onWorldName(event.target.value)}
              required
              className="rounded-lg border border-edge bg-surface px-3 py-2 text-body text-primary placeholder:text-muted focus:border-icon-muted focus:outline-none"
              placeholder={t("onboarding.world.namePlaceholder")}
            />
          </label>
          <p className="mt-2 text-small text-muted">
            {t("onboarding.world.slugHelp", { slug: previewSlug })}
          </p>

          <label className="mt-3 flex cursor-pointer items-center gap-2.5 text-small text-primary">
            <input
              type="checkbox"
              checked={loreSkeleton}
              onChange={(event) => onLoreSkeleton(event.target.checked)}
              className="h-4 w-4 accent-action"
            />
            <span>{t("onboarding.world.loreSkeleton")}</span>
          </label>
          <details className="mt-2 text-small text-muted">
            <summary className="cursor-pointer font-semibold text-action">
              {t("onboarding.world.loreDetailsSummary")}
            </summary>
            <p className="mt-2">{t("onboarding.world.loreDetailsBody")}</p>
          </details>

          {!!error && (
            <p className="mt-4 text-small text-status-error" role="alert">
              {error instanceof Error ? error.message : t("onboarding.world.createError")}
            </p>
          )}

          <div className="mt-5 flex items-center justify-between gap-2">
            {onBack ? (
              <Button type="button" variant="ghost" onClick={onBack}>
                <Icon name="chevron-left" size={16} />
                {t("common.back")}
              </Button>
            ) : (
              <span />
            )}
            <Button type="submit" disabled={busy || !worldName.trim()}>
              {busy ? t("common.creating") : t("onboarding.world.create")}
            </Button>
          </div>
        </form>
      ) : (
        <>
          <section className="mt-4 rounded-xl border border-edge bg-surface-raised p-5 shadow-sm">
            <PackageImportPanel
              existingWorldNames={[]}
              currentWorld={null}
              triggerLabel={t("onboarding.world.importPackage")}
              onOpenImported={onOpenImported}
              autoOpenOnSuccess
            />
          </section>
          {onBack && (
            <div className="mt-4">
              <Button type="button" variant="ghost" onClick={onBack}>
                <Icon name="chevron-left" size={16} />
                {t("common.back")}
              </Button>
            </div>
          )}
        </>
      )}
    </div>
  );
}

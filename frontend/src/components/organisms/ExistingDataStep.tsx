import { useState } from "react";
import { answerExistingData } from "@/api/onboarding";
import type { ExistingDataStatus } from "@/api/types";
import { Button } from "@/components/atoms/Button";
import { ContentFolderStep } from "@/components/organisms/ContentFolderStep";
import { useAppLanguage } from "@/hooks/useAppLanguage";

/**
 * Existing-data gate (reinstall question): shown before the onboarding wizard
 * when the data root already holds worlds and this machine (fresh local state)
 * never answered what to do with them.
 *
 * Two choices:
 *  - "Use these data": acknowledges and opens the app with the existing
 *    worlds; nothing is moved or deleted.
 *  - "Start fresh in another folder": acknowledges, then reuses the existing
 *    content-folder step (pointer change + restart). The old folder is never
 *    deleted from here.
 */
export function ExistingDataStep({
  existingData,
  onUsed,
}: {
  existingData: ExistingDataStatus;
  onUsed: () => void;
}) {
  const { language, t } = useAppLanguage();
  const [stage, setStage] = useState<"choose" | "pick">("choose");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const path = existingData.path ?? t("profile.uninstall.dataFallback");
  const formattedDate = (() => {
    if (!existingData.last_activity) return null;
    const parsed = new Date(existingData.last_activity);
    if (Number.isNaN(parsed.getTime())) return existingData.last_activity;
    return parsed.toLocaleDateString(language === "en" ? "en-US" : "es-AR");
  })();

  const choose = async (choice: "use" | "new_folder") => {
    setBusy(true);
    setError(null);
    try {
      await answerExistingData(choice);
      if (choice === "use") {
        onUsed();
      } else {
        setStage("pick");
      }
    } catch (cause: unknown) {
      setError(
        cause instanceof Error ? cause.message : t("onboarding.existing.error"),
      );
    } finally {
      setBusy(false);
    }
  };

  if (stage === "pick") {
    return (
      <div className="mt-8">
        <p className="mb-4 text-small text-secondary" data-testid="existing-pick-intro">
          {t("onboarding.existing.pickIntro")}
        </p>
        <ContentFolderStep onDone={onUsed} />
      </div>
    );
  }

  return (
    <div
      className="mt-8 rounded-lg border border-edge bg-surface-raised p-6"
      data-testid="existing-data-step"
    >
      <h2 className="font-heading text-h4 text-primary">
        {t("onboarding.existing.title")}
      </h2>
      <p className="mt-2 text-small text-secondary">
        {t("onboarding.existing.intro")}
      </p>

      <div className="mt-4 rounded-lg border border-edge bg-surface/50 p-3">
        <p className="break-all font-mono text-small text-primary" data-testid="existing-path">
          {path}
        </p>
        <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-small text-secondary">
          <span data-testid="existing-worlds">
            {t("onboarding.existing.worlds", { count: existingData.worlds })}
          </span>
          {existingData.ideas > 0 && (
            <span data-testid="existing-ideas">
              {t("onboarding.existing.ideas", { count: existingData.ideas })}
            </span>
          )}
          {formattedDate && (
            <span data-testid="existing-last-activity">
              {t("onboarding.existing.lastActivity", { date: formattedDate })}
            </span>
          )}
        </div>
      </div>

      {error && (
        <p
          role="alert"
          className="mt-3 rounded-lg border border-status-error/30 bg-status-error/10 px-3 py-2 text-small text-status-error"
        >
          {error}
        </p>
      )}

      <div className="mt-5 grid gap-3 sm:grid-cols-2">
        <div className="rounded-lg border border-edge bg-surface/50 p-4">
          <h3 className="font-heading text-body text-primary">
            {t("onboarding.existing.useTitle")}
          </h3>
          <p className="mt-1 text-small text-secondary">
            {t("onboarding.existing.useDesc")}
          </p>
          <div className="mt-3">
            <Button
              variant="primary"
              size="sm"
              disabled={busy}
              onClick={() => void choose("use")}
              data-testid="existing-use"
            >
              {t("onboarding.existing.useTitle")}
            </Button>
          </div>
        </div>
        <div className="rounded-lg border border-edge bg-surface/50 p-4">
          <h3 className="font-heading text-body text-primary">
            {t("onboarding.existing.newTitle")}
          </h3>
          <p className="mt-1 text-small text-secondary">
            {t("onboarding.existing.newDesc")}
          </p>
          <div className="mt-3">
            <Button
              variant="secondary"
              size="sm"
              disabled={busy}
              onClick={() => void choose("new_folder")}
              data-testid="existing-new-folder"
            >
              {t("onboarding.existing.newTitle")}
            </Button>
          </div>
        </div>
      </div>

      <p className="mt-4 text-small text-muted">{t("onboarding.existing.note")}</p>
    </div>
  );
}

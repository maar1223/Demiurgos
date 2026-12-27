import type { AssistantModelOption } from "@/api/types";
import { Button } from "@/components/atoms/Button";
import { Spinner } from "@/components/atoms/Spinner";
import {
  inputClass,
  labelClass,
  modelDescription,
} from "@/components/organisms/assistantSettingsShared";
import { useAppLanguage } from "@/hooks/useAppLanguage";

export interface AssistantModelStepProps {
  /** The connection step completed, so discovery is unlocked. */
  validated: boolean;
  /** A validated connection backed by an already-stored key. */
  usingStoredKey: boolean;
  /** The provider catalog is being fetched automatically. */
  discovering: boolean;
  error: string | null;
  models: AssistantModelOption[];
  selectedModel: AssistantModelOption | null;
  manualModelId: string;
  onManualModelIdChange: (value: string) => void;
  onRetryDiscover: () => void;
  onSelectModel: (id: string) => void;
  onUseManualModel: () => void;
}

/**
 * Step 2 — the provider catalog is discovered automatically on arrival and the
 * author chooses a model from it, with a manual-ID fallback for providers whose
 * discovery endpoint is unavailable. The retry affordance only appears after a
 * real discovery failure.
 */
export function AssistantModelStep({
  validated,
  usingStoredKey,
  discovering,
  error,
  models,
  selectedModel,
  manualModelId,
  onManualModelIdChange,
  onRetryDiscover,
  onSelectModel,
  onUseManualModel,
}: AssistantModelStepProps) {
  const { t } = useAppLanguage();
  // The active model is always selectable, even when the server catalog does
  // not list it (the live Zen Go catalog drifts from the bundled one).
  const options =
    selectedModel && selectedModel.id && !models.some((model) => model.id === selectedModel.id)
      ? [selectedModel, ...models]
      : models;

  return (
    <section>
      <h4 className="font-heading text-body text-primary">
        {t("assistantSettings.model")}
      </h4>

      {!validated ? (
        <p className="text-small text-muted">
          {t("assistantSettings.validateToDiscover")}
        </p>
      ) : (
        <>
          {usingStoredKey && (
            <p className="mb-3 text-small text-muted">
              {t("assistantSettings.usingStoredKey")}
            </p>
          )}
          {discovering ? (
            <p
              className="flex items-center gap-2 text-small text-muted"
              aria-live="polite"
              data-testid="assistant-model-discovering"
            >
              <Spinner size="sm" />
              {t("assistantSettings.discoveringModels")}
            </p>
          ) : (
            error && (
              <div className="text-small text-status-error">
                <p role="alert">{error}</p>
                <Button
                  className="mt-2"
                  variant="secondary"
                  onClick={onRetryDiscover}
                >
                  {t("assistantSettings.retryDiscover")}
                </Button>
              </div>
            )
          )}

          {options.length > 0 && (
            <select
              aria-label={t("assistantSettings.modelAria")}
              className={`${inputClass} mt-3`}
              value={selectedModel?.id ?? ""}
              onChange={(event) => onSelectModel(event.target.value)}
            >
              {options.map((model) => (
                <option key={model.id} value={model.id}>
                  {model.label}
                </option>
              ))}
            </select>
          )}

          <label
            className={`${labelClass} mt-3`}
            htmlFor="assistant-manual-model"
          >
            {t("assistantSettings.manualModelLabel")}
          </label>
          <input
            id="assistant-manual-model"
            className={inputClass}
            value={manualModelId}
            onChange={(event) => onManualModelIdChange(event.target.value)}
            placeholder="model-id"
          />
          <Button
            className="mt-2"
            variant="secondary"
            onClick={onUseManualModel}
          >
            {t("assistantSettings.useManualModel")}
          </Button>

          {selectedModel && (
            <p className="mt-3 text-small text-muted">
              {modelDescription(selectedModel, t)} ·{" "}
              {selectedModel.pricing
                ? t("assistantSettings.pricingReported")
                : t("assistantSettings.pricingUnavailable")}
            </p>
          )}
        </>
      )}
    </section>
  );
}

import { FormEvent } from "react";
import { Button } from "@/components/atoms/Button";
import { Icon } from "@/components/atoms/Icon";
import { SecretInput } from "@/components/molecules/SecretInput";
import { ErrorBanner } from "@/components/organisms/ErrorBanner";
import { authHint } from "@/components/organisms/LocaleForm";
import { useAppLanguage } from "@/hooks/useAppLanguage";

export interface OnboardingAccountStepProps {
  username: string;
  onUsername: (value: string) => void;
  password: string;
  onPassword: (value: string) => void;
  busy: boolean;
  error: unknown;
  onSubmit: (event: FormEvent) => void;
  /** Returns to the previous step (locale) to review or adjust it. */
  onBack?: () => void;
}

/**
 * Onboarding step 2 (R-AC-01): local account creation. The password is
 * optional and carries a reveal (eye) toggle; the recovery words are shown
 * once right after creating the account.
 */
export function OnboardingAccountStep({
  username,
  onUsername,
  password,
  onPassword,
  busy,
  error,
  onSubmit,
  onBack,
}: OnboardingAccountStepProps) {
  const { t } = useAppLanguage();
  const hint = authHint(error, t);
  return (
    <div>
      <p className="mb-3 flex items-center gap-2 text-xs font-semibold uppercase tracking-widest text-action">
        <span className="h-1.5 w-1.5 rounded-full bg-action" aria-hidden="true" />
        {t("onboarding.account.eyebrow")}
      </p>
      <h1 className="font-heading text-h2 text-primary">{t("onboarding.account.title")}</h1>
      <p className="mt-2.5 max-w-[62ch] text-body text-muted">
        {t("onboarding.account.intro")}
      </p>

      <form
        onSubmit={onSubmit}
        className="mt-6 rounded-xl border border-edge bg-surface-raised p-5 shadow-sm"
      >
        <label htmlFor="onboarding-account-username" className="flex flex-col gap-1.5">
          <span className="text-small font-semibold text-primary">
            {t("onboarding.account.username")}
          </span>
          <input
            id="onboarding-account-username"
            value={username}
            onChange={(event) => onUsername(event.target.value)}
            required
            autoComplete="username"
            className="w-full rounded-lg border border-edge bg-surface px-3 py-2 text-body text-primary placeholder:text-muted focus:border-icon-muted focus:outline-none"
            placeholder={t("onboarding.account.usernamePlaceholder")}
          />
        </label>

        <div className="mt-3.5 flex flex-col gap-1.5">
          <label
            htmlFor="onboarding-account-password"
            className="text-small font-semibold text-primary"
          >
            {t("onboarding.account.password")}
          </label>
          <SecretInput
            iconOnly
            id="onboarding-account-password"
            value={password}
            onChange={(event) => onPassword(event.target.value)}
            autoComplete="new-password"
            className="rounded-lg border border-edge bg-surface px-3 py-2 text-body text-primary placeholder:text-muted focus:border-icon-muted focus:outline-none"
            placeholder={t("onboarding.account.passwordPlaceholder")}
          />
          <span className="text-small text-muted">
            {t("onboarding.account.passwordHelp")}
          </span>
        </div>

        <div className="mt-4 flex items-start gap-3 rounded-xl border border-action/40 bg-action/10 p-3">
          <Icon name="save" size={18} className="mt-0.5 shrink-0 text-action" />
          <p className="text-small text-primary">{t("onboarding.account.wordsIntro")}</p>
        </div>

        {hint && (
          <div className="mt-4" role="alert">
            <ErrorBanner message={hint} onRetry={() => undefined} />
          </div>
        )}
        {!!error && !hint && (
          <p className="mt-4 text-small text-status-error" role="alert">
            {error instanceof Error
              ? error.message
              : t("onboarding.account.createError")}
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
          <Button type="submit" disabled={busy || !username.trim()}>
            {busy ? t("common.creating") : t("onboarding.account.create")}
          </Button>
        </div>
      </form>
    </div>
  );
}

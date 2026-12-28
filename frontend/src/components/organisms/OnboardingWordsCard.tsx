import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/atoms/Button";
import { Icon } from "@/components/atoms/Icon";
import { useAppLanguage } from "@/hooks/useAppLanguage";

export interface OnboardingWordsCardProps {
  /** Plaintext recovery words, shown exactly once (S-AC-01a/b). */
  words: string;
  onConfirm: () => void;
}

/**
 * Recovery words step: numbered grid, copy and download actions, and an
 * explicit confirmation checkbox that enables Continue. This is the only
 * irreversible step of onboarding — the server keeps only their hash.
 */
export function OnboardingWordsCard({ words, onConfirm }: OnboardingWordsCardProps) {
  const { t } = useAppLanguage();
  const [saved, setSaved] = useState(false);
  const [copied, setCopied] = useState(false);
  const copyTimer = useRef<number | undefined>(undefined);
  const list = words.split(/\s+/).filter(Boolean);

  useEffect(
    () => () => {
      window.clearTimeout(copyTimer.current);
    },
    [],
  );

  const handleCopy = () => {
    void navigator.clipboard?.writeText(words).then(
      () => {
        setCopied(true);
        window.clearTimeout(copyTimer.current);
        copyTimer.current = window.setTimeout(() => setCopied(false), 1500);
      },
      () => undefined,
    );
  };

  const handleDownload = () => {
    if (typeof URL.createObjectURL !== "function") return;
    const body =
      `${t("onboarding.words.fileTitle")}\n\n` +
      list.map((word, index) => `${index + 1}. ${word}`).join("\n") +
      "\n";
    const blob = new Blob([body], { type: "text/plain" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = "demiurgos-palabras.txt";
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  return (
    <div>
      <p className="mb-3 flex items-center gap-2 text-xs font-semibold uppercase tracking-widest text-action">
        <span className="h-1.5 w-1.5 rounded-full bg-action" aria-hidden="true" />
        {t("onboarding.words.eyebrow")}
      </p>
      <h1 className="font-heading text-h2 text-primary">{t("onboarding.words.title")}</h1>
      <p className="mt-2.5 max-w-[62ch] text-body text-muted">
        {t("onboarding.words.intro")} <strong className="text-primary">{t("onboarding.words.neverAgain")}</strong>
      </p>
      <p className="mt-1 text-small text-muted">{t("onboarding.words.warning")}</p>

      <div className="mt-6 rounded-xl border border-edge bg-surface-raised p-5 shadow-sm">
        <ol
          data-testid="onboarding-words"
          className="grid grid-cols-2 gap-2 tablet:grid-cols-3 desktop:grid-cols-3"
        >
          {list.map((word, index) => (
            <li
              key={`${word}-${index}`}
              className="flex items-center gap-2 rounded-lg border border-edge bg-surface px-3 py-2"
            >
              <span className="min-w-[14px] text-xs tabular-nums text-muted">
                {index + 1}
              </span>
              <span className="font-heading text-body font-semibold text-primary">
                {word}
              </span>
            </li>
          ))}
        </ol>
        <div className="mt-4 flex flex-wrap items-center justify-between gap-2">
          <Button type="button" variant="secondary" size="sm" onClick={handleCopy}>
            <Icon name={copied ? "check" : "copy"} size={16} />
            {copied ? t("onboarding.words.copied") : t("onboarding.words.copy")}
          </Button>
          <Button type="button" variant="secondary" size="sm" onClick={handleDownload}>
            <Icon name="download" size={16} />
            {t("onboarding.words.download")}
          </Button>
        </div>
      </div>

      <label className="mt-4 flex cursor-pointer items-start gap-2.5 rounded-xl border border-edge bg-surface-raised p-3 text-small text-primary">
        <input
          type="checkbox"
          id="onboarding-words-saved"
          checked={saved}
          onChange={(event) => setSaved(event.target.checked)}
          className="mt-0.5 h-4 w-4 accent-action"
        />
        <span>{t("onboarding.words.savedLabel")}</span>
      </label>

      <div className="mt-5 flex justify-end">
        <Button type="button" disabled={!saved} onClick={onConfirm}>
          {t("common.continue")}
          <Icon name="chevron-right" size={16} />
        </Button>
      </div>
    </div>
  );
}

import { FormEvent, useEffect, useState, type ReactNode } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { createWorld, getOnboardingStatus } from "@/api/onboarding";
import { createAccount } from "@/api/wiki";
import type { OnboardingStatus } from "@/api/types";
import { Spinner } from "@/components/atoms/Spinner";
import { ContentFolderStep } from "@/components/organisms/ContentFolderStep";
import { ExistingDataStep } from "@/components/organisms/ExistingDataStep";
import { ErrorBanner } from "@/components/organisms/ErrorBanner";
import { LocaleForm } from "@/components/organisms/LocaleForm";
import { OnboardingAccountStep } from "@/components/organisms/OnboardingAccountStep";
import { OnboardingRail, type RailGroup, type RailItemState } from "@/components/organisms/OnboardingRail";
import { OnboardingSummary, type OptionalStatus } from "@/components/organisms/OnboardingSummary";
import { OnboardingWordsCard } from "@/components/organisms/OnboardingWordsCard";
import { OnboardingWorldStep } from "@/components/organisms/OnboardingWorldStep";
import { useAppLanguage } from "@/hooks/useAppLanguage";
import { markFirstValueHandoffPending } from "@/lib/firstValueHandoff";
import { getCurrentWorld, setCurrentWorld } from "@/lib/currentWorld";

/**
 * First-run onboarding (OC1/OC2, redesign).
 *
 * Shell: a progress rail maps the 4 required steps (welcome + language,
 * account, content folder, first world) and the 3 optional capabilities
 * (Assistant, Telegram, Backup). Flow: step 0 (locale) → account → recovery
 * words → content folder → world → "Lo esencial está listo" summary. Remote
 * steps are NEVER blocking and are resumed from the Profile.
 *
 * Completed steps are never replayed after a restart (server is
 * authoritative). After the world exists the summary separates required
 * (4 of 4) from optional (X of 3) and links each optional item to its Profile
 * section (OC12). `/onboarding?resumen=1` re-opens the summary for a completed
 * installation (entry point of the Navbar configuration-status pill).
 *
 * The account step (R-AC-01) is BLOCKING and ALWAYS active on a fresh install:
 * username + optional password (with a reveal toggle), and the recovery words
 * are generated server-side and shown to the user EXACTLY ONCE. The backend
 * derives "account" as the next step; the account creation endpoint answers
 * 200 with the vault OFF (S-AC-01b), so no `.env` edit is required.
 */
export default function Onboarding() {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const { t } = useAppLanguage();
  const resumenRequested = searchParams.get("resumen") === "1";
  const [status, setStatus] = useState<OnboardingStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);
  const [writeError, setWriteError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  // World form
  const [worldName, setWorldName] = useState("");
  const [loreSkeleton, setLoreSkeleton] = useState(true);

  // Account form (always active on a fresh install — R-AC-01)
  const [accountUsername, setAccountUsername] = useState("");
  const [accountPassword, setAccountPassword] = useState("");
  // Plaintext recovery words shown EXACTLY once after account creation
  // (S-AC-01a/b) — the server persists only their hash.
  const [accountWords, setAccountWords] = useState<string | null>(null);
  const [accountBusy, setAccountBusy] = useState(false);
  const [accountError, setAccountError] = useState<unknown>(null);

  // Summary view: reached right after the world exists, or via ?resumen=1.
  const [showSummary, setShowSummary] = useState(false);
  const [createdWorld, setCreatedWorld] = useState<string | null>(null);
  // Local review of an earlier step. Completed steps stay server-authoritative;
  // re-saving the locale or re-accepting the folder is idempotent server-side.
  const [reviewStep, setReviewStep] = useState<"welcome" | "folder" | null>(null);
  const [optionalStatus, setOptionalStatus] = useState<OptionalStatus>({
    assistant: false,
    telegram: false,
    backup: false,
  });

  const loadStatus = () => {
    setLoading(true);
    setError(null);
    void getOnboardingStatus()
      .then((next) => {
        setStatus(next);
        if (next.completed && !resumenRequested && !showSummary) {
          navigate("/wiki", { replace: true });
        }
      })
      .catch((cause: unknown) => setError(cause))
      .finally(() => setLoading(false));
  };

  useEffect(loadStatus, [navigate]);

  /** Refresh the status without the blocking spinner (summary transition). */
  const refreshStatusQuietly = () => {
    void getOnboardingStatus()
      .then((next) => setStatus(next))
      .catch(() => undefined);
  };

  const handleStep0Saved = (next: OnboardingStatus) => {
    // The server is authoritative: step 0 is committed, so the next blocking
    // step renders from the refreshed status. A fully completed install is
    // redirected instead of replaying the flow.
    setStatus(next);
    setReviewStep(null);
    if (next.completed) {
      navigate("/perfil", { replace: true });
    }
  };

  const handleCreateAccount = (event: FormEvent) => {
    event.preventDefault();
    setAccountBusy(true);
    setAccountError(null);
    void createAccount(
      accountUsername.trim(),
      accountPassword || undefined,
    )
      .then(({ words }) => {
        // The words are shown exactly once; the account step is already
        // recorded server-side (blocking step committed by the endpoint).
        setAccountWords(words);
        setAccountBusy(false);
      })
      .catch((cause: unknown) => {
        setAccountError(cause);
        setAccountBusy(false);
      });
  };

  const handleWordsConfirmed = () => {
    // Hide the one-time words card, then refresh the status: the account
    // step is done server-side, so the next step is offered.
    setAccountWords(null);
    loadStatus();
  };

  const handleContentFolderDone = () => {
    // The step is committed server-side and nothing moved: refresh so the
    // world step is offered next, on the folder the app actually has open.
    setReviewStep(null);
    loadStatus();
  };

  const handleCreateWorld = (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setWriteError(null);
    void createWorld(worldName.trim(), loreSkeleton)
      .then((result) => {
        if (result.kind === "collision" || result.kind === "invalid_name") {
          setWriteError(new Error(result.message));
          setBusy(false);
          return;
        }
        setBusy(false);
        if (result.kind === "created") {
          // The summary screen comes before entering the world; the
          // first-value handoff is armed when the author enters the world.
          setCreatedWorld(result.name);
          setWorldName(result.name);
          setShowSummary(true);
          refreshStatusQuietly();
        } else {
          // already_exists / io_error keep the prior landing.
          navigate("/wiki", { replace: true });
        }
      })
      .catch((cause: unknown) => {
        setWriteError(cause);
        setBusy(false);
      });
  };

  const handleOpenImported = (name: string) => {
    setCreatedWorld(name);
    setWorldName(name);
    setShowSummary(true);
    refreshStatusQuietly();
  };

  const handleEnterWorld = (target: string | null) => {
    const world = target ?? createdWorld ?? getCurrentWorld();
    if (!world) {
      navigate("/wiki", { replace: true });
      return;
    }
    // Only the world-creation flow arms the one-time handoff and switches the
    // active world. Re-opening the summary from the Navbar pill must return to
    // the world the author was already viewing without changing it.
    if (createdWorld) {
      setCurrentWorld(createdWorld);
      markFirstValueHandoffPending(createdWorld);
    }
    navigate(`/wiki/${encodeURIComponent(world)}`, { replace: true });
  };

  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-surface">
        <Spinner size="lg" />
      </div>
    );
  }

  if (!status) {
    return (
      <div className="flex min-h-screen flex-col items-center justify-center gap-4 bg-surface px-4">
        <ErrorBanner
          message={
            error instanceof Error && error.message
              ? error.message
              : t("onboarding.loadError")
          }
          onRetry={loadStatus}
        />
      </div>
    );
  }

  const step0Done = status.completed_steps.includes("step0");
  const accountDone = status.completed_steps.includes("account");
  const currentStep = status.current_step;
  const showExistingBranch =
    status.existing_data?.needs_answer === true && !showSummary;
  const isCompletedView =
    !showExistingBranch && (showSummary || (resumenRequested && status.completed));
  const configuredOptional = [
    optionalStatus.assistant,
    optionalStatus.telegram,
    optionalStatus.backup,
  ].filter(Boolean).length;

  // Rail model — the always-visible map of required and optional steps.
  let railGroups: RailGroup[];
  let railLabel: string;
  let railSub: string;
  let railPercent: number;

  if (showExistingBranch) {
    railLabel = t("onboarding.rail.progress", { current: 1, total: 2 });
    railSub = t("onboarding.rail.previousInstall");
    railPercent = 25;
    railGroups = [
      {
        title: t("onboarding.rail.dataGroup"),
        items: [
          { id: "data", label: t("onboarding.rail.step.data"), state: "current" },
          { id: "myWorld", label: t("onboarding.rail.step.myWorld"), state: "todo" },
        ],
      },
    ];
  } else {
    const baseStepIndex = !step0Done
      ? 0
      : !accountDone
        ? 1
        : currentStep === "content_folder"
          ? 2
          : currentStep === "world"
            ? 3
            : 4;
    const stepIndex =
      reviewStep === "welcome"
        ? 0
        : reviewStep === "folder"
          ? 2
          : baseStepIndex;
    const requiredDefs = [
      { id: "language", label: t("onboarding.rail.step.language") },
      { id: "account", label: t("onboarding.rail.step.account") },
      { id: "folder", label: t("onboarding.rail.step.folder") },
      { id: "world", label: t("onboarding.rail.step.world") },
    ];
    const required = requiredDefs.map((item, index) => {
      const state: RailItemState =
        isCompletedView || index < stepIndex
          ? "done"
          : index === stepIndex
            ? "current"
            : "todo";
      return { ...item, state };
    });
    const optionalDefs = [
      { id: "assistant", label: t("onboarding.rail.step.assistant"), configured: optionalStatus.assistant },
      { id: "telegram", label: t("onboarding.rail.step.telegram"), configured: optionalStatus.telegram },
      { id: "backup", label: t("onboarding.rail.step.backup"), configured: optionalStatus.backup },
    ];
    const optional = optionalDefs.map((item) => ({
      id: item.id,
      label: item.label,
      state: (item.configured ? "configured" : "todo") as RailItemState,
    }));
    railGroups = [
      { title: t("onboarding.rail.required"), items: required },
      { title: t("onboarding.rail.optional"), items: optional },
    ];
    if (isCompletedView) {
      railLabel = t("onboarding.rail.requiredComplete");
      railSub = t("onboarding.rail.optionalCount", {
        configured: configuredOptional,
        total: 3,
      });
      railPercent = 100;
    } else {
      railLabel = t("onboarding.rail.progress", {
        current: Math.min(stepIndex + 1, 4),
        total: 4,
      });
      railSub = t("onboarding.rail.minutes");
      railPercent = Math.round(((Math.min(stepIndex, 3) + 0.5) / 4) * 100);
    }
  }

  let content: ReactNode;
  if (showExistingBranch) {
    content = (
      <ExistingDataStep
        existingData={status.existing_data!}
        onUsed={() => navigate("/wiki", { replace: true })}
      />
    );
  } else if (isCompletedView) {
    content = (
      <OnboardingSummary
        createdWorld={createdWorld}
        username={accountUsername.trim() || null}
        onEnterWorld={handleEnterWorld}
        onOptionalStatus={setOptionalStatus}
      />
    );
  } else if (status.completed) {
    // The redirect from loadStatus is in flight.
    content = null;
  } else if (reviewStep === "welcome" || !step0Done) {
    content = (
      <div>
        <p className="mb-3 flex items-center gap-2 text-xs font-semibold uppercase tracking-widest text-action">
          <span className="h-1.5 w-1.5 rounded-full bg-action" aria-hidden="true" />
          {t("onboarding.welcome.eyebrow")}
        </p>
        <h1 className="font-heading text-h2 text-primary">{t("onboarding.title")}</h1>
        <p className="mt-2.5 max-w-[62ch] text-body text-muted">
          {t("onboarding.intro")}
        </p>
        <div className="mt-6 rounded-xl border border-edge bg-surface-raised p-5 shadow-sm">
          <h2 className="font-heading text-body font-semibold text-primary">
            {t("onboarding.welcome.localeCard")}
          </h2>
          <p className="mt-1 text-small text-muted">
            {t("onboarding.welcome.localeHelp")}
          </p>
          <LocaleForm
            variant="grid"
            onSaved={handleStep0Saved}
            submitLabel={t("common.continue")}
          />
        </div>
        <div className="mt-5 flex flex-wrap items-center gap-2 rounded-xl border border-dashed border-edge px-4 py-3 text-small text-muted">
          <span className="text-xs font-bold uppercase tracking-widest text-action">
            {t("onboarding.welcome.planLabel")}
          </span>
          <span className="text-primary">{t("onboarding.welcome.planAccount")}</span>
          <span aria-hidden="true">→</span>
          <span className="text-primary">{t("onboarding.welcome.planFolder")}</span>
          <span aria-hidden="true">→</span>
          <span className="text-primary">{t("onboarding.welcome.planWorld")}</span>
          <span>{t("onboarding.welcome.planOptional")}</span>
        </div>
      </div>
    );
  } else if (!accountDone) {
    content = accountWords ? (
      <OnboardingWordsCard words={accountWords} onConfirm={handleWordsConfirmed} />
    ) : (
      <OnboardingAccountStep
        username={accountUsername}
        onUsername={setAccountUsername}
        password={accountPassword}
        onPassword={setAccountPassword}
        busy={accountBusy}
        error={accountError}
        onSubmit={handleCreateAccount}
        onBack={() => setReviewStep("welcome")}
      />
    );
  } else if (reviewStep === "folder" || currentStep === "content_folder") {
    content = <ContentFolderStep onDone={handleContentFolderDone} />;
  } else {
    content = (
      <OnboardingWorldStep
        worldName={worldName}
        onWorldName={setWorldName}
        loreSkeleton={loreSkeleton}
        onLoreSkeleton={setLoreSkeleton}
        busy={busy}
        error={writeError}
        onSubmit={handleCreateWorld}
        onOpenImported={handleOpenImported}
        onBack={() => setReviewStep("folder")}
      />
    );
  }

  return (
    <div className="grid min-h-screen grid-cols-1 bg-surface md:grid-cols-[288px_minmax(0,1fr)]">
      <OnboardingRail
        label={railLabel}
        sub={railSub}
        percent={railPercent}
        groups={railGroups}
      />
      <main className="px-4 py-10 md:px-10 md:py-12">
        <div className="mx-auto w-full max-w-2xl">{content}</div>
      </main>
    </div>
  );
}

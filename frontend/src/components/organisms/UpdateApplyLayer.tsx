import { createPortal } from "react-dom";
import { ConfirmDialog } from "@/components/organisms/ConfirmDialog";
import { Spinner } from "@/components/atoms/Spinner";
import { useAppLanguage } from "@/hooks/useAppLanguage";
import type { UpdateApplyFlow } from "@/hooks/useUpdateApply";

/**
 * Shared apply confirmation + full-screen transition overlay for the updater.
 * Rendered by both Perfil → Actualizaciones and the global update chip.
 */
export function UpdateApplyLayer({
  flow,
  currentVersion,
  targetVersion,
}: {
  flow: UpdateApplyFlow;
  currentVersion: string | null;
  targetVersion: string | null;
}) {
  const { t } = useAppLanguage();

  return (
    <>
      {flow.applyOpen && (
        <ConfirmDialog
          title={t("profile.updates.confirmTitle")}
          message={t("profile.updates.confirmMessage", {
            version: targetVersion ?? "",
          })}
          confirmLabel={t("profile.updates.apply")}
          isBusy={flow.applyBusy}
          error={flow.applyError}
          onConfirm={() => void flow.confirmApply(currentVersion)}
          onClose={flow.closeApply}
        />
      )}

      {flow.applying &&
        createPortal(
          <div className="fixed inset-0 z-[60] flex items-center justify-center bg-surface/90 backdrop-blur-sm">
            <div className="flex flex-col items-center gap-3 px-6 text-center">
              <Spinner size="lg" />
              <p className="text-body text-primary">
                {t("profile.updates.applying")}
              </p>
              <p className="max-w-sm text-small text-muted">
                {t("profile.updates.transitionApplying")}
              </p>
            </div>
          </div>,
          document.body,
        )}
    </>
  );
}

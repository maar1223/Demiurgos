import { useRef, type ReactNode } from "react";
import { Icon } from "@/components/atoms/Icon";
import { Button } from "@/components/atoms/Button";
import { Dialog } from "@/components/molecules/Dialog";
import { useAppLanguage } from "@/hooks/useAppLanguage";

interface ConfirmDialogProps {
  title: string;
  message: string;
  confirmLabel?: string;
  /**
   * Variant for the confirm action. Defaults to `primary`, so every existing
   * caller keeps its current appearance. Destructive flows opt into `danger`
   * (REQ-PIA-08).
   */
  confirmVariant?: "primary" | "danger";
  isBusy?: boolean;
  error?: string | null;
  /** Optional extra content rendered under the message (e.g. a change list). */
  children?: ReactNode;
  onConfirm: () => void;
  onClose: () => void;
}

/**
 * Minimal confirmation dialog (S12): shows the target name, Confirm aborts
 * nothing, Cancel aborts. Overlay, Escape, focus trap and focus restore live
 * in the shared `Dialog` primitive (frontend-hygiene S5); initial focus lands
 * on Cancel so the least destructive action is one Enter away. Used for
 * Delete — the target name is shown in `message`, so the user always sees
 * what is about to be moved to the trash. Destructive callers pass
 * `confirmVariant="danger"` (REQ-PIA-08).
 */
export function ConfirmDialog({
  title,
  message,
  confirmLabel,
  confirmVariant = "primary",
  isBusy = false,
  error = null,
  children,
  onConfirm,
  onClose,
}: ConfirmDialogProps) {
  const { t } = useAppLanguage();
  const cancelRef = useRef<HTMLButtonElement>(null);

  return (
    <Dialog
      labelledBy="confirm-dialog-title"
      onClose={onClose}
      initialFocusRef={cancelRef}
      className="mx-4 w-full max-w-md rounded-xl border border-edge bg-surface-raised shadow-2xl"
    >
      {/* Header */}
      <div className="flex items-center justify-between border-b border-edge px-6 py-4">
        <h2
          id="confirm-dialog-title"
          className="font-heading text-h4 text-primary"
        >
          {title}
        </h2>
        <button
          type="button"
          onClick={onClose}
          className="rounded-md p-1 text-icon-muted transition-colors hover:bg-surface-hover hover:text-primary"
          aria-label={t("common.close")}
        >
          <Icon name="close" size={20} />
        </button>
      </div>

      {/* Body */}
      <div className="px-6 py-4">
        <p className="text-body text-primary">{message}</p>
        {children ? <div className="mt-3">{children}</div> : null}
        {error && (
          <div
            role="alert"
            className="mt-3 rounded-lg border border-status-error/30 bg-status-error/10 px-3 py-2 text-small text-status-error"
          >
            {error}
          </div>
        )}
      </div>

      {/* Footer */}
      <div className="flex items-center justify-end gap-2 border-t border-edge px-6 py-4">
        <Button
          ref={cancelRef}
          variant="ghost"
          size="sm"
          onClick={onClose}
          disabled={isBusy}
        >
          {t("common.cancel")}
        </Button>
        <Button
          variant={confirmVariant}
          size="sm"
          onClick={onConfirm}
          disabled={isBusy}
        >
          {confirmLabel ?? t("common.confirm")}
        </Button>
      </div>
    </Dialog>
  );
}

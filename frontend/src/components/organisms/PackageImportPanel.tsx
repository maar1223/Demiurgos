import { useId, useRef, useState, type ChangeEvent } from "react";
import { Link } from "react-router-dom";
import { ApiError } from "@/api/types";
import type {
  WorldPackageImportResponse,
  WorldPackageInspectResponse,
} from "@/api/types";
import { importWorldPackage, inspectWorldPackage } from "@/api/worldPackage";
import { Badge } from "@/components/atoms/Badge";
import { Button } from "@/components/atoms/Button";
import { Icon } from "@/components/atoms/Icon";
import { Spinner } from "@/components/atoms/Spinner";
import { ErrorBanner } from "@/components/organisms/ErrorBanner";
import { useAppLanguage } from "@/hooks/useAppLanguage";
import { localizeApiError } from "@/i18n/errors";
import { normalizeWorldName } from "@/lib/worldName";
import type { MessageKey, TFunction } from "@/i18n/messages";

const RESERVED_WORLD_NAMES = new Set(["ideas", "trash"]);

type NameErrorKey =
  | "worldPackage.import.nameRequired"
  | "worldPackage.import.nameInvalid"
  | "worldPackage.import.nameReserved"
  | "worldPackage.import.nameCollision";

function validateWorldName(
  name: string,
  existingWorldNames: string[],
  inspect: WorldPackageInspectResponse,
): NameErrorKey | null {
  const trimmed = name.trim();
  if (!trimmed) return "worldPackage.import.nameRequired";
  if (RESERVED_WORLD_NAMES.has(trimmed.toLowerCase())) {
    return "worldPackage.import.nameReserved";
  }
  const normalized = normalizeWorldName(trimmed, RESERVED_WORLD_NAMES);
  if (!normalized) return "worldPackage.import.nameInvalid";
  if (RESERVED_WORLD_NAMES.has(normalized.toLowerCase())) {
    return "worldPackage.import.nameReserved";
  }
  const lower = normalized.toLowerCase();
  const exists = existingWorldNames.some(
    (existing) => existing.toLowerCase() === lower,
  );
  const serverCollision =
    inspect.collides &&
    lower === inspect.suggested_name.trim().toLowerCase();
  if (exists || serverCollision) {
    return "worldPackage.import.nameCollision";
  }
  return null;
}

function nextFreeSuggestion(
  name: string,
  existingWorldNames: string[],
  inspect: WorldPackageInspectResponse,
): string | null {
  const base =
    normalizeWorldName(name.trim(), RESERVED_WORLD_NAMES) ||
    inspect.suggested_name.trim();
  if (!base) return null;
  const occupied = new Set(
    existingWorldNames.map((existing) => existing.toLowerCase()),
  );
  if (inspect.collides && inspect.suggested_name.trim()) {
    occupied.add(inspect.suggested_name.trim().toLowerCase());
  }
  for (let suffix = 2; suffix < 10_000; suffix += 1) {
    const candidate = `${base}-${suffix}`;
    if (
      !occupied.has(candidate.toLowerCase()) &&
      normalizeWorldName(candidate, RESERVED_WORLD_NAMES) !== null
    ) {
      return candidate;
    }
  }
  return null;
}

function inspectErrorMessage(cause: unknown, t: TFunction): string {
  if (cause instanceof ApiError) {
    if (cause.status === 413) return t("worldPackage.import.packageTooLarge");
    if (cause.status === 400 || cause.status === 422) {
      return t("worldPackage.import.invalidPackage");
    }
    return localizeApiError(cause, t);
  }
  return t("worldPackage.import.inspectError");
}

function importErrorMessage(cause: unknown, t: TFunction): string {
  if (cause instanceof ApiError) {
    if (cause.status === 409) return t("worldPackage.import.nameCollision");
    if (cause.status === 400) return t("worldPackage.import.nameInvalid");
    if (cause.status === 413) return t("worldPackage.import.packageTooLarge");
    if (cause.status === 422) return t("worldPackage.import.invalidPackage");
    return localizeApiError(cause, t);
  }
  return t("worldPackage.import.createError");
}

function formatBytes(bytes: number): string {
  if (bytes >= 1024 ** 3) return `${(bytes / 1024 ** 3).toFixed(2)} GB`;
  if (bytes >= 1024 ** 2) return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
  if (bytes >= 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${bytes} B`;
}

const COUNT_LABELS: ReadonlyArray<{
  key: keyof WorldPackageInspectResponse["counts"];
  labelKey: MessageKey;
}> = [
  { key: "lore", labelKey: "worldPackage.import.count.lore" },
  { key: "personajes", labelKey: "worldPackage.import.count.personajes" },
  { key: "referencias", labelKey: "worldPackage.import.count.referencias" },
  { key: "media", labelKey: "worldPackage.import.count.media" },
  { key: "total", labelKey: "worldPackage.import.count.total" },
];

export interface PackageImportPanelProps {
  /** Existing world names for the inline case-insensitive collision check. */
  existingWorldNames: string[];
  /** World whose hub hosts this panel; null/undefined during onboarding. */
  currentWorld?: string | null;
  /** Visible trigger label (hub vs. onboarding wording). */
  triggerLabel: string;
  /** Accessible name for the trigger when the visible label is only the verb. */
  triggerAriaLabel?: string;
  /** Called with the created world name when the user opens it. */
  onOpenImported: (name: string) => void;
  /** Called once the server creates the world (before opening it). */
  onImported?: (result: WorldPackageImportResponse) => void;
  /** Onboarding navigates straight to the new world on success; the hub
   *  keeps a success state with an explicit "Abrir mundo importado" action. */
  autoOpenOnSuccess?: boolean;
  /** Hub layout: render the panel contents where they are placed (no outer
   *  wrapper), so the review/success sections inherit the host cell width. */
  inlineTrigger?: boolean;
}

/**
 * Shared world-package import flow (S2/S4): select a `.zip`, inspect it
 * read-only, review metadata/counts/layers and an editable NEW world name, then
 * create the world. It never offers replace/merge and never writes to the
 * current world.
 */
export function PackageImportPanel({
  existingWorldNames,
  currentWorld,
  triggerLabel,
  triggerAriaLabel,
  onOpenImported,
  onImported,
  autoOpenOnSuccess = false,
  inlineTrigger = false,
}: PackageImportPanelProps) {
  const { t } = useAppLanguage();
  const inputId = useId();
  const nameFieldId = useId();
  const inputRef = useRef<HTMLInputElement>(null);
  const inspectSeq = useRef(0);

  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [inspect, setInspect] = useState<WorldPackageInspectResponse | null>(
    null,
  );
  const [name, setName] = useState("");
  const [result, setResult] = useState<WorldPackageImportResponse | null>(
    null,
  );
  const [inspecting, setInspecting] = useState(false);
  const [importing, setImporting] = useState(false);
  const [inspectError, setInspectError] = useState<string | null>(null);
  const [serverError, setServerError] = useState<string | null>(null);
  // A 409 from the server can happen even when the local worlds list is stale
  // (or a root file collides). Treat it like a client-side collision so the
  // suggestion appears and Create stays disabled until the name changes.
  const [serverCollision, setServerCollision] = useState(false);

  const reset = () => {
    inspectSeq.current += 1;
    setSelectedFile(null);
    setInspect(null);
    setName("");
    setResult(null);
    setInspecting(false);
    setImporting(false);
    setInspectError(null);
    setServerError(null);
    setServerCollision(false);
  };

  const handleFileChange = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0] ?? null;
    // Allow choosing the same file again after a reset.
    event.target.value = "";
    reset();
    if (!file) return;
    const seq = inspectSeq.current;
    setSelectedFile(file);
    setInspecting(true);
    try {
      const next = await inspectWorldPackage(file);
      if (seq !== inspectSeq.current) return;
      setInspect(next);
      setName(next.suggested_name ?? "");
      setServerCollision(false);
    } catch (cause) {
      if (seq !== inspectSeq.current) return;
      setInspectError(inspectErrorMessage(cause, t));
    } finally {
      if (seq === inspectSeq.current) setInspecting(false);
    }
  };

  const clientNameError = inspect
    ? validateWorldName(name, existingWorldNames, inspect)
    : null;
  const nameError: NameErrorKey | null = inspect
    ? (clientNameError ??
      (serverCollision ? "worldPackage.import.nameCollision" : null))
    : null;
  const suggestion =
    inspect && nameError === "worldPackage.import.nameCollision"
      ? nextFreeSuggestion(name, existingWorldNames, inspect)
      : null;

  const normalizedName = normalizeWorldName(
    name.trim(),
    RESERVED_WORLD_NAMES,
  );

  const handleConfirm = async () => {
    if (!inspect || nameError || importing) return;
    setImporting(true);
    setServerError(null);
    try {
      const created = await importWorldPackage(
        inspect.package_id,
        normalizedName ?? name.trim(),
      );
      setImporting(false);
      onImported?.(created);
      if (autoOpenOnSuccess) {
        onOpenImported(created.name);
        return;
      }
      setResult(created);
    } catch (cause) {
      setImporting(false);
      if (cause instanceof ApiError && cause.status === 409) {
        // The inline collision error (below the name field) already explains
        // it; keep the spooled package so the user can retry with a new name.
        setServerCollision(true);
        setServerError(null);
        return;
      }
      setServerError(importErrorMessage(cause, t));
    }
  };

  return (
    <div className={inlineTrigger ? "contents" : "flex flex-col gap-4"}>
      <input
        ref={inputRef}
        id={inputId}
        type="file"
        accept=".zip,application/zip"
        className="sr-only"
        aria-label={t("worldPackage.import.fileAria")}
        onChange={(event) => void handleFileChange(event)}
        disabled={inspecting || importing}
      />

      {!result && (
        <div>
          <Button
            type="button"
            variant="secondary"
            className={inlineTrigger ? "w-full" : undefined}
            aria-label={triggerAriaLabel}
            onClick={() => inputRef.current?.click()}
            disabled={inspecting || importing}
          >
            {!inlineTrigger && <Icon name="upload" size={16} />}
            {triggerLabel}
          </Button>
        </div>
      )}

      {inspecting && (
        <div
          className={
            inlineTrigger
              ? "col-span-full flex items-center gap-2 text-small text-muted"
              : "flex items-center gap-2 text-small text-muted"
          }
          role="status"
        >
          <Spinner size="sm" />
          {t("worldPackage.import.inspecting")}
        </div>
      )}

      {inspectError && (
        <ErrorBanner
          className={inlineTrigger ? "col-span-full" : undefined}
          message={inspectError}
          onRetry={() => {
            setInspectError(null);
          }}
        />
      )}

      {inspect && !result && (
        <section
          aria-labelledby={`${nameFieldId}-review`}
          className={
            inlineTrigger
              ? "col-span-full rounded-lg border border-edge bg-surface p-4"
              : "rounded-lg border border-edge bg-surface p-4"
          }
        >
          <h3
            id={`${nameFieldId}-review`}
            className="font-heading text-h4 text-primary"
          >
            {t("worldPackage.import.reviewTitle")}
          </h3>

          <dl className="mt-3 grid grid-cols-1 gap-x-4 gap-y-2 text-small tablet:grid-cols-2">
            <div>
              <dt className="text-muted">{t("worldPackage.import.fileLabel")}</dt>
              <dd className="break-words text-primary">{selectedFile?.name}</dd>
            </div>
            <div>
              <dt className="text-muted">
                {t("worldPackage.import.worldNameLabel")}
              </dt>
              <dd className="break-words text-primary">{inspect.world_name}</dd>
            </div>
            <div>
              <dt className="text-muted">
                {t("worldPackage.import.sourceLabel")}
              </dt>
              <dd className="text-primary">
                {t(
                  inspect.source === "package"
                    ? "worldPackage.import.source.package"
                    : "worldPackage.import.source.legacy",
                )}
              </dd>
            </div>
            {inspect.app_version && (
              <div>
                <dt className="text-muted">
                  {t("worldPackage.import.appVersion")}
                </dt>
                <dd className="break-words text-primary">
                  {inspect.app_version}
                </dd>
              </div>
            )}
            {inspect.created_at && (
              <div>
                <dt className="text-muted">
                  {t("worldPackage.import.createdAt")}
                </dt>
                <dd className="break-words text-primary">
                  {inspect.created_at}
                </dd>
              </div>
            )}
            <div>
              <dt className="text-muted">
                {t("worldPackage.import.filesLabel")}
              </dt>
              <dd className="text-primary">{inspect.files_count}</dd>
            </div>
            <div>
              <dt className="text-muted">
                {t("worldPackage.import.bytesLabel")}
              </dt>
              <dd className="text-primary">{formatBytes(inspect.bytes)}</dd>
            </div>
          </dl>

          <div className="mt-4">
            <h4 className="text-small font-medium text-muted">
              {t("worldPackage.import.layers")}
            </h4>
            <div className="mt-1.5 flex flex-wrap gap-1.5">
              {inspect.layers.map((layer) => (
                <Badge key={layer}>{layer}</Badge>
              ))}
            </div>
          </div>

          <div className="mt-4">
            <h4 className="text-small font-medium text-muted">
              {t("worldPackage.import.counts")}
            </h4>
            <dl className="mt-1.5 grid grid-cols-2 gap-2 text-small tablet:grid-cols-5">
              {COUNT_LABELS.map(({ key, labelKey }) => (
                <div key={key}>
                  <dt className="text-muted">{t(labelKey)}</dt>
                  <dd className="font-medium text-primary">
                    {inspect.counts[key]}
                  </dd>
                </div>
              ))}
            </dl>
          </div>

          <div className="mt-4">
            <label
              htmlFor={nameFieldId}
              className="flex flex-col gap-1 text-small text-primary"
            >
              {t("worldPackage.import.nameLabel")}
              <input
                id={nameFieldId}
                value={name}
                onChange={(event) => {
                  setName(event.target.value);
                  setServerError(null);
                  setServerCollision(false);
                }}
                className="rounded-lg border border-edge bg-surface px-3 py-2 text-body text-primary"
                autoComplete="off"
              />
            </label>
            {nameError && (
              <p
                className="mt-2 text-small text-status-error"
                role="alert"
              >
                {t(nameError)}
              </p>
            )}
            {suggestion && (
              <div className="mt-2">
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  onClick={() => {
                    setName(suggestion);
                    setServerError(null);
                    setServerCollision(false);
                  }}
                >
                  {suggestion}
                </Button>
              </div>
            )}
          </div>

          <div className="mt-4 rounded-lg border border-action/40 bg-action/10 px-3 py-2 text-small text-primary">
            <p className="font-medium">
              {t("worldPackage.import.willCreate", {
                name: normalizedName ?? name.trim(),
              })}
            </p>
            <p className="mt-1">
              {currentWorld
                ? t("worldPackage.import.currentUntouched", {
                    mundo: currentWorld,
                  })
                : t("worldPackage.import.noCurrentWorld")}
            </p>
          </div>

          {serverError && (
            <div
              role="alert"
              className="mt-3 rounded-lg border border-status-error/30 bg-status-error/10 px-3 py-2 text-small text-status-error"
            >
              {serverError}
            </div>
          )}

          <div className="mt-4 flex items-center justify-end gap-2">
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={reset}
              disabled={importing}
            >
              {t("common.cancel")}
            </Button>
            <Button
              type="button"
              size="sm"
              onClick={() => void handleConfirm()}
              disabled={importing || Boolean(nameError)}
            >
              {importing
                ? t("worldPackage.import.creating")
                : t("worldPackage.import.create")}
            </Button>
          </div>
        </section>
      )}

      {result && (
        <section
          className={
            inlineTrigger
              ? "col-span-full rounded-lg border border-status-success/40 bg-surface p-4"
              : "rounded-lg border border-status-success/40 bg-surface p-4"
          }
        >
          <h3 className="font-heading text-h4 text-primary">
            {t("worldPackage.import.successTitle")}
          </h3>
          <p className="mt-2 text-small text-primary">
            {t("worldPackage.import.successBody", { name: result.name })}
          </p>
          <div className="mt-4 flex flex-wrap items-center gap-3">
            <Button
              type="button"
              size="sm"
              onClick={() => onOpenImported(result.name)}
            >
              {t("worldPackage.import.openImported")}
            </Button>
            {currentWorld && (
              <Link
                to={`/wiki/${encodeURIComponent(currentWorld)}`}
                className="text-small font-medium text-action hover:underline"
              >
                {t("worldPackage.import.backToCurrent", { mundo: currentWorld })}
              </Link>
            )}
          </div>
        </section>
      )}
    </div>
  );
}

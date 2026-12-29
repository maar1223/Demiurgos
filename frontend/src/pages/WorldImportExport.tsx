import { useEffect, useState, type ReactNode } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ApiError } from "@/api/types";
import {
  exportWorldDocx,
  getPandocStatus,
  preparePandoc,
  type PandocStatus,
} from "@/api/worldDocx";
import { exportWorldPackage } from "@/api/worldPackage";
import { Badge } from "@/components/atoms/Badge";
import { Button } from "@/components/atoms/Button";
import { Icon, type IconName } from "@/components/atoms/Icon";
import { Spinner } from "@/components/atoms/Spinner";
import { EmptyState } from "@/components/organisms/EmptyState";
import { ErrorBanner } from "@/components/organisms/ErrorBanner";
import { PackageImportPanel } from "@/components/organisms/PackageImportPanel";
import { WorldNotFound } from "@/components/organisms/WorldNotFound";
import { WikiHomeLayout } from "@/components/templates/WikiHomeLayout";
import { useAppLanguage } from "@/hooks/useAppLanguage";
import { useWorlds } from "@/hooks/useWorlds";
import { localizeApiError } from "@/i18n/errors";
import type { TFunction } from "@/i18n/messages";
import { setCurrentWorld } from "@/lib/currentWorld";
import { downloadBlob } from "@/lib/downloadBlob";

function exportErrorMessage(cause: unknown, t: TFunction): string {
  if (cause instanceof ApiError) return localizeApiError(cause, t);
  return t("worldPackage.export.error");
}

function docxErrorMessage(cause: unknown, t: TFunction): string {
  if (cause instanceof ApiError) {
    if (cause.status === 503) return t("worldPackage.docx.preparingError");
    return localizeApiError(cause, t);
  }
  return t("worldPackage.docx.error");
}

/**
 * One matrix cell: direction icon, action title, one-line descriptor and the
 * action itself. Every cell of the import/export matrix has the same weight,
 * so no action reads as more important than another.
 */
function ActionTile({
  icon,
  direction,
  title,
  copy,
  children,
}: {
  /** Artifact the cell works with (document vs. package). */
  icon: IconName;
  /** Direction of the action: enters Demiurgos (`in`) or leaves it (`out`). */
  direction: "in" | "out";
  title: string;
  copy: string;
  children: ReactNode;
}) {
  return (
    <div className="flex flex-1 flex-col rounded-xl border border-edge bg-surface-raised p-5">
      <div className="flex items-start gap-3">
        <span
          aria-hidden
          className="relative flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-action/10 text-action"
        >
          <Icon name={icon} size={18} />
          <span className="absolute -bottom-1 -right-1 flex h-4 w-4 items-center justify-center rounded-full border border-edge bg-surface-raised text-action">
            <Icon name={direction === "in" ? "upload" : "download"} size={10} />
          </span>
        </span>
        <div className="min-w-0">
          <h3 className="font-heading text-body text-primary">{title}</h3>
          <p className="mt-1 text-small text-muted">{copy}</p>
        </div>
      </div>
      <div className="mt-4 flex flex-1 flex-col justify-end">
        {children}
      </div>
    </div>
  );
}

/**
 * World import/export hub (`/wiki/:mundo/import-export`) — a 2x2 matrix of
 * equal-weight actions: columns group by artifact family (documentos vs.
 * paquete de mundo), rows by direction (importar above, exportar below).
 *
 * - Documentos: import content (analyze → review → approve) and export the
 *   world as one navigable `.docx` (world-docx-export). Opening the hub
 *   requests the lazy pandoc converter download in the background and polls
 *   until it is ready.
 * - Paquete de mundo (.zip): import a package as a NEW world (never
 *   overwriting the current one) and export the world as a faithful copy.
 */
export default function WorldImportExport() {
  const { t, language } = useAppLanguage();
  const navigate = useNavigate();
  const { mundo } = useParams<{ mundo: string }>();
  const { worlds, isLoading, error, mutate } = useWorlds();
  const world = worlds.find((candidate) => candidate.name === mundo);

  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState<string | null>(null);
  const [pandocState, setPandocState] =
    useState<PandocStatus["state"]>("missing");
  const [prepareAttempt, setPrepareAttempt] = useState(0);
  const [docxExporting, setDocxExporting] = useState(false);
  const [docxError, setDocxError] = useState<string | null>(null);

  useEffect(() => {
    if (!mundo) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const apply = (status: PandocStatus) => {
      if (cancelled) return;
      setPandocState(status.state);
      if (status.state === "downloading") {
        timer = setTimeout(() => {
          void getPandocStatus()
            .then(apply)
            .catch(() => {
              if (!cancelled) setPandocState("failed");
            });
        }, 1500);
      }
    };
    void preparePandoc()
      .then(apply)
      .catch(() => {
        if (!cancelled) setPandocState("failed");
      });
    return () => {
      cancelled = true;
      if (timer !== undefined) clearTimeout(timer);
    };
  }, [mundo, prepareAttempt]);

  const handleExportDocx = async () => {
    if (!mundo || docxExporting) return;
    setDocxExporting(true);
    setDocxError(null);
    try {
      const blob = await exportWorldDocx(mundo, language);
      downloadBlob(blob, `${mundo}.docx`);
    } catch (cause) {
      setDocxError(docxErrorMessage(cause, t));
    } finally {
      setDocxExporting(false);
    }
  };

  const handleExport = async () => {
    if (!mundo || exporting) return;
    setExporting(true);
    setExportError(null);
    try {
      const blob = await exportWorldPackage(mundo);
      const date = new Date().toISOString().slice(0, 10);
      downloadBlob(blob, `${mundo}-${date}.zip`);
    } catch (cause) {
      setExportError(exportErrorMessage(cause, t));
    } finally {
      setExporting(false);
    }
  };

  const handleOpenImported = (name: string) => {
    setCurrentWorld(name);
    void mutate();
    navigate(`/wiki/${encodeURIComponent(name)}`);
  };

  return (
    <WikiHomeLayout>
      {isLoading && (
        <div className="col-span-full flex items-center justify-center py-24">
          <Spinner size="lg" />
        </div>
      )}

      {error && !isLoading && (
        <div className="col-span-full px-4 py-8">
          <ErrorBanner
            message={t("wikiHome.loadError")}
            onRetry={() => mutate()}
          />
        </div>
      )}

      {!isLoading && !error && !mundo && (
        <div className="col-span-full">
          <EmptyState
            icon="error"
            message={t("relaciones.missingParams")}
            actionLabel={t("wikiWorld.goHome")}
            onAction={() => navigate("/wiki")}
          />
        </div>
      )}

      {!isLoading && !error && mundo && !world && (
        <div className="col-span-full">
          <WorldNotFound mundo={mundo} />
        </div>
      )}

      {!isLoading && !error && mundo && world && (
        <>
          <div className="col-span-full">
            <Link
              to={`/wiki/${encodeURIComponent(mundo)}`}
              className="inline-flex items-center gap-1 text-small text-muted transition-colors hover:text-action"
            >
              <Icon name="chevron-left" size={16} />
              {t("worldPackage.hub.back", { mundo })}
            </Link>
            <div className="mt-4 flex flex-wrap items-center justify-between gap-2">
              <h1 className="font-heading text-h3 text-primary">
                {t("worldPackage.hub.heading")}
              </h1>
              <Badge variant="info">
                {t("importer.worldBadge", { mundo })}
              </Badge>
            </div>
          </div>

          <div className="col-span-full grid grid-cols-1 gap-6 tablet:grid-cols-2 desktop:grid-cols-2">
            <section
              aria-labelledby="world-documents-group"
              className="flex flex-col"
            >
              <h2
                id="world-documents-group"
                className="text-xs font-medium uppercase tracking-wide text-muted"
              >
                {t("worldPackage.documents.groupTitle")}
              </h2>
              <div className="mt-3 flex flex-1 flex-col gap-3">
                <ActionTile
                  icon="file"
                  direction="in"
                  title={t("worldPackage.content.title")}
                  copy={t("worldPackage.content.copy")}
                >
                  <Button
                    type="button"
                    variant="secondary"
                    className="w-full"
                    aria-label={t("worldPackage.content.buttonAria")}
                    onClick={() =>
                      navigate(`/wiki/${encodeURIComponent(mundo)}/importer`)
                    }
                  >
                    {t("worldPackage.content.button")}
                  </Button>
                </ActionTile>

                <ActionTile
                  icon="file"
                  direction="out"
                  title={t("worldPackage.docx.title")}
                  copy={t("worldPackage.docx.copy")}
                >
                  <Button
                    type="button"
                    variant="secondary"
                    className="w-full"
                    onClick={() => void handleExportDocx()}
                    disabled={docxExporting || pandocState !== "ready"}
                    aria-busy={
                      docxExporting || pandocState === "downloading"
                    }
                    aria-label={
                      docxExporting || pandocState === "downloading"
                        ? undefined
                        : t("worldPackage.docx.buttonAria")
                    }
                  >
                    {docxExporting && <Spinner size="sm" />}
                    {docxExporting
                      ? t("worldPackage.docx.exporting")
                      : pandocState === "downloading"
                        ? t("worldPackage.docx.preparing")
                        : t("worldPackage.docx.button")}
                  </Button>

                  {pandocState === "downloading" && (
                    <p role="status" className="mt-3 text-small text-muted">
                      {t("worldPackage.docx.preparingHelp")}
                    </p>
                  )}

                  {pandocState === "failed" && (
                    <ErrorBanner
                      className="mt-3"
                      message={t("worldPackage.docx.prepareError")}
                      onRetry={() => setPrepareAttempt((value) => value + 1)}
                    />
                  )}

                  {docxError && (
                    <ErrorBanner
                      className="mt-3"
                      message={docxError}
                      onRetry={() => void handleExportDocx()}
                    />
                  )}
                </ActionTile>
              </div>
            </section>

            <section
              aria-labelledby="world-package-group"
              className="flex flex-col"
            >
              <h2
                id="world-package-group"
                className="text-xs font-medium uppercase tracking-wide text-muted"
              >
                {t("worldPackage.package.groupTitle")}
              </h2>
              <div className="mt-3 flex flex-1 flex-col gap-3">
                <ActionTile
                  icon="package"
                  direction="in"
                  title={t("worldPackage.import.title")}
                  copy={t("worldPackage.import.copy")}
                >
                  <PackageImportPanel
                    inlineTrigger
                    existingWorldNames={worlds.map((candidate) => candidate.name)}
                    currentWorld={mundo}
                    triggerLabel={t("worldPackage.import.button")}
                    triggerAriaLabel={t("worldPackage.import.buttonAria")}
                    onImported={() => {
                      void mutate();
                    }}
                    onOpenImported={handleOpenImported}
                  />
                </ActionTile>

                <ActionTile
                  icon="package"
                  direction="out"
                  title={t("worldPackage.export.title")}
                  copy={t("worldPackage.export.copy")}
                >
                  <Button
                    type="button"
                    variant="secondary"
                    className="w-full"
                    onClick={() => void handleExport()}
                    disabled={exporting}
                    aria-label={
                      exporting ? undefined : t("worldPackage.export.buttonAria")
                    }
                  >
                    {exporting && <Spinner size="sm" />}
                    {exporting
                      ? t("worldPackage.export.exporting")
                      : t("worldPackage.export.button")}
                  </Button>

                  {exportError && (
                    <ErrorBanner
                      className="mt-3"
                      message={exportError}
                      onRetry={() => void handleExport()}
                    />
                  )}
                </ActionTile>
              </div>
            </section>
          </div>
        </>
      )}
    </WikiHomeLayout>
  );
}

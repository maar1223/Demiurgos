import { useEffect, useState } from "react";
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
import { Icon } from "@/components/atoms/Icon";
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
 * World import/export hub (`/wiki/:mundo/import-export`) — the single in-app
 * entry for the world-scoped processes:
 *
 * 1. Importar contenido — the existing analyze → review → approve importer.
 * 2. Paquete de mundo (.zip) — export the complete world, or import a package
 *    as a NEW world (never overwriting the current one).
 * 3. Documento del mundo (Word) — one navigable `.docx` of the complete world
 *    (world-docx-export). Opening the hub requests the lazy pandoc converter
 *    download in the background and polls until it is ready.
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
            <p className="mt-2 text-body text-muted">
              {t("worldPackage.hub.subtitle")}
            </p>
          </div>

          <div className="col-span-full grid grid-cols-1 gap-4 tablet:grid-cols-2 desktop:grid-cols-3">
            <section className="flex flex-col rounded-xl border border-edge bg-surface-raised p-5">
              <div className="flex items-start gap-3">
                <span
                  aria-hidden
                  className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-action/10 text-action"
                >
                  <Icon name="upload" size={18} />
                </span>
                <div className="min-w-0">
                  <h2 className="font-heading text-h4 text-primary">
                    {t("worldPackage.path1.title")}
                  </h2>
                  <p className="mt-2 text-small text-muted">
                    {t("worldPackage.path1.copy")}
                  </p>
                </div>
              </div>
              <div className="mt-3">
                <Badge
                  variant="default"
                  className="border-edge bg-surface text-muted"
                >
                  {t("worldPackage.path1.note")}
                </Badge>
              </div>
              <div className="mt-5 flex flex-1 items-end border-t border-edge pt-4">
                <Button
                  type="button"
                  variant="secondary"
                  className="w-full"
                  onClick={() =>
                    navigate(
                      `/wiki/${encodeURIComponent(mundo)}/importer`,
                    )
                  }
                >
                  <Icon name="upload" size={16} />
                  {t("worldPackage.path1.button")}
                </Button>
              </div>
            </section>

            <section className="flex flex-col rounded-xl border border-edge bg-surface-raised p-5">
              <div className="flex items-start gap-3">
                <span
                  aria-hidden
                  className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-action/10 text-action"
                >
                  <Icon name="package" size={18} />
                </span>
                <div className="min-w-0">
                  <h2 className="font-heading text-h4 text-primary">
                    {t("worldPackage.path2.title")}
                  </h2>
                  <p className="mt-2 text-small text-muted">
                    {t("worldPackage.path2.copy")}
                  </p>
                </div>
              </div>
              <div className="mt-3">
                <Badge
                  variant="default"
                  className="border-edge bg-surface text-muted"
                >
                  {t("worldPackage.path2.note")}
                </Badge>
              </div>

              <div className="mt-5 flex flex-1 flex-col justify-end border-t border-edge pt-4">
                <div className="grid grid-cols-1 gap-3 desktop:grid-cols-2">
                  <Button
                    type="button"
                    variant="secondary"
                    className="w-full"
                    onClick={() => void handleExport()}
                    disabled={exporting}
                  >
                    {exporting ? (
                      <Spinner size="sm" />
                    ) : (
                      <Icon name="download" size={16} />
                    )}
                    {exporting
                      ? t("worldPackage.export.exporting")
                      : t("worldPackage.export.button")}
                  </Button>

                  <PackageImportPanel
                    inlineTrigger
                    existingWorldNames={worlds.map((candidate) => candidate.name)}
                    currentWorld={mundo}
                    triggerLabel={t("worldPackage.import.button")}
                    onImported={() => {
                      void mutate();
                    }}
                    onOpenImported={handleOpenImported}
                  />
                </div>

                {exportError && (
                  <ErrorBanner
                    className="mt-3"
                    message={exportError}
                    onRetry={() => void handleExport()}
                  />
                )}
              </div>
            </section>

            <section className="flex flex-col rounded-xl border border-edge bg-surface-raised p-5">
              <div className="flex items-start gap-3">
                <span
                  aria-hidden
                  className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-action/10 text-action"
                >
                  <Icon name="file" size={18} />
                </span>
                <div className="min-w-0">
                  <h2 className="font-heading text-h4 text-primary">
                    {t("worldPackage.path3.title")}
                  </h2>
                  <p className="mt-2 text-small text-muted">
                    {t("worldPackage.path3.copy")}
                  </p>
                </div>
              </div>
              <div className="mt-3">
                <Badge
                  variant="default"
                  className="border-edge bg-surface text-muted"
                >
                  {t("worldPackage.path3.note")}
                </Badge>
              </div>

              <div className="mt-5 flex flex-1 flex-col justify-end border-t border-edge pt-4">
                <Button
                  type="button"
                  variant="secondary"
                  className="w-full"
                  onClick={() => void handleExportDocx()}
                  disabled={docxExporting || pandocState !== "ready"}
                  aria-busy={
                    docxExporting || pandocState === "downloading"
                  }
                >
                  {docxExporting ? (
                    <Spinner size="sm" />
                  ) : (
                    <Icon name="download" size={16} />
                  )}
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
              </div>
            </section>
          </div>
        </>
      )}
    </WikiHomeLayout>
  );
}

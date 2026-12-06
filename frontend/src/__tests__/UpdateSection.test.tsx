import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { UpdateSection } from "@/components/organisms/UpdateSection";
import {
  applyUpdate,
  getUpdateStatus,
  setUpdateChannel,
} from "@/api/updates";
import { apiFetch } from "@/api/client";
import { getAppConfig } from "@/api/config";
import { getBugReportReleases } from "@/api/bugReports";
import { getAuthStatus, logoutSession } from "@/api/wiki";
import { reloadPage } from "@/lib/reloadPage";
import { ApiError } from "@/api/types";
import { tEs } from "@/__tests__/i18nTestUtils";
import type { Mock } from "vitest";

vi.mock("@/api/updates", () => ({
  getUpdateStatus: vi.fn(),
  setUpdateChannel: vi.fn(),
  applyUpdate: vi.fn(),
}));

vi.mock("@/api/config", () => ({
  getAppConfig: vi.fn(),
}));

vi.mock("@/api/bugReports", () => ({
  getBugReportReleases: vi.fn(),
}));

vi.mock("@/api/wiki", () => ({
  getAuthStatus: vi.fn(),
  logoutSession: vi.fn(),
}));

vi.mock("@/lib/reloadPage", () => ({
  reloadPage: vi.fn(),
}));

// Only used by the API-contract test below (real applyUpdate via importActual).
vi.mock("@/api/client", () => ({
  apiFetch: vi.fn(),
}));

const baseStatus = {
  current_version: "0.2.0",
  channel: "Beta" as const,
  url_base: "https://example.test/channel",
  latest: "0.2.1",
  update_available: true,
  advisory_unavailable: false,
};

// The panel is manual-only (spec: "Read-only frontend update panel"): nothing
// is fetched on mount and nothing polls. These tests pin that contract, plus
// the Slice 3 apply flow (ConfirmDialog required, session cleared by the apply,
// long timeout).
describe("UpdateSection — Perfil → Actualizaciones", () => {
  beforeEach(() => {
    (getUpdateStatus as Mock).mockReset();
    (setUpdateChannel as Mock).mockReset();
    (applyUpdate as Mock).mockReset();
    (logoutSession as Mock).mockReset();
    (getAuthStatus as Mock).mockReset();
    (apiFetch as Mock).mockReset();
    (getBugReportReleases as Mock).mockReset();
    (getBugReportReleases as Mock).mockResolvedValue({ releases: [] });
    localStorage.clear();
    sessionStorage.clear();
    (getAppConfig as Mock).mockReset();
    (getAppConfig as Mock).mockResolvedValue({
      language: "es",
      app_version: "0.1.1",
    });
    (logoutSession as Mock).mockResolvedValue({
      mode: "local-dev",
      enabled: true,
      authenticated: false,
      label: null,
    });
    (applyUpdate as Mock).mockResolvedValue({
      action: "update",
      accepted: true,
      version: "0.2.1",
    });
    (getAuthStatus as Mock).mockResolvedValue({
      mode: "local-dev",
      enabled: true,
      authenticated: false,
      label: null,
    });
    (reloadPage as Mock).mockClear();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("issues no update check on mount (manual-only); reads app config once", async () => {
    render(<UpdateSection />);
    // Give any accidental effect / microtask a chance to fire.
    await new Promise((resolve) => setTimeout(resolve, 20));
    // The update check and the channel write are never triggered on mount...
    expect(getUpdateStatus).not.toHaveBeenCalled();
    expect(setUpdateChannel).not.toHaveBeenCalled();
    // ...but the running version comes from a single app-metadata read.
    expect(getAppConfig).toHaveBeenCalledTimes(1);
  });

  it("shows the running version from config on render, channel after the check", async () => {
    (getUpdateStatus as Mock).mockResolvedValue(baseStatus);
    const user = userEvent.setup();
    render(<UpdateSection />);

    // On render the running version comes from app metadata (spec scenario
    // "Panel displays current version") — no update check needed yet.
    await waitFor(() =>
      expect(screen.getByTestId("update-current-version")).toHaveTextContent(
        "0.1.1",
      ),
    );
    // The channel is server-owned: it starts at the documented default until a
    // check reports the selected channel.
    expect(screen.getByRole("radio", { name: "Recomendado" })).toHaveAttribute(
      "aria-checked",
      "true",
    );
    expect(getUpdateStatus).not.toHaveBeenCalled();

    await user.click(
      screen.getByRole("button", { name: "Buscar actualizaciones" }),
    );

    // The check updates the channel, but the INSTALLED version stays on the
    // live app metadata: the advisory check can be older than a stack restart
    // underneath the page (2026-11-21: panel showed 0.13.1 with 0.14.0-beta.1
    // installed and running).
    await waitFor(() =>
      expect(screen.getByRole("radio", { name: "Anticipado" })).toHaveAttribute(
        "aria-checked",
        "true",
      ),
    );
    expect(screen.getByTestId("update-current-version")).toHaveTextContent(
      "0.1.1",
    );
    expect(getUpdateStatus).toHaveBeenCalledTimes(1);
  });

  it("never lets a stale check status override the live installed version", async () => {
    (getAppConfig as Mock).mockResolvedValue({
      language: "es",
      app_version: "0.2.0",
    });
    (getUpdateStatus as Mock).mockResolvedValue(baseStatus);
    const user = userEvent.setup();
    render(<UpdateSection />);
    await waitFor(() =>
      expect(screen.getByTestId("update-current-version")).toHaveTextContent(
        "0.2.0",
      ),
    );

    // A check that still reports the old running version must not win over the
    // live metadata.
    (getUpdateStatus as Mock).mockResolvedValue({
      ...baseStatus,
      current_version: "0.1.1",
    });
    await user.click(
      screen.getByRole("button", { name: "Buscar actualizaciones" }),
    );
    await waitFor(() => expect(getUpdateStatus).toHaveBeenCalledTimes(1));
    expect(screen.getByTestId("update-current-version")).toHaveTextContent(
      "0.2.0",
    );
  });

  it("revalidates the installed version when the window regains focus", async () => {
    const { unmount } = render(<UpdateSection />);
    await waitFor(() =>
      expect(screen.getByTestId("update-current-version")).toHaveTextContent(
        "0.1.1",
      ),
    );

    // The updater restarted the stack underneath the open page: the same mount
    // must pick up the new version without a full reload.
    (getAppConfig as Mock).mockResolvedValue({
      language: "es",
      app_version: "0.2.0",
    });
    act(() => {
      window.dispatchEvent(new Event("focus"));
    });

    await waitFor(() =>
      expect(screen.getByTestId("update-current-version")).toHaveTextContent(
        "0.2.0",
      ),
    );
    unmount();
  });

  it("falls back to the check status when app metadata is unavailable", async () => {
    (getAppConfig as Mock).mockRejectedValue(new Error("metadata down"));
    (getUpdateStatus as Mock).mockResolvedValue(baseStatus);
    const user = userEvent.setup();
    render(<UpdateSection />);
    await user.click(
      screen.getByRole("button", { name: "Buscar actualizaciones" }),
    );
    await waitFor(() =>
      expect(screen.getByTestId("update-current-version")).toHaveTextContent(
        "0.2.0",
      ),
    );
  });

  it("names the channel once, with its own selector label", () => {
    render(<UpdateSection />);
    // The channel used to be printed twice: once as a readout row and once as
    // the selector label. The selected radio already carries the value.
    expect(screen.getAllByText("Canal")).toHaveLength(1);
    expect(screen.queryByTestId("update-channel-value")).not.toBeInTheDocument();
  });

  it("fetches once per explicit click and never in the background", async () => {
    (getUpdateStatus as Mock).mockResolvedValue(baseStatus);
    const user = userEvent.setup();
    render(<UpdateSection />);

    expect(getUpdateStatus).not.toHaveBeenCalled();
    await user.click(
      screen.getByRole("button", { name: "Buscar actualizaciones" }),
    );
    await waitFor(() => expect(getUpdateStatus).toHaveBeenCalledTimes(1));
    // Still exactly one request once the response settles — no timer/poll.
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(getUpdateStatus).toHaveBeenCalledTimes(1);
  });

  it("switching the channel PUTs the new value and reflects it", async () => {
    (setUpdateChannel as Mock).mockResolvedValue({ channel: "Beta" });
    const user = userEvent.setup();
    render(<UpdateSection />);

    expect(screen.getByRole("radio", { name: "Recomendado" })).toHaveAttribute(
      "aria-checked",
      "true",
    );
    await user.click(screen.getByRole("radio", { name: "Anticipado" }));

    // The visible label changed; the wire value the API persists did not.
    expect(setUpdateChannel).toHaveBeenCalledWith("Beta");
    await waitFor(() =>
      expect(
        screen.getByRole("radio", { name: "Anticipado" }),
      ).toHaveAttribute("aria-checked", "true"),
    );
  });

  it("reverts the channel and surfaces an error when the PUT is rejected", async () => {
    (setUpdateChannel as Mock).mockRejectedValue(new ApiError(400, "invalid"));
    const user = userEvent.setup();
    render(<UpdateSection />);

    await user.click(screen.getByRole("radio", { name: "Anticipado" }));

    await waitFor(() =>
      expect(screen.getByRole("radio", { name: "Recomendado" })).toHaveAttribute(
        "aria-checked",
        "true",
      ),
    );
    expect(screen.getByRole("alert")).toBeInTheDocument();
  });

  it("reports an unavailable advisory without fabricating a version", async () => {
    (getUpdateStatus as Mock).mockResolvedValue({
      ...baseStatus,
      latest: null,
      update_available: false,
      advisory_unavailable: true,
    });
    const user = userEvent.setup();
    render(<UpdateSection />);

    await user.click(
      screen.getByRole("button", { name: "Buscar actualizaciones" }),
    );

    expect(
      await screen.findByText(/No se pudo consultar el canal/),
    ).toBeInTheDocument();
  });

  // -------------------------------------------------------------------------
  // Slice 3 — apply flow (spec: confirmation required, session cleared by the
  // accepted apply, 90s)
  // -------------------------------------------------------------------------

  /** Run a manual check that ends with an update available. */
  async function checkForUpdate(user: ReturnType<typeof userEvent.setup>) {
    await user.click(
      screen.getByRole("button", { name: "Buscar actualizaciones" }),
    );
    await screen.findByText(/Hay una actualización disponible/);
  }

  it("applies only after the ConfirmDialog is confirmed (spec scenario)", async () => {
    (getUpdateStatus as Mock).mockResolvedValue(baseStatus);
    const user = userEvent.setup();
    render(<UpdateSection />);
    await checkForUpdate(user);

    // Clicking "Instalar y reiniciar" opens the dialog but dispatches NOTHING.
    await user.click(screen.getByRole("button", { name: "Instalar y reiniciar" }));
    const dialog = screen.getByRole("dialog", {
      name: /instalar actualización/i,
    });
    expect(
      within(dialog).getByRole("button", { name: "Instalar y reiniciar" }),
    ).toBeInTheDocument();
    expect(applyUpdate).not.toHaveBeenCalled();
    expect(logoutSession).not.toHaveBeenCalled();

    // Cancelling closes the dialog and still dispatches nothing.
    await user.click(within(dialog).getByRole("button", { name: "Cancelar" }));
    expect(
      screen.queryByRole("dialog", { name: /instalar actualización/i }),
    ).not.toBeInTheDocument();
    expect(applyUpdate).not.toHaveBeenCalled();

    // Confirming dispatches the apply POST while the session is still live.
    await user.click(screen.getByRole("button", { name: "Instalar y reiniciar" }));
    await user.click(
      within(
        screen.getByRole("dialog", { name: /instalar actualización/i }),
      ).getByRole("button", { name: "Instalar y reiniciar" }),
    );
    await waitFor(() => expect(applyUpdate).toHaveBeenCalledTimes(1));
    // The full-screen installing overlay shows once the dispatch is accepted.
    expect(await screen.findByText(/Instalando actualización/)).toBeInTheDocument();
  });

  it("never logs the session out first: the apply must stay authenticated", async () => {
    (getUpdateStatus as Mock).mockResolvedValue(baseStatus);
    const user = userEvent.setup();
    render(<UpdateSection />);
    await checkForUpdate(user);

    await user.click(screen.getByRole("button", { name: "Instalar y reiniciar" }));
    await user.click(
      within(
        screen.getByRole("dialog", { name: /instalar actualización/i }),
      ).getByRole("button", { name: "Instalar y reiniciar" }),
    );

    // The apply endpoint is principal-gated: logging out first would make it
    // fail closed with 401, so the client never calls logout. The server
    // clears the caller's session as part of the accepted apply.
    await waitFor(() => expect(applyUpdate).toHaveBeenCalledTimes(1));
    expect(logoutSession).not.toHaveBeenCalled();
  });

  it("shows an apply failure in the dialog and dispatches nothing", async () => {
    (getUpdateStatus as Mock).mockResolvedValue(baseStatus);
    (applyUpdate as Mock).mockRejectedValue(
      new ApiError(500, "early installer failure", "update.apply_failed"),
    );
    const user = userEvent.setup();
    render(<UpdateSection />);
    await checkForUpdate(user);

    await user.click(screen.getByRole("button", { name: "Instalar y reiniciar" }));
    await user.click(
      within(
        screen.getByRole("dialog", { name: /instalar actualización/i }),
      ).getByRole("button", { name: "Instalar y reiniciar" }),
    );

    // The 500 keeps the dialog open with the failure surfaced (retryable).
    expect(
      await screen.findByRole("alert"),
    ).toHaveTextContent(/Error interno del servidor/);
    expect(
      screen.getByRole("dialog", { name: /instalar actualización/i }),
    ).toBeInTheDocument();
  });

  it("treats a dropped connection during apply as accepted (overlay)", async () => {
    (getUpdateStatus as Mock).mockResolvedValue(baseStatus);
    (applyUpdate as Mock).mockRejectedValue(
      new ApiError(0, "fetch failed", "network.timeout"),
    );
    const user = userEvent.setup();
    render(<UpdateSection />);
    await checkForUpdate(user);

    await user.click(screen.getByRole("button", { name: "Instalar y reiniciar" }));
    await user.click(
      within(
        screen.getByRole("dialog", { name: /instalar actualización/i }),
      ).getByRole("button", { name: "Instalar y reiniciar" }),
    );

    // The installer killed the backend mid-dispatch: the connection drop is
    // the EXPECTED outcome, so the transition overlay shows instead of an error.
    expect(
      await screen.findByText(/Instalando actualización/),
    ).toBeInTheDocument();
  });

  it("resumes a pending apply after the reload and reloads once the new version is served", async () => {
    // The installer clears the session and the page reloads (login) before the
    // new version is up. The persisted baseline lets the panel resume the poll
    // and reload again only when the served version actually changed.
    sessionStorage.setItem(
      "demiurgos.applyPendingVersion",
      JSON.stringify("0.1.1"),
    );
    (getAppConfig as Mock).mockResolvedValue({
      language: "es",
      app_version: "0.2.1",
    });

    render(<UpdateSection />);

    expect(
      await screen.findByText(/Instalando actualización/),
    ).toBeInTheDocument();
    await waitFor(() => expect(reloadPage).toHaveBeenCalled(), {
      timeout: 6_000,
    });
    expect(sessionStorage.getItem("demiurgos.applyPendingVersion")).toBeNull();
  });

  it("posts the apply with the long 90s install timeout (API contract)", async () => {
    const realUpdates = await vi.importActual<
      typeof import("@/api/updates")
    >("@/api/updates");
    (apiFetch as Mock).mockResolvedValue({
      action: "update",
      accepted: true,
      version: "0.2.1",
    });

    const result = await realUpdates.applyUpdate();

    expect(result).toEqual({ action: "update", accepted: true, version: "0.2.1" });
    expect(apiFetch).toHaveBeenCalledWith("/api/update/apply", {
      method: "POST",
      credentials: "same-origin",
      timeout: 90_000,
    });
  });
});


describe("UpdateSection — fixed reports (S12)", () => {
  beforeEach(() => {
    (getBugReportReleases as Mock).mockReset();
    (getBugReportReleases as Mock).mockResolvedValue({ releases: [] });
    localStorage.clear();
    sessionStorage.clear();
  });

  it("shows the releases that fixed this install's own reports", async () => {
    localStorage.setItem(
      "demiurgos.bugreport.reports",
      JSON.stringify([
        { id: "aaaa1111-2222", at: "2026-10-01T10:00:00Z", app_version: "0.4.0" },
      ]),
    );
    (getBugReportReleases as Mock).mockResolvedValue({
      releases: [
        { version: "v0.5.0", report_ids: ["aaaa1111-2222"], at: "2026-10-25T00:00:00Z" },
        { version: "v0.4.1", report_ids: ["otro-reporte"], at: "2026-10-20T00:00:00Z" },
      ],
    });

    render(<UpdateSection />);

    const block = await screen.findByTestId("updates-fixed-reports");
    expect(within(block).getByTestId("updates-fixed-report")).toHaveTextContent(
      tEs("profile.updates.fixedIn", { id: "aaaa1111", version: "v0.5.0" }),
    );
    // A release that touches nobody's report is not shown.
    expect(within(block).queryByText(/v0\.4\.1/)).not.toBeInTheDocument();
  });

  it("shows nothing when this install reported nothing, without an error", async () => {
    (getBugReportReleases as Mock).mockResolvedValue({
      releases: [{ version: "v0.5.0", report_ids: ["ajeno"], at: "2026-10-25" }],
    });

    render(<UpdateSection />);

    await waitFor(() => expect(getBugReportReleases).toHaveBeenCalledTimes(1));
    expect(screen.queryByTestId("updates-fixed-reports")).not.toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("keeps the panel working when the release list is unavailable", async () => {
    (getBugReportReleases as Mock).mockRejectedValue(new ApiError(502, "down"));

    render(<UpdateSection />);

    await waitFor(() => expect(getBugReportReleases).toHaveBeenCalledTimes(1));
    expect(screen.queryByTestId("updates-fixed-reports")).not.toBeInTheDocument();
    expect(screen.getByTestId("update-current-version")).toBeInTheDocument();
  });
});

describe("UpdateSection — apply reload gate", () => {
  it("reloads only when the served version actually changed", async () => {
    const { shouldReloadAfterApply } = await import(
      "@/components/organisms/UpdateSection"
    );
    expect(shouldReloadAfterApply("0.3.1", "0.4.0")).toBe(true);
    expect(shouldReloadAfterApply("0.3.1", "0.3.1")).toBe(false);
    expect(shouldReloadAfterApply(null, "0.3.1")).toBe(true);
  });
});

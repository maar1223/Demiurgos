import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { UpdateChip } from "@/components/organisms/UpdateChip";
import { applyUpdate, getUpdateStatus } from "@/api/updates";
import { getAppConfig } from "@/api/config";
import { resetUpdateStatusCacheForTests } from "@/lib/updateStatusCache";
import { tEs } from "@/__tests__/i18nTestUtils";
import type { Mock } from "vitest";
import type { UpdateStatus } from "@/api/types";

vi.mock("@/api/updates", () => ({
  getUpdateStatus: vi.fn(),
  setUpdateChannel: vi.fn(),
  applyUpdate: vi.fn(),
}));

vi.mock("@/api/config", () => ({
  getAppConfig: vi.fn(),
}));

vi.mock("@/lib/reloadPage", () => ({
  reloadPage: vi.fn(),
}));

const upToDate: UpdateStatus = {
  current_version: "0.18.0",
  channel: "Estable",
  url_base: "https://example.test/channel",
  latest: "0.18.0",
  update_available: false,
  advisory_unavailable: false,
};

const updateAvailable: UpdateStatus = {
  ...upToDate,
  latest: "0.19.0",
  update_available: true,
};

function LocationProbe() {
  const location = useLocation();
  return <div data-testid="location">{`${location.pathname}${location.search}`}</div>;
}

function renderChip() {
  return render(
    <MemoryRouter initialEntries={["/wiki"]}>
      <UpdateChip />
      <Routes>
        <Route path="*" element={<LocationProbe />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe("UpdateChip — global update badge", () => {
  beforeEach(() => {
    resetUpdateStatusCacheForTests();
    (getUpdateStatus as Mock).mockReset();
    (applyUpdate as Mock).mockReset();
    (getAppConfig as Mock).mockReset();
    (getAppConfig as Mock).mockResolvedValue({
      language: "es",
      app_version: "0.18.0",
    });
    (getUpdateStatus as Mock).mockResolvedValue(upToDate);
    (applyUpdate as Mock).mockResolvedValue({
      action: "update",
      accepted: true,
      version: "0.19.0",
    });
    sessionStorage.clear();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("checks once on mount and shows the installed version when up to date", async () => {
    renderChip();

    const chip = await screen.findByTestId("update-chip");
    expect(chip).toHaveTextContent("v0.18.0");
    expect(chip).toHaveAccessibleName(
      tEs("update.chip.versionAria", { version: "0.18.0" }),
    );
    expect(getUpdateStatus).toHaveBeenCalledTimes(1);
    expect(getAppConfig).toHaveBeenCalledTimes(1);
  });

  it("shows the available version in bronze and both versions in the popover", async () => {
    (getUpdateStatus as Mock).mockResolvedValue(updateAvailable);
    const user = userEvent.setup();
    renderChip();

    const chip = await screen.findByTestId("update-chip");
    await waitFor(() =>
      expect(chip).toHaveTextContent(
        tEs("update.chip.available", { version: "0.19.0" }),
      ),
    );
    expect(chip.className).toContain("bg-action/10");

    await user.click(chip);
    const dialog = screen.getByRole("dialog", {
      name: tEs("profile.updates.panelTitle"),
    });
    expect(within(dialog).getByText("0.18.0")).toBeInTheDocument();
    expect(within(dialog).getByText("0.19.0")).toBeInTheDocument();
    expect(
      within(dialog).getByRole("button", { name: tEs("profile.updates.apply") }),
    ).toBeInTheDocument();
  });

  it("caches the check across focus events until the TTL expires", async () => {
    const now = Date.now();
    vi.spyOn(Date, "now").mockReturnValue(now);
    renderChip();
    await screen.findByTestId("update-chip");
    expect(getUpdateStatus).toHaveBeenCalledTimes(1);

    await act(async () => {
      window.dispatchEvent(new Event("focus"));
    });
    await waitFor(() => expect(getAppConfig).toHaveBeenCalledTimes(2));
    expect(getUpdateStatus).toHaveBeenCalledTimes(1);

    (Date.now as Mock).mockReturnValue(now + 11 * 60 * 1000);
    await act(async () => {
      window.dispatchEvent(new Event("focus"));
    });
    await waitFor(() => expect(getUpdateStatus).toHaveBeenCalledTimes(2));
  });

  it("applies only after confirming the install dialog", async () => {
    (getUpdateStatus as Mock).mockResolvedValue(updateAvailable);
    const user = userEvent.setup();
    renderChip();

    await user.click(await screen.findByTestId("update-chip"));
    await user.click(
      screen.getByRole("button", { name: tEs("profile.updates.apply") }),
    );

    const dialog = screen.getByRole("dialog", {
      name: tEs("profile.updates.confirmTitle"),
    });
    expect(applyUpdate).not.toHaveBeenCalled();

    await user.click(
      within(dialog).getByRole("button", { name: tEs("profile.updates.apply") }),
    );
    await waitFor(() => expect(applyUpdate).toHaveBeenCalledTimes(1));
    expect(
      await screen.findByText(tEs("profile.updates.applying")),
    ).toBeInTheDocument();
  });

  it("opens Perfil → Actualizaciones from the popover", async () => {
    (getUpdateStatus as Mock).mockResolvedValue(updateAvailable);
    const user = userEvent.setup();
    renderChip();

    await user.click(await screen.findByTestId("update-chip"));
    await user.click(
      screen.getByRole("button", { name: tEs("update.popover.seeInProfile") }),
    );

    expect(screen.getByTestId("location")).toHaveTextContent(
      "/perfil?tab=actualizaciones",
    );
  });

  it("renders nothing when both metadata and channel check fail", async () => {
    (getAppConfig as Mock).mockRejectedValue(new Error("offline"));
    (getUpdateStatus as Mock).mockRejectedValue(new Error("offline"));
    const { container } = renderChip();

    await waitFor(() => expect(getUpdateStatus).toHaveBeenCalledTimes(1));
    expect(container.querySelector('[data-testid="update-chip"]')).toBeNull();
  });
});

import { beforeEach, describe, expect, it, vi } from "vitest";
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { UninstallSection } from "@/components/organisms/UninstallSection";
import { getContentRoot } from "@/api/contentRoot";
import { uninstallSystem } from "@/api/wiki";
import { ApiError } from "@/api/types";
import { renderWithLocale, tEs } from "@/__tests__/i18nTestUtils";
import type { Mock } from "vitest";

vi.mock("@/api/contentRoot", () => ({
  getContentRoot: vi.fn(),
}));

vi.mock("@/api/wiki", () => ({
  uninstallSystem: vi.fn(),
}));

const contentRootInfo = {
  path: "/home/author/Documents/Demiurgos",
  origin: "pointer" as const,
  configured: true,
  recorded_path: "/home/author/Documents/Demiurgos",
  pending_restart: false,
  pinned: false,
  usable: true,
  worlds: 3,
  disk: { free_bytes: 1024, total_bytes: 2048, volume: "/" },
  mode: "mirrored" as const,
  warning: null,
  reason: null,
};

describe("UninstallSection", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    (getContentRoot as Mock).mockResolvedValue(contentRootInfo);
    (uninstallSystem as Mock).mockResolvedValue({
      action: "uninstall",
      accepted: true,
      delete_data: false,
    });
  });

  it("shows the data path, keeps data by default and does not delete data", async () => {
    const user = userEvent.setup();
    renderWithLocale(<UninstallSection />);

    expect(await screen.findByTestId("uninstall-keep-note")).toHaveTextContent(
      tEs("profile.uninstall.keepNote", {
        path: contentRootInfo.path,
        count: 3,
      }),
    );
    const checkbox = screen.getByTestId("uninstall-delete-data") as HTMLInputElement;
    expect(checkbox.checked).toBe(false);
    expect(screen.queryByTestId("uninstall-delete-warning")).toBeNull();

    await user.click(screen.getByTestId("uninstall-open-confirm"));
    expect(
      screen.getByText(
        tEs("profile.uninstall.confirmKeep", { path: contentRootInfo.path }),
      ),
    ).toBeInTheDocument();
    await user.click(
      screen.getByRole("button", { name: tEs("profile.uninstall.confirmButton") }),
    );

    await waitFor(() => {
      expect(uninstallSystem).toHaveBeenCalledWith(false);
    });
    expect(await screen.findByTestId("uninstall-done")).toBeInTheDocument();
  });

  it("requires an explicit opt-in to delete the worlds too", async () => {
    const user = userEvent.setup();
    renderWithLocale(<UninstallSection />);
    await screen.findByTestId("uninstall-keep-note");

    await user.click(screen.getByTestId("uninstall-delete-data"));
    expect(screen.getByTestId("uninstall-delete-warning")).toHaveTextContent(
      contentRootInfo.path,
    );

    await user.click(screen.getByTestId("uninstall-open-confirm"));
    expect(
      screen.getByText(
        tEs("profile.uninstall.confirmDelete", { path: contentRootInfo.path }),
      ),
    ).toBeInTheDocument();
    await user.click(
      screen.getByRole("button", { name: tEs("profile.uninstall.confirmButton") }),
    );

    await waitFor(() => {
      expect(uninstallSystem).toHaveBeenCalledWith(true);
    });
    expect(await screen.findByTestId("uninstall-done")).toBeInTheDocument();
  });

  it("surfaces a launcher failure and keeps the dialog open", async () => {
    (uninstallSystem as Mock).mockRejectedValue(
      new ApiError(500, "launcher failed", "launcher failed"),
    );
    const user = userEvent.setup();
    renderWithLocale(<UninstallSection />);
    await screen.findByTestId("uninstall-keep-note");

    await user.click(screen.getByTestId("uninstall-open-confirm"));
    await user.click(
      screen.getByRole("button", { name: tEs("profile.uninstall.confirmButton") }),
    );

    expect(await screen.findByTestId("uninstall-error")).toBeInTheDocument();
    expect(screen.queryByTestId("uninstall-done")).toBeNull();
  });

  it("treats a dropped connection as accepted (server stops mid-request)", async () => {
    (uninstallSystem as Mock).mockRejectedValue(new ApiError(0, "network down"));
    const user = userEvent.setup();
    renderWithLocale(<UninstallSection />);
    await screen.findByTestId("uninstall-keep-note");

    await user.click(screen.getByTestId("uninstall-open-confirm"));
    await user.click(
      screen.getByRole("button", { name: tEs("profile.uninstall.confirmButton") }),
    );

    expect(await screen.findByTestId("uninstall-done")).toBeInTheDocument();
  });
});

import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderHook, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ExistingDataStep } from "@/components/organisms/ExistingDataStep";
import { answerExistingData, getOnboardingStatus } from "@/api/onboarding";
import { listWorlds } from "@/api/wiki";
import { useOnboardingGate } from "@/hooks/useOnboardingGate";
import { renderWithLocale, tEs } from "@/__tests__/i18nTestUtils";
import type { ExistingDataStatus, OnboardingStatus } from "@/api/types";
import type { Mock } from "vitest";

vi.mock("@/api/onboarding", () => ({
  answerExistingData: vi.fn(),
  getOnboardingStatus: vi.fn(),
}));

vi.mock("@/api/wiki", () => ({
  listWorlds: vi.fn(),
}));

vi.mock("@/components/organisms/ContentFolderStep", () => ({
  ContentFolderStep: ({ onDone }: { onDone: () => void }) => (
    <div data-testid="content-folder-stub">
      <button type="button" onClick={onDone}>
        folder-done
      </button>
    </div>
  ),
}));

const existingData: ExistingDataStatus = {
  needs_answer: true,
  path: "/home/author/Documents/Demiurgos",
  worlds: 3,
  ideas: 5,
  last_activity: "2026-12-24T15:00:00Z",
};

describe("ExistingDataStep", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("shows the evidence and uses existing data on confirmation", async () => {
    (answerExistingData as Mock).mockResolvedValue({
      completed: false,
      existing_data: { ...existingData, needs_answer: false },
    });
    const onUsed = vi.fn();
    const user = userEvent.setup();
    renderWithLocale(<ExistingDataStep existingData={existingData} onUsed={onUsed} />);

    expect(screen.getByText(tEs("onboarding.existing.title"))).toBeInTheDocument();
    expect(screen.getByTestId("existing-path")).toHaveTextContent(existingData.path!);
    expect(screen.getByTestId("existing-worlds")).toHaveTextContent("3");
    expect(screen.getByTestId("existing-ideas")).toHaveTextContent("5");
    expect(screen.getByTestId("existing-last-activity")).toBeInTheDocument();

    await user.click(screen.getByTestId("existing-use"));
    await waitFor(() => expect(answerExistingData).toHaveBeenCalledWith("use"));
    expect(onUsed).toHaveBeenCalledTimes(1);
  });

  it("records new_folder and opens the content folder step", async () => {
    (answerExistingData as Mock).mockResolvedValue({
      completed: false,
      existing_data: { ...existingData, needs_answer: false },
    });
    const user = userEvent.setup();
    renderWithLocale(<ExistingDataStep existingData={existingData} onUsed={vi.fn()} />);

    await user.click(screen.getByTestId("existing-new-folder"));
    await waitFor(() =>
      expect(answerExistingData).toHaveBeenCalledWith("new_folder"),
    );
    expect(await screen.findByTestId("existing-pick-intro")).toBeInTheDocument();
    expect(screen.getByTestId("content-folder-stub")).toBeInTheDocument();
  });

  it("surfaces an answer failure and stays on the choice screen", async () => {
    (answerExistingData as Mock).mockRejectedValue(new Error("boom"));
    const onUsed = vi.fn();
    const user = userEvent.setup();
    renderWithLocale(<ExistingDataStep existingData={existingData} onUsed={onUsed} />);

    await user.click(screen.getByTestId("existing-use"));
    expect(await screen.findByRole("alert")).toHaveTextContent("boom");
    expect(onUsed).not.toHaveBeenCalled();
  });
});

function statusWith(existing: ExistingDataStatus | undefined): OnboardingStatus {
  return {
    completed: false,
    current_step: "step0",
    completed_steps: [],
    pending_steps: [],
    remote_pending: [],
    blocking_pending: [],
    existing_data: existing,
  };
}

describe("useOnboardingGate existing-data precedence", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("asks the existing-data question on a reinstall with worlds", async () => {
    (getOnboardingStatus as Mock).mockResolvedValue(statusWith(existingData));
    (listWorlds as Mock).mockResolvedValue([{ name: "mundo-uno" }]);
    const { result } = renderHook(() => useOnboardingGate());
    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(result.current.needsExistingData).toBe(true);
    expect(result.current.needsOnboarding).toBe(false);
  });

  it("does not ask once the question was answered", async () => {
    (getOnboardingStatus as Mock).mockResolvedValue(
      statusWith({ ...existingData, needs_answer: false }),
    );
    (listWorlds as Mock).mockResolvedValue([{ name: "mundo-uno" }]);
    const { result } = renderHook(() => useOnboardingGate());
    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(result.current.needsExistingData).toBe(false);
    expect(result.current.needsOnboarding).toBe(false);
  });

  it("keeps the normal first-run gate on a fresh install", async () => {
    (getOnboardingStatus as Mock).mockResolvedValue(
      statusWith({
        needs_answer: false,
        path: "/data/Demiurgos",
        worlds: 0,
        ideas: 0,
        last_activity: null,
      }),
    );
    (listWorlds as Mock).mockResolvedValue([]);
    const { result } = renderHook(() => useOnboardingGate());
    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(result.current.needsOnboarding).toBe(true);
    expect(result.current.needsExistingData).toBe(false);
  });
});

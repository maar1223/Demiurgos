import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "@/api/types";
import StructureReview from "@/components/organisms/StructureReview";
import type { StructureProposal } from "@/api/structureProposals";
import {
  applyStructureProposal,
  dismissStructureProposal,
  requestStructureConfirmation,
  requestStructureUndoConfirmation,
  undoStructureProposal,
} from "@/api/structureProposals";
import { getFileTree } from "@/api/wiki";

vi.mock("@/api/structureProposals", () => ({
  applyStructureProposal: vi.fn(),
  dismissStructureProposal: vi.fn(),
  requestStructureConfirmation: vi.fn(),
  requestStructureUndoConfirmation: vi.fn(),
  undoStructureProposal: vi.fn(),
}));

vi.mock("@/api/wiki", () => ({
  getFileTree: vi.fn(),
}));

const applyMock = vi.mocked(applyStructureProposal);
const dismissMock = vi.mocked(dismissStructureProposal);
const confirmMock = vi.mocked(requestStructureConfirmation);
const undoConfirmMock = vi.mocked(requestStructureUndoConfirmation);
const undoMock = vi.mocked(undoStructureProposal);
const treeMock = vi.mocked(getFileTree);

const moves = Array.from({ length: 8 }, (_, index) => ({
  kind: "move" as const,
  from: `lore/f${index}.md`,
  to: `lore/geografia/f${index}.md`,
}));

const proposal: StructureProposal = {
  proposal_id: "org-1",
  world: "Testworld",
  operations: [
    { kind: "create_folder", path: "lore/geografia" },
    ...moves,
  ],
  rationale: "Agrupar las fichas en geografía.",
  created_at_ms: 1,
  digest: "digest-1",
  affected_files: 8,
  counts: { create_folders: 1, moves: 8 },
};

function renderReview(overrides: Partial<Parameters<typeof StructureReview>[0]> = {}) {
  const onClose = vi.fn();
  const onChanged = vi.fn();
  render(
    <StructureReview
      mundo="Testworld"
      proposal={proposal}
      onClose={onClose}
      onChanged={onChanged}
      {...overrides}
    />,
  );
  return { onClose, onChanged };
}

describe("StructureReview", () => {
  beforeEach(() => {
    vi.resetAllMocks();
  });

  it("shows the structural preview with counts, folder and moved rows", () => {
    renderReview();

    expect(screen.getByText("Propuesta de organización")).toBeTruthy();
    expect(screen.getByText("Carpetas nuevas: 1")).toBeTruthy();
    expect(screen.getByText("Archivos movidos: 8")).toBeTruthy();
    expect(screen.getByText("geografia/")).toBeTruthy();
    expect(screen.getAllByTestId("structure-row-move")).toHaveLength(5);
    expect(screen.getByTestId("structure-approve")).toBeTruthy();
    expect(screen.getByTestId("structure-reject")).toBeTruthy();
  });

  it("expands the remaining moves", () => {
    renderReview();
    fireEvent.click(screen.getByTestId("structure-more"));
    expect(screen.getAllByTestId("structure-row-move")).toHaveLength(8);
    expect(screen.getByTestId("structure-more").textContent).toContain(
      "Mostrar menos",
    );
  });

  it("lists unchanged files when show all is requested", async () => {
    treeMock.mockResolvedValue([
      { name: "keep.md", path: "keep.md", is_dir: false },
      { name: "geografia", path: "geografia", is_dir: true, children: [] },
    ]);
    renderReview();

    fireEvent.click(screen.getByText("Ver todo"));

    await waitFor(() => expect(screen.getByText("sin cambios")).toBeTruthy());
    expect(treeMock).toHaveBeenCalledWith("Testworld", "lore");
  });

  it("requests a confirmation, applies, and reports the applied state", async () => {
    confirmMock.mockResolvedValue({
      token: "token-1",
      expires_at: "2099-01-01T00:00:00Z",
      digest: "digest-1",
    });
    applyMock.mockResolvedValue({
      success: true,
      applied_id: "applied-1",
      proposal_id: "org-1",
      operations: proposal.operations,
      affected_files: 8,
      undo_available: true,
    });
    const { onChanged } = renderReview();

    fireEvent.click(screen.getByTestId("structure-approve"));

    await waitFor(() =>
      expect(screen.getByTestId("structure-applied")).toBeTruthy(),
    );
    expect(confirmMock).toHaveBeenCalledWith("Testworld", "org-1");
    expect(applyMock).toHaveBeenCalledWith("Testworld", "org-1", "token-1");
    expect(onChanged).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId("structure-undo")).toBeTruthy();
  });

  it("shows the stale error state with approve disabled", async () => {
    confirmMock.mockRejectedValue(new ApiError(409, "stale"));
    renderReview();

    fireEvent.click(screen.getByTestId("structure-approve"));

    await waitFor(() =>
      expect(screen.getByTestId("structure-error")).toBeTruthy(),
    );
    expect(screen.getByText(/El mundo cambió/)).toBeTruthy();
    expect(
      (screen.getByText("Aprobar cambios") as HTMLButtonElement).disabled,
    ).toBe(true);
  });

  it("rejects through dismiss and closes the review", async () => {
    dismissMock.mockResolvedValue({ removed: true });
    const { onClose, onChanged } = renderReview();

    fireEvent.click(screen.getByTestId("structure-reject"));

    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1));
    expect(dismissMock).toHaveBeenCalledWith("Testworld", "org-1");
    expect(onChanged).toHaveBeenCalledTimes(1);
  });

  it("undoes an applied change through its confirmation token", async () => {
    confirmMock.mockResolvedValue({
      token: "token-1",
      expires_at: "2099-01-01T00:00:00Z",
      digest: "digest-1",
    });
    applyMock.mockResolvedValue({
      success: true,
      applied_id: "applied-1",
      proposal_id: "org-1",
      operations: proposal.operations,
      affected_files: 8,
      undo_available: true,
    });
    undoConfirmMock.mockResolvedValue({
      token: "token-undo",
      expires_at: "2099-01-01T00:00:00Z",
      digest: "post-digest",
    });
    undoMock.mockResolvedValue({ success: true, applied_id: "applied-1" });
    renderReview();

    fireEvent.click(screen.getByTestId("structure-approve"));
    await waitFor(() =>
      expect(screen.getByTestId("structure-applied")).toBeTruthy(),
    );
    fireEvent.click(screen.getByTestId("structure-undo"));

    await waitFor(() =>
      expect(screen.getByTestId("structure-undone")).toBeTruthy(),
    );
    expect(undoConfirmMock).toHaveBeenCalledWith("Testworld", "applied-1");
    expect(undoMock).toHaveBeenCalledWith("Testworld", "applied-1", "token-undo");
  });
});

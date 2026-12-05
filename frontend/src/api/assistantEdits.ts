import { apiFetch } from "@/api/client";
import type { EditProposal } from "@/api/types";

export interface PendingEditsResponse {
  count: number;
  items: EditProposal[];
}

/**
 * GET /api/{mundo}/edits/pending — the assistant's pending ficha-edit
 * proposals created at or after `since` (epoch ms). Read-only: accepting the
 * Diff still goes through the confirmation-gated `edit-confirmation` + `save`.
 */
export function fetchPendingEdits(
  mundo: string,
  since: number,
): Promise<PendingEditsResponse> {
  const url = `/api/${encodeURIComponent(mundo)}/edits/pending?since=${encodeURIComponent(
    String(since),
  )}`;
  return apiFetch<PendingEditsResponse>(url);
}

/** POST /api/{mundo}/edits/dismiss — drop a pending proposal the author rejected. */
export function dismissPendingEdit(
  mundo: string,
  proposalId: string,
): Promise<{ removed: boolean }> {
  const url = `/api/${encodeURIComponent(mundo)}/edits/dismiss`;
  return apiFetch<{ removed: boolean }>(url, {
    method: "POST",
    body: JSON.stringify({ proposal_id: proposalId }),
  });
}

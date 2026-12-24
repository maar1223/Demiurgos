import { apiFetch } from "@/api/client";

export type StructureOperation =
  | { kind: "create_folder"; path: string }
  | { kind: "move"; from: string; to: string };

/** A validated, diskless structural proposal awaiting the author's approval. */
export interface StructureProposal {
  proposal_id: string;
  world: string;
  operations: StructureOperation[];
  rationale: string;
  created_at_ms: number;
  digest: string;
  affected_files: number;
  counts: {
    create_folders: number;
    moves: number;
  };
}

export interface StructureProposalsResponse {
  count: number;
  items: StructureProposal[];
}

export interface StructureConfirmation {
  token: string;
  expires_at: string;
  digest: string;
}

export interface StructureApplyResult {
  success: boolean;
  applied_id: string;
  proposal_id: string;
  operations: StructureOperation[];
  affected_files: number;
  undo_available: boolean;
}

export interface StructureUndoResult {
  success: boolean;
  applied_id: string;
}

/** GET /api/{mundo}/structure/proposals — pending structural proposals. */
export function fetchStructureProposals(
  mundo: string,
): Promise<StructureProposalsResponse> {
  return apiFetch<StructureProposalsResponse>(
    `/api/${encodeURIComponent(mundo)}/structure/proposals`,
  );
}

/** POST /api/{mundo}/structure/dismiss — reject a pending proposal. */
export function dismissStructureProposal(
  mundo: string,
  proposalId: string,
): Promise<{ removed: boolean }> {
  return apiFetch<{ removed: boolean }>(
    `/api/${encodeURIComponent(mundo)}/structure/dismiss`,
    { method: "POST", body: JSON.stringify({ proposal_id: proposalId }) },
  );
}

/** POST /api/{mundo}/structure/confirmation — single-use approval token. */
export function requestStructureConfirmation(
  mundo: string,
  proposalId: string,
): Promise<StructureConfirmation> {
  return apiFetch<StructureConfirmation>(
    `/api/${encodeURIComponent(mundo)}/structure/confirmation`,
    { method: "POST", body: JSON.stringify({ proposal_id: proposalId }) },
  );
}

/** POST /api/{mundo}/structure/apply — apply the stored proposal. */
export function applyStructureProposal(
  mundo: string,
  proposalId: string,
  token: string,
): Promise<StructureApplyResult> {
  return apiFetch<StructureApplyResult>(
    `/api/${encodeURIComponent(mundo)}/structure/apply`,
    {
      method: "POST",
      body: JSON.stringify({ proposal_id: proposalId, token }),
    },
  );
}

/** POST /api/{mundo}/structure/undo-confirmation — single-use undo token. */
export function requestStructureUndoConfirmation(
  mundo: string,
  appliedId: string,
): Promise<StructureConfirmation> {
  return apiFetch<StructureConfirmation>(
    `/api/${encodeURIComponent(mundo)}/structure/undo-confirmation`,
    { method: "POST", body: JSON.stringify({ applied_id: appliedId }) },
  );
}

/** POST /api/{mundo}/structure/undo — reverse an applied change. */
export function undoStructureProposal(
  mundo: string,
  appliedId: string,
  token: string,
): Promise<StructureUndoResult> {
  return apiFetch<StructureUndoResult>(
    `/api/${encodeURIComponent(mundo)}/structure/undo`,
    {
      method: "POST",
      body: JSON.stringify({ applied_id: appliedId, token }),
    },
  );
}

import { requestJson } from "../../api/client";

export type RequestKind = "CONTINUATION" | "CONTRIBUTION";
export type RequestStatus =
  "PENDING" | "CLARIFICATION_REQUESTED" | "ACCEPTED" | "DECLINED" | "WITHDRAWN";
export type RequestAction =
  | "REQUESTED"
  | "REVISED"
  | "CLARIFICATION_REQUESTED"
  | "ACCEPTED"
  | "DECLINED"
  | "WITHDRAWN";
export type Decision = "ACCEPT" | "DECLINE" | "REQUEST_CLARIFICATION";
export type Box = "all" | "received" | "sent";

export interface PersonRef {
  id: string;
  display_name: string;
}

export interface OutputRef {
  id: string;
  output_type: string;
  title: string;
}

export interface RequestRevision {
  number: number;
  summary: string;
  plan: string;
  asks_for: string;
  created_at: string;
}

export interface RequestTransition {
  sequence: number;
  action: RequestAction;
  from_status: RequestStatus | null;
  to_status: RequestStatus;
  revision_number: number;
  note: string | null;
  actor: PersonRef;
  occurred_at: string;
}

export interface CollaborationRequest {
  id: string;
  kind: RequestKind;
  status: RequestStatus;
  direction: "SENT" | "RECEIVED";
  visibility: "PARTIES_ONLY";
  research_work_id: string;
  work_title: string;
  research_type: string;
  output: OutputRef | null;
  requester: PersonRef;
  recipient: PersonRef;
  revision: RequestRevision;
  clarification_rounds: number;
  max_clarification_rounds: number;
  created_at: string;
  updated_at: string;
  history: RequestTransition[];
  can_decide: boolean;
  can_request_clarification: boolean;
  can_withdraw: boolean;
  can_revise: boolean;
}

export interface Inbox {
  box: Box;
  counts: {
    all: number;
    received: number;
    sent: number;
    needs_decision: number;
  };
  items: CollaborationRequest[];
  next_cursor: string | null;
}

export interface EligibleWork {
  research_work_id: string;
  title: string;
  research_type: string;
  status: string;
  kind: RequestKind;
  registered_year: number;
  lead: PersonRef;
  outputs: OutputRef[];
}

export interface EligibleWorks {
  items: EligibleWork[];
  next_cursor: string | null;
}

export interface RequestContent {
  summary: string;
  plan: string;
  asks_for: string;
}

const API = "/api/v1";

export const collaborationKeys = {
  all: ["collaboration"] as const,
  inbox: (box: Box) => ["collaboration", "inbox", box] as const,
  request: (id: string) => ["collaboration", "request", id] as const,
  eligible: (kind: RequestKind | null, query: string) =>
    ["collaboration", "eligible", kind, query] as const,
};

function writeHeaders(csrfToken: string, idempotencyKey: string) {
  return { "X-CSRF-Token": csrfToken, "Idempotency-Key": idempotencyKey };
}

export function getInbox(
  box: Box,
  cursor: string | null,
  signal?: AbortSignal,
): Promise<Inbox> {
  const params = new URLSearchParams({ box, limit: "50" });
  if (cursor) params.set("cursor", cursor);
  return requestJson<Inbox>(`${API}/collaboration-requests?${params}`, {
    signal,
  });
}

export function getRequest(
  id: string,
  signal?: AbortSignal,
): Promise<CollaborationRequest> {
  return requestJson<CollaborationRequest>(
    `${API}/collaboration-requests/${id}`,
    { signal },
  );
}

export function getEligibleWorks(
  kind: RequestKind | null,
  query: string,
  cursor: string | null,
  signal?: AbortSignal,
): Promise<EligibleWorks> {
  const params = new URLSearchParams({ limit: "20" });
  if (kind) params.set("kind", kind);
  if (query) params.set("q", query);
  if (cursor) params.set("cursor", cursor);
  return requestJson<EligibleWorks>(
    `${API}/collaboration/eligible-works?${params}`,
    { signal },
  );
}

export function sendRequest(
  csrfToken: string,
  researchWorkId: string,
  body: RequestContent & {
    kind: RequestKind;
    research_output_id: string | null;
  },
  idempotencyKey: string,
): Promise<CollaborationRequest> {
  return requestJson<CollaborationRequest>(
    `${API}/research-works/${researchWorkId}/collaboration-requests`,
    {
      method: "POST",
      headers: writeHeaders(csrfToken, idempotencyKey),
      body,
    },
  );
}

export function decideRequest(
  csrfToken: string,
  requestId: string,
  body: { decision: Decision; revision_number: number; note: string | null },
  idempotencyKey: string,
): Promise<CollaborationRequest> {
  return requestJson<CollaborationRequest>(
    `${API}/collaboration-requests/${requestId}/decision`,
    {
      method: "POST",
      headers: writeHeaders(csrfToken, idempotencyKey),
      body,
    },
  );
}

export function withdrawRequest(
  csrfToken: string,
  requestId: string,
  idempotencyKey: string,
): Promise<CollaborationRequest> {
  return requestJson<CollaborationRequest>(
    `${API}/collaboration-requests/${requestId}/withdraw`,
    { method: "POST", headers: writeHeaders(csrfToken, idempotencyKey) },
  );
}

export function reviseRequest(
  csrfToken: string,
  requestId: string,
  body: RequestContent,
  idempotencyKey: string,
): Promise<CollaborationRequest> {
  return requestJson<CollaborationRequest>(
    `${API}/collaboration-requests/${requestId}/revisions`,
    {
      method: "POST",
      headers: writeHeaders(csrfToken, idempotencyKey),
      body,
    },
  );
}

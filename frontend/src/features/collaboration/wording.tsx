import type { ReactNode } from "react";

import type { BadgeTone } from "../../ui/status";
import type {
  CollaborationRequest,
  RequestKind,
  RequestTransition,
} from "./api";

/** The request's state as the reader sees it, always with a text label. */
export function statusOf(request: CollaborationRequest): {
  label: string;
  tone: BadgeTone;
} {
  const received = request.direction === "RECEIVED";
  switch (request.status) {
    case "PENDING":
      return received
        ? { label: "Needs your decision", tone: "info" }
        : { label: "Awaiting decision", tone: "neutral" };
    case "CLARIFICATION_REQUESTED":
      return received
        ? { label: "Awaiting clarification", tone: "neutral" }
        : { label: "Clarification requested", tone: "warning" };
    case "ACCEPTED":
      return { label: "Accepted", tone: "success" };
    case "DECLINED":
      return { label: "Declined", tone: "danger" };
    case "WITHDRAWN":
      return { label: "Withdrawn", tone: "neutral" };
  }
}

export const KIND_VERB: Record<RequestKind, string> = {
  CONTINUATION: "continue",
  CONTRIBUTION: "contribute to",
};

export const KIND_TITLE: Record<RequestKind, string> = {
  CONTINUATION: "Continue",
  CONTRIBUTION: "Contribute",
};

/** One line saying who wants what, from the reader's side. */
export function requestSentence(request: CollaborationRequest): ReactNode {
  const work = <strong>{request.work_title}</strong>;
  if (request.direction === "RECEIVED") {
    return (
      <>
        <strong>{request.requester.display_name}</strong> wants to{" "}
        {KIND_VERB[request.kind]} {work}
      </>
    );
  }
  if (request.kind === "CONTINUATION") {
    return (
      <>
        You asked <strong>{request.recipient.display_name}</strong> to continue{" "}
        {work}
      </>
    );
  }
  return <>You offered to contribute to {work}</>;
}

/** The other person in a request, from the reader's side. */
export function counterpartOf(request: CollaborationRequest) {
  return request.direction === "RECEIVED"
    ? request.requester
    : request.recipient;
}

export function visibilityLine(request: CollaborationRequest): string {
  return `Only you and ${counterpartOf(request).display_name} can see this request.`;
}

export function transitionTitle(
  step: RequestTransition,
  readerId: string,
): string {
  const who = step.actor.id === readerId ? "you" : step.actor.display_name;
  switch (step.action) {
    case "REQUESTED":
      return `Requested by ${who}`;
    case "REVISED":
      return `Revised by ${who}`;
    case "CLARIFICATION_REQUESTED":
      return `Clarification asked for by ${who}`;
    case "ACCEPTED":
      return `Accepted by ${who}`;
    case "DECLINED":
      return `Declined by ${who}`;
    case "WITHDRAWN":
      return `Withdrawn by ${who}`;
  }
}

/** What happens next, while the request is open. */
export function nextStep(request: CollaborationRequest): string | null {
  const received = request.direction === "RECEIVED";
  if (request.status === "PENDING") {
    return received
      ? "Your decision · pending"
      : `${request.recipient.display_name}'s decision · pending`;
  }
  if (request.status === "CLARIFICATION_REQUESTED") {
    return received
      ? `${request.requester.display_name}'s answer · pending`
      : "Your answer · pending";
  }
  return null;
}

/** The clarification question that is waiting for an answer, if any. */
export function openQuestion(
  request: CollaborationRequest,
): RequestTransition | null {
  if (request.status !== "CLARIFICATION_REQUESTED") return null;
  return (
    [...request.history]
      .reverse()
      .find((step) => step.action === "CLARIFICATION_REQUESTED") ?? null
  );
}

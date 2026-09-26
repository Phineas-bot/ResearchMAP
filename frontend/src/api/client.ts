export interface ApiProblem {
  code: string;
  message: string;
  details: Record<string, unknown>;
  request_id: string;
}

export interface ApiProblemResponse {
  error: ApiProblem;
}

export class ApiProblemError extends Error {
  readonly code: string;
  readonly details: Record<string, unknown>;
  readonly requestId: string;

  constructor(problem: ApiProblem) {
    super(problem.message);
    this.name = "ApiProblemError";
    this.code = problem.code;
    this.details = problem.details;
    this.requestId = problem.request_id;
  }
}

export function isApiProblemError(value: unknown): value is ApiProblemError {
  return (
    value instanceof ApiProblemError ||
    (isRecord(value) &&
      value.name === "ApiProblemError" &&
      typeof value.message === "string" &&
      typeof value.code === "string" &&
      isRecord(value.details) &&
      typeof value.requestId === "string")
  );
}

export type HttpMethod = "GET" | "POST" | "PUT" | "PATCH" | "DELETE";

export interface RequestJsonOptions {
  signal?: AbortSignal;
  acceptedStatuses?: readonly number[];
  method?: HttpMethod;
  body?: unknown;
  headers?: Record<string, string>;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function isApiProblemResponse(value: unknown): value is ApiProblemResponse {
  if (!isRecord(value) || !isRecord(value.error)) {
    return false;
  }
  const error = value.error;
  return (
    typeof error.code === "string" &&
    typeof error.message === "string" &&
    isRecord(error.details) &&
    typeof error.request_id === "string"
  );
}

export async function requestJson<T>(
  url: string,
  options: RequestJsonOptions = {},
): Promise<T> {
  const headers: Record<string, string> = {
    Accept: "application/json",
    ...options.headers,
  };
  if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
  }
  const response = await fetch(url, {
    method: options.method ?? "GET",
    headers,
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
    credentials: "same-origin",
    signal: options.signal,
  });
  const payload: unknown =
    response.status === 204
      ? undefined
      : await response.json().catch(() => undefined);
  const acceptedStatuses = options.acceptedStatuses ?? [200, 201, 204];

  if (acceptedStatuses.includes(response.status)) {
    return payload as T;
  }
  if (isApiProblemResponse(payload)) {
    throw new ApiProblemError(payload.error);
  }

  throw new ApiProblemError({
    code: "unexpected_response",
    message: `The API returned an unexpected status (${response.status}).`,
    details: { status: response.status },
    request_id: response.headers.get("X-Request-ID") ?? "unavailable",
  });
}

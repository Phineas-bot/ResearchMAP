import { requestJson } from "./client";

export type DependencyStatus = "ready" | "unavailable";

export interface DependencyReadiness {
  name: string;
  status: DependencyStatus;
  detail: string;
}

export interface SystemReadiness {
  status: "ready" | "degraded";
  dependencies: DependencyReadiness[];
}

export async function fetchSystemReadiness(
  signal?: AbortSignal,
): Promise<SystemReadiness> {
  return requestJson<SystemReadiness>("/api/v1/system/readiness", {
    signal,
    acceptedStatuses: [200, 503],
  });
}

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
  const response = await fetch("/api/v1/system/readiness", {
    headers: { Accept: "application/json" },
    signal,
  });

  if (response.status !== 200 && response.status !== 503) {
    throw new Error(`Readiness request failed with status ${response.status}`);
  }

  return (await response.json()) as SystemReadiness;
}

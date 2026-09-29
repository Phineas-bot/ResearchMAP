import { requestJson } from "../../api/client";

export type RepositorySyncStatus =
  | "never_synced"
  | "healthy"
  | "unavailable"
  | "authentication_failed"
  | "rate_limited"
  | "not_found";

export interface RepositoryMetadata {
  repository_id: string;
  url: string;
  owner: string;
  name: string;
  description: string | null;
  default_branch: string;
  primary_language: string | null;
  license_spdx: string | null;
  visibility: "public" | "private";
  archived: boolean;
  provider_updated_at: string;
}

export interface RepositoryLink {
  id: string;
  research_output_id: string;
  provider: "github";
  repository_url: string;
  repository_owner: string;
  repository_name: string;
  linked_at: string;
  can_manage: boolean;
  sync: {
    status: RepositorySyncStatus;
    provider: string | null;
    adapter_version: string | null;
    last_attempt_at: string | null;
    last_success_at: string | null;
    last_error_code: string | null;
    retry_at: string | null;
  };
  metadata: RepositoryMetadata | null;
}

export interface OutputRepositoryLink {
  research_output_id: string;
  can_manage: boolean;
  link: RepositoryLink | null;
}

const API = "/api/v1";

export const repositoryKeys = {
  output: (id: string) => ["research-outputs", id, "repository-link"] as const,
};

export function getRepositoryLink(
  outputId: string,
  signal?: AbortSignal,
): Promise<OutputRepositoryLink> {
  return requestJson<OutputRepositoryLink>(
    `${API}/research-outputs/${outputId}/repository-link`,
    { signal },
  );
}

export function linkRepository(
  csrfToken: string,
  outputId: string,
  repositoryUrl: string,
  idempotencyKey: string,
): Promise<RepositoryLink> {
  return requestJson<RepositoryLink>(
    `${API}/research-outputs/${outputId}/repositories`,
    {
      method: "POST",
      headers: {
        "X-CSRF-Token": csrfToken,
        "Idempotency-Key": idempotencyKey,
      },
      body: { repository_url: repositoryUrl },
    },
  );
}

export function syncRepository(
  csrfToken: string,
  linkId: string,
): Promise<RepositoryLink> {
  return requestJson<RepositoryLink>(`${API}/repository-links/${linkId}/sync`, {
    method: "POST",
    headers: { "X-CSRF-Token": csrfToken },
  });
}

export function unlinkRepository(
  csrfToken: string,
  linkId: string,
): Promise<void> {
  return requestJson<void>(`${API}/repository-links/${linkId}`, {
    method: "DELETE",
    headers: { "X-CSRF-Token": csrfToken },
  });
}

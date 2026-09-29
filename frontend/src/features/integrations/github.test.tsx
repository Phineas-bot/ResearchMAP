import { cleanup, fireEvent, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import {
  type Handler,
  header,
  json,
  me,
  mockApi,
  renderAt,
} from "../../test/api";
import { researchWork, workflowAt } from "../../test/workflows";

const software = {
  id: "o1",
  research_work_id: "w1",
  output_type: "SOFTWARE",
  title: "Occupancy sensor firmware",
  description: "Firmware for campus occupancy sensors.",
  created_by: { id: "u1", display_name: "Rui Researcher" },
  created_at: "2026-09-28T10:00:00Z",
};

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function page(routes: Record<string, Handler | Handler[]>) {
  return mockApi({
    "GET /api/v1/me": () => json(200, me()),
    "GET /api/v1/research-works/w1": () => json(200, researchWork()),
    "GET /api/v1/research-works/w1/workflow": () =>
      json(200, workflowAt("SUPERVISOR_REVIEW")),
    "GET /api/v1/research-works/w1/outputs": () =>
      json(200, {
        items: [software],
        allowed_types: ["ARTICLE", "SOFTWARE", "DATASET"],
        can_create: true,
      }),
    ...routes,
  });
}

describe("GitHub repository metadata", () => {
  it("keeps cached metadata visible with the current degraded status", async () => {
    page({
      "GET /api/v1/research-outputs/o1/repository-link": () =>
        json(200, {
          research_output_id: "o1",
          can_manage: true,
          link: {
            id: "g1",
            research_output_id: "o1",
            provider: "github",
            repository_url: "https://github.com/researchmap/sensor-firmware",
            repository_owner: "researchmap",
            repository_name: "sensor-firmware",
            linked_at: "2026-09-28T08:00:00Z",
            can_manage: true,
            sync: {
              status: "rate_limited",
              provider: "github",
              adapter_version: "github-rest-v1",
              last_attempt_at: "2026-09-29T10:00:00Z",
              last_success_at: "2026-09-28T08:30:00Z",
              last_error_code: "provider_rate_limited",
              retry_at: "2026-09-29T11:00:00Z",
            },
            metadata: {
              repository_id: "984321",
              url: "https://github.com/researchmap/sensor-firmware",
              owner: "researchmap",
              name: "sensor-firmware",
              description: "Firmware for the campus occupancy sensor study.",
              default_branch: "main",
              primary_language: "Rust",
              license_spdx: "MIT",
              visibility: "public",
              archived: false,
              provider_updated_at: "2026-09-28T08:30:00Z",
            },
          },
        }),
    });
    renderAt("/research-works/w1");

    const repository = await screen.findByRole("region", {
      name: "GitHub repository for Occupancy sensor firmware",
    });
    await within(repository).findByRole("link", {
      name: "researchmap/sensor-firmware",
    });
    expect(repository).toHaveTextContent("Rate limited");
    expect(repository).toHaveTextContent(
      "Showing the metadata from the last successful sync",
    );
    expect(repository).toHaveTextContent(
      "Firmware for the campus occupancy sensor study.",
    );
    expect(repository).toHaveTextContent("Rust");
    expect(repository).toHaveTextContent("MIT");
    expect(repository).not.toHaveTextContent(/stars|commits|score/i);
  });

  it("lets the owner link a valid GitHub repository with an idempotency key", async () => {
    const calls = page({
      "GET /api/v1/research-outputs/o1/repository-link": [
        () =>
          json(200, {
            research_output_id: "o1",
            can_manage: true,
            link: null,
          }),
        () =>
          json(200, {
            research_output_id: "o1",
            can_manage: true,
            link: null,
          }),
      ],
      "POST /api/v1/research-outputs/o1/repositories": () =>
        json(201, {
          id: "g1",
          research_output_id: "o1",
          provider: "github",
          repository_url: "https://github.com/researchmap/sensor-firmware",
          repository_owner: "researchmap",
          repository_name: "sensor-firmware",
          linked_at: "2026-09-29T10:00:00Z",
          can_manage: true,
          sync: {
            status: "never_synced",
            provider: null,
            adapter_version: null,
            last_attempt_at: null,
            last_success_at: null,
            last_error_code: null,
            retry_at: null,
          },
          metadata: null,
        }),
    });
    renderAt("/research-works/w1");

    const repository = await screen.findByRole("region", {
      name: "GitHub repository for Occupancy sensor firmware",
    });
    fireEvent.change(
      await within(repository).findByRole("textbox", {
        name: "GitHub repository URL",
      }),
      {
        target: {
          value: "https://github.com/researchmap/sensor-firmware",
        },
      },
    );
    fireEvent.click(
      within(repository).getByRole("button", { name: "Link repository" }),
    );

    await screen.findByText("Repository linked. Sync it to retrieve metadata.");
    const post = calls.find((call) => call.key.startsWith("POST"));
    expect(header(post?.init, "Idempotency-Key")).toMatch(/^[0-9a-f-]{36}$/);
    expect(JSON.parse(String(post?.init?.body))).toEqual({
      repository_url: "https://github.com/researchmap/sensor-firmware",
    });
  });
});

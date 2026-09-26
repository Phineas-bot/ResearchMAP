import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { WorkspacePage } from "./App";

function renderWorkspace() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <WorkspacePage />
    </QueryClientProvider>,
  );
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("workspace runtime status", () => {
  it("shows all dependency states when the stack is ready", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            status: "ready",
            dependencies: [
              {
                name: "postgres",
                status: "ready",
                detail: "accepting queries",
              },
              { name: "neo4j", status: "ready", detail: "accepting queries" },
              { name: "document_storage", status: "ready", detail: "writable" },
            ],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
      ),
    );

    renderWorkspace();

    expect(screen.getByRole("status")).toHaveTextContent(
      "Checking the local stack",
    );
    expect(
      await screen.findByText("The local stack is ready."),
    ).toBeInTheDocument();
    expect(screen.getByText("PostgreSQL + pgvector")).toBeInTheDocument();
    expect(screen.getByText("Neo4j graph")).toBeInTheDocument();
    expect(screen.getByText("Document storage")).toBeInTheDocument();
  });

  it("shows actionable degraded status returned with HTTP 503", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            status: "degraded",
            dependencies: [
              {
                name: "neo4j",
                status: "unavailable",
                detail: "unavailable; check the Neo4j service",
              },
            ],
          }),
          { status: 503, headers: { "Content-Type": "application/json" } },
        ),
      ),
    );

    renderWorkspace();

    expect(
      await screen.findByText("The workspace is running in degraded mode."),
    ).toBeVisible();
    expect(
      screen.getByText("unavailable; check the Neo4j service"),
    ).toBeVisible();
  });

  it("shows a retry action when the API cannot be reached", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockRejectedValue(new TypeError("network unavailable")),
    );

    renderWorkspace();

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The API cannot be reached",
    );
    expect(screen.getByRole("button", { name: "Retry check" })).toBeEnabled();
  });

  it("shows the API problem message and request reference", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            error: {
              code: "service_unavailable",
              message: "The service is temporarily unavailable.",
              details: {},
              request_id: "82a66293-6d12-491f-a461-70e7392b1277",
            },
          }),
          { status: 500, headers: { "Content-Type": "application/json" } },
        ),
      ),
    );

    renderWorkspace();

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The service is temporarily unavailable.",
    );
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Reference: 82a66293-6d12-491f-a461-70e7392b1277",
    );
  });
});

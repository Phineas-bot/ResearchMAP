import { describe, expect, it, vi } from "vitest";

import { requestJson } from "./client";

describe("API client", () => {
  it("raises a typed error for the backend problem contract", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            error: {
              code: "validation_failed",
              message: "The request contains invalid fields.",
              details: { field_errors: [] },
              request_id: "82a66293-6d12-491f-a461-70e7392b1277",
            },
          }),
          { status: 422, headers: { "Content-Type": "application/json" } },
        ),
      ),
    );

    const request = requestJson("/api/v1/example");

    await expect(request).rejects.toMatchObject({
      name: "ApiProblemError",
      code: "validation_failed",
      message: "The request contains invalid fields.",
      requestId: "82a66293-6d12-491f-a461-70e7392b1277",
    });
  });
});

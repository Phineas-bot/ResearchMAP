import { describe, expect, it } from "vitest";

import { navigationFor } from "./navigation";

const labels = (capabilities: string[]) =>
  navigationFor(capabilities).map((item) => item.label);

describe("role-aware navigation", () => {
  it("shows only the dashboard without capabilities", () => {
    expect(labels([])).toEqual(["Dashboard"]);
  });

  it("maps each capability to its workspace area", () => {
    expect(labels(["workspace.research"])).toEqual([
      "Dashboard",
      "Proposals",
      "Research",
      "Discover",
      "Collaboration",
    ]);
    expect(labels(["workspace.department", "users.read_scoped"])).toEqual([
      "Dashboard",
      "Discover",
      "Coverage",
      "Audit",
      "Historical import",
      "Review queue",
      "Research portfolio",
    ]);
    // Supervisors and examiners reach the same exact-version review workspace.
    expect(navigationFor(["workspace.supervision"]).at(-1)).toEqual({
      to: "/research-reviews",
      label: "Supervision",
      capability: "workspace.supervision",
    });
    expect(labels(["workspace.faculty", "users.read_scoped"])).toEqual([
      "Dashboard",
      "Discover",
      "Coverage",
      "Audit",
      "Historical import",
      "Research portfolio",
      "Research reviews",
      "Standards",
      "Publication requests",
    ]);
  });

  it("gives system administrators no academic workspace", () => {
    expect(labels(["identity.administration", "users.read_scoped"])).toEqual([
      "Dashboard",
      "Audit",
      "User administration",
    ]);
  });
});

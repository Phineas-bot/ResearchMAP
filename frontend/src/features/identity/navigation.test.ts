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
      "Historical import",
      "Review queue",
      "Research portfolio",
    ]);
    // A supervisor supervises and examines (RM-100): one link to the review workspace.
    expect(labels(["workspace.supervision", "workspace.review"])).toEqual([
      "Dashboard",
      "Discover",
      "Supervision",
    ]);
    expect(
      navigationFor(["workspace.supervision", "workspace.review"]).filter(
        (item) => item.to === "/research-reviews",
      ),
    ).toHaveLength(1);
    expect(labels(["workspace.review"])).toContain("Supervision");
    expect(labels(["workspace.faculty", "users.read_scoped"])).toEqual([
      "Dashboard",
      "Discover",
      "Coverage",
      "Historical import",
      "Research portfolio",
      "Research reviews",
      "Standards",
      "Publication requests",
    ]);
  });

  it("offers the audit only to institution administrators (RM-102)", () => {
    expect(labels(["workspace.research_administration"])).toContain("Audit");
    expect(labels(["identity.administration"])).toContain("Audit");
    expect(labels(["workspace.department"])).not.toContain("Audit");
    expect(labels(["workspace.faculty"])).not.toContain("Audit");
  });

  it("gives system administrators no academic workspace", () => {
    expect(labels(["identity.administration", "users.read_scoped"])).toEqual([
      "Dashboard",
      "Audit",
      "User administration",
    ]);
  });
});

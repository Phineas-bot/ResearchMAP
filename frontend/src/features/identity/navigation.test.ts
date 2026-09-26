import { describe, expect, it } from "vitest";

import { navigationFor } from "./navigation";

const labels = (capabilities: string[]) =>
  navigationFor(capabilities).map((item) => item.label);

describe("role-aware navigation", () => {
  it("shows only the overview without capabilities", () => {
    expect(labels([])).toEqual(["Overview"]);
  });

  it("maps each capability to its workspace area", () => {
    expect(labels(["workspace.research"])).toEqual([
      "Overview",
      "My research",
      "My proposals",
    ]);
    expect(labels(["workspace.department", "users.read_scoped"])).toEqual([
      "Overview",
      "Department",
    ]);
  });

  it("gives system administrators no academic workspace", () => {
    expect(labels(["identity.administration", "users.read_scoped"])).toEqual([
      "Overview",
      "User administration",
    ]);
  });
});

import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import indexHtml from "../../index.html?raw";
import { json, me, mockApi, readiness, renderAt } from "../test/api";
import { AppearanceMenu } from "../ui/AppearanceMenu";
import {
  APPEARANCE_KEY,
  setAppearance,
  startAppearance,
  themeFor,
} from "./appearance";

/** A device that prefers dark (or not), with a way to switch it. */
function device(prefersDark: boolean) {
  const listeners: (() => void)[] = [];
  const query = {
    matches: prefersDark,
    addEventListener: (_type: string, listener: () => void) =>
      listeners.push(listener),
  };
  vi.stubGlobal(
    "matchMedia",
    vi.fn(() => query),
  );
  return {
    switchTo(dark: boolean) {
      query.matches = dark;
      for (const listener of listeners) listener();
    },
  };
}

const theme = () => document.documentElement.dataset.theme;

afterEach(() => {
  cleanup();
  setAppearance("system");
  window.localStorage.clear();
  delete document.documentElement.dataset.theme;
  vi.unstubAllGlobals();
});

describe("appearance (RM-109)", () => {
  it("resolves System from the device and keeps Light and Dark as chosen", () => {
    expect(themeFor("system", true)).toBe("dark");
    expect(themeFor("system", false)).toBe("light");
    expect(themeFor("light", true)).toBe("light");
    expect(themeFor("dark", false)).toBe("dark");
  });

  it("remembers a choice in this browser and follows the device while it is System", () => {
    const phone = device(false);
    startAppearance();
    expect(theme()).toBe("light");

    phone.switchTo(true);
    expect(theme()).toBe("dark");

    setAppearance("light");
    expect(window.localStorage.getItem(APPEARANCE_KEY)).toBe("light");
    phone.switchTo(true);
    expect(theme()).toBe("light");

    setAppearance("system");
    expect(window.localStorage.getItem(APPEARANCE_KEY)).toBeNull();
    expect(theme()).toBe("dark");
  });

  it("applies the remembered choice before the first paint", () => {
    const script = /<script>([\s\S]*?)<\/script>/.exec(indexHtml)?.[1];
    expect(script).toBeDefined();
    const run = new Function(script ?? "");

    device(true);
    run();
    expect(theme()).toBe("dark");

    window.localStorage.setItem(APPEARANCE_KEY, "light");
    run();
    expect(theme()).toBe("light");

    vi.unstubAllGlobals();
    device(false);
    window.localStorage.setItem(APPEARANCE_KEY, "dark");
    run();
    expect(theme()).toBe("dark");
  });

  it("offers System, Light and Dark in the account menu", async () => {
    device(false);
    startAppearance();
    mockApi({
      "GET /api/v1/me": () => json(200, me()),
      "GET /api/v1/proposals": () =>
        json(200, { items: [], page: 1, page_size: 100, total: 0 }),
      "GET /api/v1/system/readiness": readiness,
    });
    renderAt("/workspace");

    const account = await screen.findByRole("button", { name: "Account: Rui" });
    fireEvent.keyDown(account, { key: "Enter" });
    const options = await screen.findAllByRole("menuitemradio");
    expect(options.map((option) => option.textContent)).toEqual([
      "System",
      "Light",
      "Dark",
    ]);
    expect(screen.getByRole("menuitemradio", { name: "System" })).toBeChecked();
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Dark" }));

    expect(theme()).toBe("dark");
    expect(window.localStorage.getItem(APPEARANCE_KEY)).toBe("dark");
    fireEvent.keyDown(account, { key: "Enter" });
    expect(
      await screen.findByRole("menuitemradio", { name: "Dark" }),
    ).toBeChecked();
  });

  it("offers an icon-only button in the public header (RM-114)", async () => {
    device(false);
    startAppearance();
    render(<AppearanceMenu />);

    const button = screen.getByRole("button", { name: "Appearance: System" });
    expect(button).toHaveTextContent("");
    fireEvent.keyDown(button, { key: "Enter" });
    const options = await screen.findAllByRole("menuitemradio");
    expect(options.map((option) => option.textContent)).toEqual([
      "System",
      "Light",
      "Dark",
    ]);
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Dark" }));

    expect(theme()).toBe("dark");
    expect(
      screen.getByRole("button", { name: "Appearance: Dark" }),
    ).toBeInTheDocument();
  });
});

import {
  act,
  cleanup,
  fireEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import {
  type Handler,
  json,
  me,
  mockApi,
  problem,
  renderAt,
  signedOut,
} from "../../test/api";
import type { PublicResearch } from "./api";
import { AREA_MS } from "./ChangingAreas";
import { SLIDE_MS } from "./HeroSlideshow";
import { heroPhotosFrom } from "./site";

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

function record(n: number): PublicResearch {
  return {
    identifier: `RM-${String(n).padStart(32, "0")}`,
    title: `Published study ${n}`,
    public_summary: `Summary of study ${n}.`,
    research_type: "MASTERS_THESIS",
    output_type: "DATASET",
    faculty: "Faculty of Science",
    department: "Computer Science",
    authors: ["Rui Researcher"],
    research_areas: ["Building energy"],
    published_on: "2026-10-01",
    full_text: { available: n === 1, media_type: null, available_from: null },
  };
}

const AREAS = Array.from({ length: 14 }, (_, index) => ({
  name: `Area ${String.fromCharCode(65 + index)}`,
  count: 20 - index,
}));

function publicData(total: number): Record<string, Handler> {
  return {
    "GET /api/v1/public/research": (_init, url) =>
      json(200, {
        items: Array.from({ length: Math.min(total, 6) }, (_, i) =>
          record(i + 1),
        ),
        total,
        page: 1,
        page_size: Number(url.searchParams.get("page_size") ?? 20),
      }),
    "GET /api/v1/public/research-areas": () =>
      json(200, { items: total ? AREAS : [] }),
    "GET /api/v1/public/faculties": () =>
      json(200, {
        faculties: total
          ? [
              {
                name: "Faculty of Science",
                count: total,
                departments: [{ name: "Computer Science", count: total }],
              },
            ]
          : [],
        other_departments: [],
      }),
  };
}

const PHOTOS = [
  { src: "/institution/lab.jpg", alt: "Students building robots in the lab" },
  { src: "/institution/hall.webp", alt: "Graduates filling the hall" },
  {
    src: "/institution/stage.webp",
    alt: "A graduate receiving her certificate",
  },
];

describe("public homepage (RM-097)", () => {
  it("shows published research to a signed-out visitor", async () => {
    mockApi({
      "GET /api/v1/me": signedOut,
      ...publicData(248),
    });
    renderAt("/");

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "Published research",
      }),
    ).toBeInTheDocument();
    const cards = await screen.findByRole("list", {
      name: "Recently published research",
    });
    expect(within(cards).getAllByRole("listitem")).toHaveLength(6);
    expect(
      within(cards).getByRole("link", { name: "Published study 1" }),
    ).toHaveAttribute("href", "/public/research/" + record(1).identifier);
    expect(cards).toHaveTextContent(
      "Master's thesis · Dataset · Computer Science",
    );

    const figures = await screen.findByRole("region", { name: "Key figures" });
    expect(
      within(figures).getByRole("link", { name: "248 published works" }),
    ).toHaveAttribute("href", "/public/research");
    expect(
      within(figures).getByRole("button", { name: "14 research areas" }),
    ).toHaveAttribute("aria-expanded", "false");
    expect(
      within(figures).getByRole("button", { name: "1 faculties represented" }),
    ).toBeInTheDocument();

    // The 12 busiest areas, then a link to all of them.
    const areas = await screen.findByRole("region", {
      name: "Explore by research area",
    });
    const links = within(areas).getAllByRole("link");
    expect(links[0]).toHaveAccessibleName("Area A 20 published works");
    expect(links[0]).toHaveAttribute("href", "/public/research?area=Area+A");
    expect(within(areas).queryByText("Area M")).not.toBeInTheDocument();
    expect(
      within(areas).getByRole("link", { name: "All 14 research areas" }),
    ).toHaveAttribute("href", "/public/research");

    const faculties = screen.getByRole("region", {
      name: "Explore by faculty and department",
    });
    expect(
      within(faculties).getByRole("link", { name: "Faculty of Science" }),
    ).toHaveAttribute("href", "/public/research?faculty=Faculty+of+Science");
    expect(
      within(
        within(faculties).getByRole("list", {
          name: "Departments of Faculty of Science",
        }),
      ).getByRole("link"),
    ).toHaveAttribute(
      "href",
      "/public/research?faculty=Faculty+of+Science&department=Computer+Science",
    );

    const banner = screen.getByRole("banner");
    expect(
      within(banner).getByRole("link", { name: "Sign in" }),
    ).toHaveAttribute("href", "/sign-in");
    expect(
      screen.queryByRole("link", { name: "Go to your workspace" }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByText(/Only research the institution has approved/),
    ).toBeVisible();
  });

  it("offers a signed-in user the way back to the workspace", async () => {
    mockApi({ "GET /api/v1/me": () => json(200, me()), ...publicData(3) });
    renderAt("/");

    const links = await screen.findAllByRole("link", {
      name: "Go to your workspace",
    });
    expect(links).toHaveLength(2);
    for (const link of links)
      expect(link).toHaveAttribute("href", "/workspace");
    expect(screen.queryByRole("link", { name: "Sign in" })).toBeNull();
    expect(screen.getByText(/You're signed in/)).toBeInTheDocument();
  });

  it("hides the key figures below ten published works", async () => {
    mockApi({ "GET /api/v1/me": signedOut, ...publicData(7) });
    renderAt("/");

    await screen.findByRole("list", { name: "Recently published research" });
    await screen.findByRole("region", { name: "Explore by research area" });
    expect(screen.queryByRole("region", { name: "Key figures" })).toBeNull();
  });

  it("opens the public search from the homepage search box", async () => {
    const seen: URL[] = [];
    const data = publicData(12);
    mockApi({
      "GET /api/v1/me": signedOut,
      ...data,
      "GET /api/v1/public/research": (init, url) => {
        seen.push(url);
        return data["GET /api/v1/public/research"](init, url);
      },
    });
    renderAt("/");

    const search = await screen.findByRole("searchbox", {
      name: "Search published research",
    });
    fireEvent.change(search, { target: { value: "mobile money" } });
    fireEvent.click(screen.getByRole("button", { name: "Search" }));

    // The public search page, with the query filled in and sent.
    expect(await screen.findByLabelText("Search")).toHaveValue("mobile money");
    await waitFor(() =>
      expect(
        seen.some((url) => url.searchParams.get("q") === "mobile money"),
      ).toBe(true),
    );
    // The homepage asked for six recent records.
    expect(seen[0].searchParams.get("page_size")).toBe("6");
  });

  it("doesn't guess the session when it can't be checked", async () => {
    mockApi({
      "GET /api/v1/me": () =>
        problem(503, "service_unavailable", "Service unavailable."),
      ...publicData(3),
    });
    renderAt("/");

    const links = await screen.findAllByRole("link", {
      name: "Open the workspace",
    });
    expect(links).toHaveLength(2);
    for (const link of links)
      expect(link).toHaveAttribute("href", "/workspace");
    expect(screen.queryByRole("link", { name: "Sign in" })).toBeNull();
    expect(
      screen.getByText(/We couldn't check whether you're signed in/),
    ).toBeInTheDocument();
  });

  it("links other departments only to research published without a faculty", async () => {
    mockApi({
      "GET /api/v1/me": signedOut,
      ...publicData(3),
      "GET /api/v1/public/faculties": () =>
        json(200, {
          faculties: [],
          other_departments: [{ name: "Public Health", count: 2 }],
        }),
    });
    renderAt("/");

    const others = await screen.findByRole("list", {
      name: "Other departments",
    });
    expect(within(others).getByRole("link")).toHaveAttribute(
      "href",
      "/public/research?department=Public+Health&without_faculty=true",
    );
  });

  it("focuses an error summary when the search is too long", async () => {
    const seen: URL[] = [];
    const data = publicData(3);
    mockApi({
      "GET /api/v1/me": signedOut,
      ...data,
      "GET /api/v1/public/research": (init, url) => {
        seen.push(url);
        return data["GET /api/v1/public/research"](init, url);
      },
    });
    renderAt("/");

    const search = await screen.findByRole("searchbox", {
      name: "Search published research",
    });
    fireEvent.change(search, { target: { value: "x".repeat(201) } });
    fireEvent.click(screen.getByRole("button", { name: "Search" }));

    const summary = await screen.findByRole("alert");
    expect(summary).toHaveTextContent("Use 200 characters or fewer.");
    await waitFor(() => expect(summary).toHaveFocus());
    // Still on the homepage: nothing was searched.
    expect(seen.every((url) => !url.searchParams.has("q"))).toBe(true);
    expect(search).toHaveAttribute("aria-invalid", "true");
  });

  it("explains an empty portal and a failed load", async () => {
    mockApi({
      "GET /api/v1/me": signedOut,
      ...publicData(0),
    });
    renderAt("/");

    expect(
      await screen.findByText("No research has been published yet"),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("region", { name: "Explore by research area" }),
    ).toBeNull();
    cleanup();

    mockApi({
      "GET /api/v1/me": signedOut,
      ...publicData(3),
      "GET /api/v1/public/research": [
        () => problem(503, "service_unavailable", "Service unavailable."),
        publicData(3)["GET /api/v1/public/research"],
      ],
    });
    renderAt("/");
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Published research couldn't be loaded");
    fireEvent.click(within(alert).getByRole("button", { name: "Try again" }));
    expect(
      await screen.findByRole("list", { name: "Recently published research" }),
    ).toBeInTheDocument();
  });

  it("uses the deployment's introduction, contact and policy links", async () => {
    vi.stubEnv("VITE_PUBLIC_INTRODUCTION", "Research from our four faculties.");
    vi.stubEnv("VITE_PUBLIC_CONTACT_EMAIL", "research@ictuniversity.edu.cm");
    vi.stubEnv(
      "VITE_PUBLIC_PRIVACY_URL",
      "https://ictuniversity.edu.cm/privacy",
    );
    mockApi({ "GET /api/v1/me": signedOut, ...publicData(3) });
    renderAt("/");

    expect(
      await screen.findByText("Research from our four faculties."),
    ).toBeInTheDocument();
    const footer = screen.getByRole("contentinfo");
    expect(
      within(footer).getByRole("link", {
        name: "research@ictuniversity.edu.cm",
      }),
    ).toHaveAttribute("href", "mailto:research@ictuniversity.edu.cm");
    expect(
      within(footer).getByRole("link", { name: "Privacy notice" }),
    ).toHaveAttribute("href", "https://ictuniversity.edu.cm/privacy");
    // Not set, so not shown.
    expect(
      within(footer).queryByRole("link", { name: "Accessibility statement" }),
    ).toBeNull();
  });

  it("filters the public search by an exact faculty and department", async () => {
    const seen: URL[] = [];
    mockApi({
      "GET /api/v1/public/research": (_init, url) => {
        seen.push(url);
        return json(200, {
          items: [record(1)],
          total: 1,
          page: 1,
          page_size: 20,
        });
      },
      "GET /api/v1/public/research-areas": () => json(200, { items: [] }),
    });
    renderAt(
      "/public/research?faculty=Faculty+of+Science&department=Computer+Science",
    );

    expect(
      await screen.findByText("Computer Science, Faculty of Science"),
    ).toBeInTheDocument();
    expect(seen[0].searchParams.get("faculty")).toBe("Faculty of Science");
    expect(seen[0].searchParams.get("department")).toBe("Computer Science");
    fireEvent.click(screen.getByRole("button", { name: "Show all faculties" }));
    await waitFor(() =>
      expect(
        screen.queryByText("Computer Science, Faculty of Science"),
      ).toBeNull(),
    );
    const last = seen[seen.length - 1];
    expect(last.searchParams.has("faculty")).toBe(false);
  });
});

describe("homepage refresh (RM-114)", () => {
  it("opens the figure lists on hover and pins them on a click", async () => {
    mockApi({ "GET /api/v1/me": signedOut, ...publicData(248) });
    renderAt("/");

    const figures = await screen.findByRole("region", { name: "Key figures" });
    const areas = within(figures).getByRole("button", {
      name: "14 research areas",
    });
    fireEvent.pointerEnter(areas.parentElement as HTMLElement);
    const list = await screen.findByRole("list", { name: "Research areas" });
    expect(areas).toHaveAttribute("aria-expanded", "true");
    const rows = within(list).getAllByRole("link");
    expect(rows).toHaveLength(14);
    expect(rows[0]).toHaveAccessibleName("Area A 20 published works");
    expect(rows[0]).toHaveAttribute("href", "/public/research?area=Area+A");
    // Hover isn't enough to keep it: moving away closes it.
    fireEvent.pointerLeave(areas.parentElement as HTMLElement);
    await waitFor(() =>
      expect(screen.queryByRole("list", { name: "Research areas" })).toBeNull(),
    );

    // A click (or tap, or Enter) opens and pins it; moving away leaves it open.
    fireEvent.click(areas);
    await screen.findByRole("list", { name: "Research areas" });
    fireEvent.pointerLeave(areas.parentElement as HTMLElement);
    await new Promise((resolve) => setTimeout(resolve, 300));
    expect(screen.getByRole("list", { name: "Research areas" })).toBeVisible();
    fireEvent.keyDown(document.activeElement ?? document.body, {
      key: "Escape",
    });
    await waitFor(() =>
      expect(screen.queryByRole("list", { name: "Research areas" })).toBeNull(),
    );

    fireEvent.click(
      within(figures).getByRole("button", { name: "1 faculties represented" }),
    );
    const faculties = await screen.findByRole("list", {
      name: "Faculties and departments",
    });
    const departments = within(faculties).getByRole("list", {
      name: "Departments of Faculty of Science",
    });
    expect(within(departments).getByRole("link")).toHaveAttribute(
      "href",
      "/public/research?faculty=Faculty+of+Science&department=Computer+Science",
    );
    expect(
      screen.getByRole("link", { name: "Browse all research" }),
    ).toHaveAttribute("href", "/public/research");
  });

  it("changes the research area until the words are clicked", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
    mockApi({ "GET /api/v1/me": signedOut, ...publicData(248) });
    renderAt("/");

    expect(
      await screen.findByText(
        "Theses, projects and faculty research in 14 research areas.",
      ),
    ).toHaveClass("visually-hidden");
    const words = screen.getByRole("button", {
      name: "Pause the changing research areas",
    });
    expect(words).toHaveTextContent("Area A");
    act(() => vi.advanceTimersByTime(AREA_MS));
    expect(words).toHaveTextContent("Area B");

    fireEvent.click(words);
    expect(words).toHaveAccessibleName("Resume the changing research areas");
    act(() => vi.advanceTimersByTime(AREA_MS * 3));
    expect(words).toHaveTextContent("Area B");
    expect(words).not.toHaveTextContent("Area C");
  });

  it("keeps the research area still with reduced motion", async () => {
    vi.stubGlobal(
      "matchMedia",
      vi.fn((query: string) => ({
        matches: query.includes("reduce"),
        addEventListener: () => {},
        removeEventListener: () => {},
      })),
    );
    mockApi({ "GET /api/v1/me": signedOut, ...publicData(248) });
    renderAt("/");

    await screen.findByText(
      "Theses, projects and faculty research in 14 research areas.",
    );
    expect(
      screen.queryByRole("button", { name: /changing research areas/ }),
    ).toBeNull();
  });

  it("shows the configured photos as a slideshow beside the text", async () => {
    vi.stubEnv("VITE_PUBLIC_HERO_PHOTOS", JSON.stringify(PHOTOS));
    vi.stubEnv(
      "VITE_PUBLIC_INSIDE_PHOTO",
      JSON.stringify({ src: "/institution/staff.webp", alt: "Staff in gowns" }),
    );
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
    mockApi({ "GET /api/v1/me": signedOut, ...publicData(12) });
    renderAt("/");

    const photos = await screen.findByRole("group", {
      name: "Photos from the university",
    });
    expect(
      within(photos).getByRole("img", { name: PHOTOS[0]!.alt }),
    ).toBeInTheDocument();
    // Only the current photo is announced.
    expect(within(photos).getAllByRole("img")).toHaveLength(1);
    const dots = within(
      screen.getByRole("group", { name: "Choose a photo" }),
    ).getAllByRole("button");
    expect(dots.map((dot) => dot.getAttribute("aria-label"))).toEqual([
      "Photo 1 of 3",
      "Photo 2 of 3",
      "Photo 3 of 3",
    ]);
    expect(dots[0]).toHaveAttribute("aria-current", "true");

    act(() => vi.advanceTimersByTime(SLIDE_MS));
    expect(dots[1]).toHaveAttribute("aria-current", "true");
    expect(
      within(photos).getByRole("img", { name: PHOTOS[1]!.alt }),
    ).toBeInTheDocument();

    const inside = screen.getByRole("region", {
      name: "For students and staff",
    });
    expect(
      within(inside).getByRole("img", { name: "Staff in gowns" }),
    ).toHaveAttribute("src", "/institution/staff.webp");

    // A dot chooses a photo and stops the slideshow.
    fireEvent.click(dots[2]!);
    act(() => vi.advanceTimersByTime(SLIDE_MS * 2));
    expect(dots[2]).toHaveAttribute("aria-current", "true");
  });

  it("keeps the plain hero without photos, and drops unusable ones", async () => {
    mockApi({ "GET /api/v1/me": signedOut, ...publicData(12) });
    renderAt("/");

    await screen.findByRole("heading", { level: 1 });
    expect(screen.queryByRole("group", { name: /Photos from/ })).toBeNull();
    expect(
      within(
        screen.getByRole("region", { name: "For students and staff" }),
      ).queryByRole("img"),
    ).toBeNull();

    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    expect(heroPhotosFrom("not json")).toEqual([]);
    expect(
      heroPhotosFrom(
        JSON.stringify([
          { src: "/institution/lab.jpg", alt: "The lab" },
          { src: "javascript:alert(1)", alt: "Bad" },
          { src: "/institution/hall.webp" },
        ]),
      ),
    ).toEqual([{ src: "/institution/lab.jpg", alt: "The lab" }]);
    expect(warn).toHaveBeenCalled();
    warn.mockRestore();
  });

  it("leaves out the changing line when nothing lists a research area", async () => {
    mockApi({
      "GET /api/v1/me": signedOut,
      ...publicData(2),
      "GET /api/v1/public/research-areas": () => json(200, { items: [] }),
    });
    renderAt("/");

    await screen.findByRole("list", { name: "Recently published research" });
    expect(
      screen.queryByText(/Theses, projects and faculty research on/),
    ).toBeNull();
    expect(screen.queryByText(/research areas\.$/)).toBeNull();
  });
});

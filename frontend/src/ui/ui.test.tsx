import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { useState } from "react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiProblemError } from "../api/client";
import { AdvisoryPanel } from "./AdvisoryPanel";
import { StatusBadge } from "./Badge";
import { Disclosure } from "./Disclosure";
import { ErrorSummary } from "./ErrorSummary";
import { Field, PasswordInput } from "./Field";
import { RevisionTrail } from "./RevisionTrail";
import { SegmentedControl } from "./SegmentedControl";
import { EmptyState, Notice, ProblemNotice, Skeleton } from "./States";
import { Tabs } from "./Tabs";
import { formatExact, formatWaiting, formatWhen, greeting } from "./time";
import { Rev } from "./When";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const problem = new ApiProblemError({
  code: "service_unavailable",
  message: "The service is temporarily unavailable.",
  details: {},
  request_id: "7f3c2a90-5d1e-4b8a-9c61-2e0d4f7a8b13",
});

describe("status and identifiers", () => {
  it.each([
    ["draft", "Draft", "badge--neutral"],
    ["SUBMITTED", "Submitted", "badge--info"],
    ["under_review", "In review", "badge--warning"],
    ["revision_requested", "Revision requested", "badge--attention"],
    ["approved", "Approved", "badge--success"],
    ["rejected", "Rejected", "badge--danger"],
  ])("labels the %s status in words", (status, label, tone) => {
    render(<StatusBadge status={status} />);
    expect(screen.getByText(label)).toHaveClass("badge", tone);
  });

  it("shows revision numbers in monospace and reads them as words", () => {
    render(<Rev n={3} />);
    expect(screen.getByText("r3")).toHaveAttribute("aria-hidden", "true");
    expect(screen.getByText("r3")).toHaveClass("mono");
    expect(screen.getByText("revision 3")).toHaveClass("visually-hidden");
  });
});

describe("times", () => {
  const now = new Date("2026-09-27T15:00:00Z");
  const ago = (ms: number) => new Date(now.getTime() - ms).toISOString();

  it("uses relative times under a week", () => {
    expect(formatWhen(ago(20_000), now)).toBe("just now");
    expect(formatWhen(ago(5 * 60_000), now)).toBe("5 minutes ago");
    expect(formatWhen(ago(2 * 3_600_000), now)).toBe("2 hours ago");
    expect(formatWhen(ago(26 * 3_600_000), now)).toBe("yesterday");
    expect(formatWhen(ago(5 * 86_400_000), now)).toBe("5 days ago");
  });

  it("uses the date from a week on, with the year when it differs", () => {
    expect(formatWhen("2026-09-11T12:00:00Z", now)).toMatch(/^11 Sept?$/);
    expect(formatWhen("2025-05-12T12:00:00Z", now)).toBe("12 May 2025");
    expect(formatExact("2025-05-12T12:00:00Z")).toMatch(/12 May 2025/);
  });

  it("counts whole days waiting in a queue", () => {
    expect(formatWaiting(ago(3 * 3_600_000), now)).toBe("Today");
    expect(formatWaiting(ago(30 * 3_600_000), now)).toBe("1 day");
    expect(formatWaiting(ago(4 * 86_400_000 + 60_000), now)).toBe("4 days");
  });

  it("greets by the time of day", () => {
    expect(greeting(new Date(2026, 8, 27, 9))).toBe("Good morning");
    expect(greeting(new Date(2026, 8, 27, 14))).toBe("Good afternoon");
    expect(greeting(new Date(2026, 8, 27, 20))).toBe("Good evening");
  });
});

describe("data view states", () => {
  it("announces loading once while the skeleton holds the layout", () => {
    const { container } = render(
      <Skeleton label="Loading proposals…" rows={3} />,
    );
    expect(screen.getByRole("status")).toHaveTextContent("Loading proposals…");
    expect(container.querySelectorAll(".skeleton__row")).toHaveLength(3);
    expect(container.querySelector(".skeleton__frame")).toHaveAttribute(
      "aria-hidden",
      "true",
    );
  });

  it("explains an empty view and offers the next action", () => {
    render(
      <EmptyState
        title="You have no proposals yet"
        actions={<button type="button">Start</button>}
      >
        <p>Drafts are private.</p>
      </EmptyState>,
    );
    expect(
      screen.getByRole("heading", { name: "You have no proposals yet" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Drafts are private.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Start" })).toBeInTheDocument();
  });

  it("shows the API's message, a retry and the request reference", () => {
    const retry = vi.fn();
    render(
      <ProblemNotice
        variant="page"
        error={problem}
        title="Your proposals couldn't be loaded"
        fallback="Try again."
        onRetry={retry}
      />,
    );
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("Your proposals couldn't be loaded");
    expect(alert).toHaveTextContent("The service is temporarily unavailable.");
    expect(alert).toHaveTextContent(
      "Reference: 7f3c2a90-5d1e-4b8a-9c61-2e0d4f7a8b13",
    );
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(retry).toHaveBeenCalledOnce();
  });

  it("falls back to its own message when the failure has no reference", () => {
    render(
      <ProblemNotice
        error={new TypeError("offline")}
        fallback="Sign-in failed."
      />,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("Sign-in failed.");
    expect(screen.getByRole("alert")).not.toHaveTextContent("Reference");
  });

  it("renders nothing without an error", () => {
    const { container } = render(<ProblemNotice error={null} fallback="x" />);
    expect(container).toBeEmptyDOMElement();
  });

  it("confirms success without raising an alert", () => {
    render(
      <Notice tone="success" role="status" title="User created.">
        They must change the temporary password.
      </Notice>,
    );
    expect(screen.getByRole("status")).toHaveTextContent("User created.");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});

describe("forms", () => {
  it("links the label, hint and inline error to the control", () => {
    render(
      <Field
        id="title"
        label="Title"
        hint="Up to 300 characters."
        error="Enter a title."
      >
        <input className="input" />
      </Field>,
    );
    const input = screen.getByLabelText("Title");
    expect(input).toHaveAttribute("aria-invalid", "true");
    expect(input).toHaveAccessibleDescription(
      "Up to 300 characters. Enter a title.",
    );
  });

  it("lets people check the password they typed", () => {
    render(
      <Field id="password" label="Password">
        <PasswordInput />
      </Field>,
    );
    const input = screen.getByLabelText("Password");
    expect(input).toHaveAttribute("type", "password");
    fireEvent.click(screen.getByRole("button", { name: "Show password" }));
    expect(input).toHaveAttribute("type", "text");
    expect(
      screen.getByRole("button", { name: "Hide password" }),
    ).toBeInTheDocument();
  });

  it("focuses the error summary on each failed submit and links to fields", () => {
    function Harness() {
      const [focusKey, setFocusKey] = useState(0);
      return (
        <>
          <ErrorSummary
            action="saving"
            focusKey={focusKey}
            items={[
              { fieldId: "title", label: "Title", message: "Enter a title." },
              { message: "The proposal changed elsewhere." },
            ]}
          >
            Nothing was saved.
          </ErrorSummary>
          <input id="title" aria-label="Title" />
          <button type="button" onClick={() => setFocusKey((key) => key + 1)}>
            Submit
          </button>
        </>
      );
    }
    render(<Harness />);
    const summary = screen.getByRole("alert");
    expect(summary).toHaveTextContent("Fix 2 problems before saving");
    expect(summary).not.toHaveFocus();

    fireEvent.click(screen.getByRole("button", { name: "Submit" }));
    expect(summary).toHaveFocus();

    fireEvent.click(
      screen.getByRole("link", { name: "Title: Enter a title." }),
    );
    expect(screen.getByLabelText("Title")).toHaveFocus();
    expect(summary).toHaveTextContent("The proposal changed elsewhere.");
    expect(summary).toHaveTextContent("Nothing was saved.");
  });

  it("renders no summary when there is nothing to fix", () => {
    const { container } = render(
      <ErrorSummary action="saving" focusKey={1} items={[]} />,
    );
    expect(container).toBeEmptyDOMElement();
  });

  it("takes focus when the problems render after the request to focus", () => {
    const items = [
      { fieldId: "title", label: "Title", message: "Enter a title." },
    ];
    const { rerender } = render(
      <ErrorSummary action="saving" focusKey={1} items={[]} />,
    );
    rerender(<ErrorSummary action="saving" focusKey={1} items={items} />);
    expect(screen.getByRole("alert")).toHaveFocus();

    // The same request never pulls focus back.
    screen.getByRole("alert").blur();
    rerender(<ErrorSummary action="saving" focusKey={1} items={[...items]} />);
    expect(screen.getByRole("alert")).not.toHaveFocus();
  });
});

describe("choice and navigation controls", () => {
  function Filter() {
    const [value, setValue] = useState<"all" | "draft">("all");
    return (
      <>
        <SegmentedControl
          label="Filter by status"
          value={value}
          onValueChange={setValue}
          options={[
            { value: "all", label: "All", count: 3 },
            { value: "draft", label: "Draft", count: 1 },
          ]}
        />
        <p>Showing {value}</p>
      </>
    );
  }

  it("keeps exactly one segment selected", () => {
    render(<Filter />);
    const group = screen.getByRole("radiogroup", { name: "Filter by status" });
    expect(group).toBeInTheDocument();
    fireEvent.click(screen.getByRole("radio", { name: "Draft 1" }));
    expect(screen.getByText("Showing draft")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("radio", { name: "Draft 1" }));
    expect(screen.getByRole("radio", { name: "Draft 1" })).toBeChecked();
  });

  it("moves between segments with the arrow keys", async () => {
    render(<Filter />);
    const all = screen.getByRole("radio", { name: "All 3" });
    all.focus();
    fireEvent.keyDown(all, { key: "ArrowRight" });
    await waitFor(() =>
      expect(screen.getByRole("radio", { name: "Draft 1" })).toHaveFocus(),
    );
  });

  it("switches tab panels by pointer and keyboard", async () => {
    function Views() {
      const [value, setValue] = useState<"current" | "history">("current");
      return (
        <Tabs
          label="Proposal"
          value={value}
          onValueChange={setValue}
          items={[
            {
              value: "current",
              label: "Current revision",
              content: <p>Abstract</p>,
            },
            {
              value: "history",
              label: "Full history",
              content: <p>Every revision</p>,
            },
          ]}
        />
      );
    }
    render(<Views />);
    expect(
      screen.getByRole("tabpanel", { name: "Current revision" }),
    ).toHaveTextContent("Abstract");
    fireEvent.mouseDown(screen.getByRole("tab", { name: "Full history" }));
    expect(
      screen.getByRole("tabpanel", { name: "Full history" }),
    ).toHaveTextContent("Every revision");
    const history = screen.getByRole("tab", { name: "Full history" });
    history.focus();
    fireEvent.keyDown(history, { key: "ArrowLeft" });
    await waitFor(() =>
      expect(
        screen.getByRole("tab", { name: "Current revision" }),
      ).toHaveFocus(),
    );
    expect(screen.getByRole("tabpanel")).toHaveTextContent("Abstract");
  });

  it("opens supporting information on wide screens and collapses it on phones", () => {
    render(<Disclosure summary="Who can see a proposal">Only you</Disclosure>);
    expect(screen.getByText("Only you").closest("details")).toHaveAttribute(
      "open",
    );
    cleanup();

    vi.stubGlobal("matchMedia", (query: string) => ({
      matches: false,
      media: query,
    }));
    render(<Disclosure summary="Who can see a proposal">Only you</Disclosure>);
    expect(screen.getByText("Only you").closest("details")).not.toHaveAttribute(
      "open",
    );
  });
});

describe("evidence and history", () => {
  it("marks automated evidence as advisory, with its revision", () => {
    render(
      <AdvisoryPanel
        title="Related-work check"
        ranOnRevision={2}
        currentRevision={2}
      >
        4 related records.
      </AdvisoryPanel>,
    );
    const panel = screen.getByRole("region", { name: "Related-work check" });
    expect(panel).toHaveTextContent("Advisory");
    expect(panel).toHaveTextContent(/Ran on r2/);
    expect(within(panel).getByText("revision 2")).toHaveClass(
      "visually-hidden",
    );
    expect(panel).toHaveTextContent(
      "Informs review. It never approves or rejects a proposal.",
    );
    expect(panel).not.toHaveTextContent("Out of date");
  });

  it("warns when the proposal changed after the check ran", () => {
    render(
      <AdvisoryPanel
        title="Related-work check"
        ranOnRevision={2}
        currentRevision={3}
      />,
    );
    expect(
      screen.getByText(/Out of date: the proposal changed in/),
    ).toHaveTextContent("revision 3");
  });

  it("lists revisions newest first with links to earlier ones", () => {
    const showAll = vi.fn();
    render(
      <MemoryRouter>
        <RevisionTrail
          revisions={[
            {
              id: "v1",
              number: 1,
              savedAt: "2026-09-20T10:00:00Z",
              href: "/p/1",
            },
            { id: "v2", number: 2, savedAt: "2026-09-21T10:00:00Z" },
          ]}
          currentNumber={2}
          visibility="Only you can see it"
          pendingFrom={2}
          onShowAll={showAll}
        />
      </MemoryRouter>,
    );
    const entries = screen.getAllByRole("listitem");
    expect(entries[0]).toHaveTextContent("Unsaved edits");
    expect(within(entries[0]).getByText("revision 2")).toBeInTheDocument();
    expect(entries[1]).toHaveTextContent("Revision 2.");
    expect(entries[1]).toHaveTextContent("current");
    expect(entries[2]).toHaveTextContent("Only you can see it");
    expect(
      screen.getByRole("link", { name: "View revision 1" }),
    ).toHaveAttribute("href", "/p/1");
    fireEvent.click(screen.getByRole("button", { name: "Show full history" }));
    expect(showAll).toHaveBeenCalledOnce();
  });
});

import { cleanup, fireEvent, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { header, json, me, mockApi, renderAt, signedOut } from "../../test/api";
import { seriousViolations } from "../../test/axe";
import type { HelpAnswer } from "./api";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const available = () =>
  json(200, { state: "available", provider: "gemini", model: "gemini" });

const answered: HelpAnswer = {
  kind: "answer",
  answer:
    "Open **Supervision**, then choose **Request corrections** with a rationale.",
  sections: [{ id: "supervisors", title: "Supervise and examine" }],
  guide_version: "0123456789abcdef",
  cached: false,
};

async function askQuestion(text: string) {
  const panel = await screen.findByRole("region", {
    name: "Ask about ResearchMAP",
  });
  fireEvent.change(
    within(panel).getByLabelText("Ask about using ResearchMAP"),
    { target: { value: text } },
  );
  fireEvent.click(within(panel).getByRole("button", { name: "Ask" }));
  return panel;
}

describe("the help assistant on the user guide (RM-118)", () => {
  it("answers from the guide with links to the sections it used", async () => {
    const calls = mockApi({
      "GET /api/v1/me": () => json(200, me()),
      "GET /api/v1/ai-assistance/status": available,
      "POST /api/v1/guide/questions": () => json(200, answered),
    });
    renderAt("/docs");
    const panel = await askQuestion("How do I send a draft back?");

    const list = await within(panel).findByRole("list", {
      name: "Your questions",
    });
    expect(list).toHaveTextContent("How do I send a draft back?");
    expect(within(list).getByText("Request corrections").tagName).toBe(
      "STRONG",
    );
    expect(
      within(list).getByRole("link", { name: "Supervise and examine" }),
    ).toHaveAttribute("href", "#supervisors");
    const post = calls.find(
      (call) => call.key === "POST /api/v1/guide/questions",
    );
    expect(header(post?.init, "X-CSRF-Token")).toBe("csrf-123");
    expect(JSON.parse(String(post?.init?.body))).toEqual({
      question: "How do I send a draft back?",
    });
    expect(panel).toHaveTextContent(
      "Answers come only from this guide. Your question is sent to the site's AI provider; nothing about your account is.",
    );
  });

  it("says when the guide doesn't cover a question, with the university's contact", async () => {
    mockApi({
      "GET /api/v1/me": () => json(200, me()),
      "GET /api/v1/ai-assistance/status": available,
      "POST /api/v1/guide/questions": () =>
        json(200, {
          ...answered,
          kind: "not_covered",
          answer: "x",
          sections: [],
        }),
    });
    renderAt("/docs");
    const panel = await askQuestion("Can I print my certificate here?");
    expect(
      await within(panel).findByText(/The guide doesn't cover this/),
    ).toHaveTextContent("For anything else, contact the university.");
  });

  it("tells visitors to sign in and says when asking is turned off", async () => {
    mockApi({ "GET /api/v1/me": signedOut });
    renderAt("/docs");
    const visitor = await screen.findByRole("region", {
      name: "Ask about ResearchMAP",
    });
    expect(visitor).toHaveTextContent(
      "Sign in to ask a question about using ResearchMAP.",
    );
    expect(within(visitor).queryByRole("textbox")).toBeNull();
    cleanup();

    mockApi({ "GET /api/v1/me": () => json(200, me()) });
    renderAt("/docs");
    expect(
      await screen.findByText(/Asking is turned off on this site/),
    ).toBeInTheDocument();
  });

  it("explains the hourly limit", async () => {
    mockApi({
      "GET /api/v1/me": () => json(200, me()),
      "GET /api/v1/ai-assistance/status": available,
      "POST /api/v1/guide/questions": () =>
        json(429, {
          error: {
            code: "help_limited",
            message: "You have asked 20 questions.",
            details: { retry_after_minutes: 12 },
            request_id: "req-1",
          },
        }),
    });
    renderAt("/docs");
    const panel = await askQuestion("How do I sign in?");
    expect(await within(panel).findByRole("alert")).toHaveTextContent(
      "You've asked 20 questions in the last hour. Try again in 12 minutes, or read the guide below.",
    );
  });
  it("checks the question before sending and shows the server's reason on the field", async () => {
    const calls = mockApi({
      "GET /api/v1/me": () => json(200, me()),
      "GET /api/v1/ai-assistance/status": available,
      "POST /api/v1/guide/questions": () =>
        json(422, {
          error: {
            code: "help_question_empty",
            message: "Write a question to ask.",
            details: {
              field_errors: [
                { field: "question", message: "Write a question to ask." },
              ],
            },
            request_id: "req-2",
          },
        }),
    });
    renderAt("/docs");
    const panel = await screen.findByRole("region", {
      name: "Ask about ResearchMAP",
    });
    const input = within(panel).getByLabelText("Ask about using ResearchMAP");
    fireEvent.click(within(panel).getByRole("button", { name: "Ask" }));
    expect(
      await within(panel).findByText("Write at least 3 characters.", {
        selector: ".field__error span",
      }),
    ).toBeInTheDocument();
    expect(input).toHaveAttribute("aria-invalid", "true");
    expect(
      calls.some((call) => call.key === "POST /api/v1/guide/questions"),
    ).toBe(false);

    fireEvent.change(input, { target: { value: "Why?" } });
    fireEvent.click(within(panel).getByRole("button", { name: "Ask" }));
    expect(
      await within(panel).findByText("Write a question to ask.", {
        selector: ".field__error span",
      }),
    ).toBeInTheDocument();
    expect(panel).toHaveTextContent("Nothing was sent.");
  });

  it("passes axe with an answer on screen, in both themes", async () => {
    mockApi({
      "GET /api/v1/me": () => json(200, me()),
      "GET /api/v1/ai-assistance/status": available,
      "POST /api/v1/guide/questions": () => json(200, answered),
    });
    renderAt("/docs");
    const panel = await askQuestion("How do I send a draft back?");
    await within(panel).findByRole("list", { name: "Your questions" });
    expect(await seriousViolations()).toEqual([]);
    document.documentElement.dataset.theme = "dark";
    try {
      expect(await seriousViolations()).toEqual([]);
    } finally {
      delete document.documentElement.dataset.theme;
    }
  });
});

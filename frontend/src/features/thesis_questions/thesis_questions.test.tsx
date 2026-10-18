import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { header, json, me, mockApi } from "../../test/api";
import { seriousViolations } from "../../test/axe";
import type { ThesisQuestion } from "./api";
import { AskThesis } from "./AskThesis";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

const CASE = "case-1";
const QUESTIONS = `/api/v1/submission-reviews/${CASE}/questions`;
const available = () =>
  json(200, { state: "available", provider: "gemini", model: "gemini" });

const queued: ThesisQuestion = {
  id: "q1",
  question: "Which data is used?",
  status: "queued",
  asked_at: "2026-10-17T10:00:00Z",
  completed_at: null,
  version_number: 2,
  submission_version_id: "v2",
  out_of_date: false,
  statements: [],
  passages: [],
  model: null,
};

const answered: ThesisQuestion = {
  ...queued,
  status: "answered",
  completed_at: "2026-10-17T10:00:05Z",
  statements: [
    { statement: "The training data is build logs.", passages: [1] },
    { statement: "It names no licence.", passages: [] },
  ],
  passages: [
    {
      n: 1,
      page_number: 2,
      excerpt: "The dataset used for training is build logs.",
    },
  ],
  model: "gemini",
};

function show() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <QueryClientProvider client={client}>
      <AskThesis me={me()} caseId={CASE} versionNumber={2} />
    </QueryClientProvider>,
  );
  return screen.findByRole("region", { name: "Ask this thesis" });
}

describe("asking the thesis under review (RM-119)", () => {
  it("asks a question and shows statements citing the pages they came from", async () => {
    let asked = false;
    const calls = mockApi({
      "GET /api/v1/ai-assistance/status": available,
      [`GET ${QUESTIONS}`]: () =>
        json(200, { version_number: 2, items: asked ? [answered] : [] }),
      [`POST ${QUESTIONS}`]: () => {
        asked = true;
        return json(202, queued);
      },
    });
    const panel = await show();
    expect(panel).toHaveTextContent("Only you see your questions");
    expect(panel).toHaveTextContent("Version 2");
    fireEvent.change(within(panel).getByLabelText("Ask this version"), {
      target: { value: "Which data is used?" },
    });
    fireEvent.click(within(panel).getByRole("button", { name: "Ask" }));

    const list = await within(panel).findByRole("list", {
      name: "Your questions",
    });
    expect(list).toHaveTextContent("The training data is build logs.");
    expect(
      within(list).getByRole("link", { name: "Passage 1" }),
    ).toHaveAttribute("href", "#passage-q1-1");
    expect(within(list).getByText("Unsupported")).toBeInTheDocument();
    expect(list).toHaveTextContent("1 of 2 statements cited");
    expect(
      within(list).getByRole("link", { name: /Open page 2/ }),
    ).toHaveAttribute("href", "/api/v1/submission-versions/v2/view#page=2");

    const post = calls.find((call) => call.key === `POST ${QUESTIONS}`);
    expect(header(post?.init, "X-CSRF-Token")).toBe("csrf-123");
    expect(JSON.parse(String(post?.init?.body))).toEqual({
      question: "Which data is used?",
    });
    expect(panel).toHaveTextContent(
      "Answers point to passages to check. They never grade, approve or reject; the decision is yours.",
    );
  });

  it("asks a starter question at once and reads the pages until it is answered", async () => {
    // Before asking, nothing; then queued once, then answered.
    let reads = -1;
    mockApi({
      "GET /api/v1/ai-assistance/status": available,
      [`GET ${QUESTIONS}`]: () => {
        if (reads < 0) return json(200, { version_number: 2, items: [] });
        reads += 1;
        return json(200, {
          version_number: 2,
          items: [reads === 1 ? queued : answered],
        });
      },
      [`POST ${QUESTIONS}`]: () => {
        reads = 0;
        return json(202, queued);
      },
    });
    const panel = await show();
    fireEvent.click(
      await within(panel).findByRole("button", { name: "Which data is used?" }),
    );
    expect(
      await within(panel).findByText("Reading the matching pages…"),
    ).toBeInTheDocument();
    expect(
      await within(panel).findByText(
        "The training data is build logs.",
        {},
        { timeout: 5000 },
      ),
    ).toBeInTheDocument();
  });

  it("says when the version doesn't say, when it declines a judgement, and when an answer is out of date", async () => {
    mockApi({
      "GET /api/v1/ai-assistance/status": available,
      [`GET ${QUESTIONS}`]: () =>
        json(200, {
          version_number: 2,
          items: [
            { ...queued, id: "q3", status: "not_found" },
            { ...queued, id: "q2", status: "declined" },
            { ...answered, version_number: 1, out_of_date: true },
          ],
        }),
    });
    const panel = await show();
    expect(
      await within(panel).findByText(/This version doesn't seem to say/),
    ).toBeInTheDocument();
    expect(panel).toHaveTextContent(
      "Judging it is your decision, recorded in the review form.",
    );
    expect(panel).toHaveTextContent(
      "Out of date: asked about version 1; this review examines version 2.",
    );
  });

  it("explains the hourly limit and says when asking is turned off", async () => {
    mockApi({
      "GET /api/v1/ai-assistance/status": available,
      [`GET ${QUESTIONS}`]: () => json(200, { version_number: 2, items: [] }),
      [`POST ${QUESTIONS}`]: () =>
        json(429, {
          error: {
            code: "thesis_question_limited",
            message: "You have asked 30 questions.",
            details: { retry_after_minutes: 1 },
            request_id: "req-1",
          },
        }),
    });
    const panel = await show();
    fireEvent.click(
      await within(panel).findByRole("button", {
        name: "How is it evaluated?",
      }),
    );
    expect(await within(panel).findByRole("alert")).toHaveTextContent(
      "You've asked 30 questions in the last hour. Try again in 1 minute.",
    );
    cleanup();

    const calls = mockApi({});
    const off = await show();
    expect(
      await within(off).findByText(/Asking is turned off on this site/),
    ).toBeInTheDocument();
    expect(within(off).queryByRole("textbox")).toBeNull();
    expect(calls.some((call) => call.key === `GET ${QUESTIONS}`)).toBe(false);
  });

  it("checks the question before sending and shows the server's reason on the field", async () => {
    const calls = mockApi({
      "GET /api/v1/ai-assistance/status": available,
      [`GET ${QUESTIONS}`]: () => json(200, { version_number: 2, items: [] }),
      [`POST ${QUESTIONS}`]: () =>
        json(422, {
          error: {
            code: "thesis_question_invalid",
            message: "Write a question of 3 to 500 characters.",
            details: {
              field_errors: [
                {
                  field: "question",
                  message: "Write a question of 3 to 500 characters.",
                },
              ],
            },
            request_id: "req-2",
          },
        }),
    });
    const panel = await show();
    const input = within(panel).getByLabelText("Ask this version");
    fireEvent.click(within(panel).getByRole("button", { name: "Ask" }));
    expect(
      await within(panel).findByText("Write at least 3 characters.", {
        selector: ".field__error span",
      }),
    ).toBeInTheDocument();
    expect(input).toHaveAttribute("aria-invalid", "true");
    expect(calls.some((call) => call.key === `POST ${QUESTIONS}`)).toBe(false);

    fireEvent.change(input, { target: { value: "Data?" } });
    fireEvent.click(within(panel).getByRole("button", { name: "Ask" }));
    expect(
      await within(panel).findByText(
        "Write a question of 3 to 500 characters.",
        { selector: ".field__error span" },
      ),
    ).toBeInTheDocument();
    expect(panel).toHaveTextContent("Nothing was sent.");
  });

  it("passes axe with an answer on screen, in both themes", async () => {
    mockApi({
      "GET /api/v1/ai-assistance/status": available,
      [`GET ${QUESTIONS}`]: () =>
        json(200, { version_number: 2, items: [answered] }),
    });
    const panel = await show();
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

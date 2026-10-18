import { useMutation } from "@tanstack/react-query";
import { type FormEvent, type ReactNode, useId, useState } from "react";
import { Link } from "react-router-dom";

import { isApiProblemError } from "../../api/client";
import { AdvisoryPanel } from "../../ui/AdvisoryPanel";
import { Button } from "../../ui/Button";
import { Icon } from "../../ui/Icon";
import { ProblemNotice } from "../../ui/States";
import { useAssistanceStatus } from "../ai_assistance/queries";
import { useSession } from "../identity/session";
import { GuideMarkdown } from "../public_portal/GuideMarkdown";
import { askGuide, type HelpAnswer } from "./api";

const TITLE = "Ask about ResearchMAP";
const CLOSING =
  "The guide below is the reference. If an answer and the guide differ, follow the guide.";
/** At most this many answers stay on screen, newest first. */
const KEPT = 5;

interface Asked {
  question: string;
  answer: HelpAnswer;
}

/**
 * The help assistant at the top of the user guide (RM-118, approved on #137). Signed-in
 * people ask; the answer comes only from the guide, with links to the sections used.
 * `contact` says how to reach the university when the guide doesn't cover a question.
 */
export function HelpAsk({ contact }: { contact: ReactNode }) {
  const session = useSession();
  if (session.isPending) return null;
  if (!session.data) {
    return (
      <AdvisoryPanel title={TITLE} disclaimer={CLOSING}>
        <p>
          <Link to="/sign-in">Sign in</Link> to ask a question about using
          ResearchMAP. The guide below is open to everyone.
        </p>
      </AdvisoryPanel>
    );
  }
  return <SignedInAsk csrfToken={session.data.csrf_token} contact={contact} />;
}

function SignedInAsk({
  csrfToken,
  contact,
}: {
  csrfToken: string;
  contact: ReactNode;
}) {
  const status = useAssistanceStatus();
  const inputId = useId();
  const [question, setQuestion] = useState("");
  const [asked, setAsked] = useState<Asked[]>([]);
  const ask = useMutation({
    mutationFn: (text: string) => askGuide(csrfToken, text),
    onSuccess: (answer, text) => {
      setAsked((earlier) =>
        [{ question: text, answer }, ...earlier].slice(0, KEPT),
      );
      setQuestion("");
    },
  });

  if (status.data?.state === "disabled") {
    return (
      <AdvisoryPanel title={TITLE} disclaimer={CLOSING}>
        <p className="muted">
          Asking is turned off on this site. The guide below answers the same
          questions.
        </p>
      </AdvisoryPanel>
    );
  }

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const text = question.trim();
    if (text.length >= 3 && !ask.isPending) ask.mutate(text);
  };

  return (
    <AdvisoryPanel
      title={TITLE}
      provenance="Uses this guide"
      disclaimer={CLOSING}
    >
      <div className="help">
        <form className="help__form" onSubmit={submit}>
          <label htmlFor={inputId}>Ask about using ResearchMAP</label>
          <input
            id={inputId}
            value={question}
            maxLength={500}
            placeholder="For example: how do I assign an examiner?"
            onChange={(event) => setQuestion(event.target.value)}
          />
          <Button
            type="submit"
            variant="advisory"
            disabled={ask.isPending || question.trim().length < 3}
          >
            Ask
          </Button>
        </form>
        {ask.isPending ? (
          <p className="advisory__working" role="status">
            <Icon name="refresh" size={15} />
            <span>Looking in the guide…</span>
          </p>
        ) : null}
        {ask.isError ? <AskProblem error={ask.error} /> : null}
        {asked.length > 0 ? (
          <ol className="help__answers" aria-label="Your questions">
            {asked.map((item, index) => (
              <li key={`${index}-${item.question}`} className="help__answer">
                <p className="help__question">{item.question}</p>
                <Answer answer={item.answer} contact={contact} />
              </li>
            ))}
          </ol>
        ) : null}
        <p className="help__sends">
          <Icon name="send" size={14} />
          <span>
            Answers come only from this guide. Your question is sent to the
            site's AI provider; nothing about your account is.
          </span>
        </p>
      </div>
    </AdvisoryPanel>
  );
}

function Answer({
  answer,
  contact,
}: {
  answer: HelpAnswer;
  contact: ReactNode;
}) {
  if (answer.kind === "not_covered") {
    return (
      <p className="help__text">
        The guide doesn't cover this. For anything else, {contact}.
      </p>
    );
  }
  return (
    <>
      <div className="help__text">
        <GuideMarkdown markdown={answer.answer} />
      </div>
      {answer.sections.length > 0 ? (
        <p className="help__links">
          <span>From the guide:</span>
          {answer.sections.map((section) => (
            <a key={section.id} href={`#${section.id}`}>
              {section.title}
            </a>
          ))}
        </p>
      ) : null}
    </>
  );
}

function AskProblem({ error }: { error: unknown }) {
  if (isApiProblemError(error) && error.code === "help_limited") {
    const minutes = Number(error.details.retry_after_minutes) || 60;
    return (
      <p className="advisory__stale" role="alert">
        <Icon name="warning" size={15} />
        <span>
          You've asked 20 questions in the last hour. Try again in {minutes}{" "}
          {minutes === 1 ? "minute" : "minutes"}, or read the guide below.
        </span>
      </p>
    );
  }
  if (isApiProblemError(error) && error.code === "help_unavailable") {
    return (
      <p className="advisory__stale" role="alert">
        <Icon name="warning" size={15} />
        <span>
          Asking isn't available right now. Try again in a moment, or read the
          guide below.
        </span>
      </p>
    );
  }
  return (
    <ProblemNotice
      error={error}
      fallback="The question couldn't be asked. Nothing was changed."
    />
  );
}

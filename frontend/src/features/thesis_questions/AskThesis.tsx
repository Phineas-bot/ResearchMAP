import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { useForm } from "react-hook-form";

import { isApiProblemError } from "../../api/client";
import { AdvisoryPanel } from "../../ui/AdvisoryPanel";
import { Badge } from "../../ui/Badge";
import { Button } from "../../ui/Button";
import { ErrorSummary } from "../../ui/ErrorSummary";
import { Field } from "../../ui/Field";
import {
  applyServerErrors,
  type FormField,
  formLevelError,
  summaryItems,
} from "../../ui/forms";
import { Icon } from "../../ui/Icon";
import { ProblemNotice, Skeleton } from "../../ui/States";
import { When } from "../../ui/When";
import { useAssistanceStatus } from "../ai_assistance/queries";
import type { Me } from "../identity/api";
import { versionViewUrl } from "../submissions/api";
import {
  askThesis,
  getThesisQuestions,
  type ThesisQuestion,
  thesisKeys,
} from "./api";
import { type QuestionFormValues, questionSchema } from "./schema";

const TITLE = "Ask this thesis";
const CLOSING =
  "Answers point to passages to check. They never grade, approve or reject; the decision is yours.";
const STARTERS = [
  "What is the research question?",
  "Which data is used?",
  "How is it evaluated?",
  "What limitations are stated?",
];
const POLL_MS = 3000;

/**
 * "Ask this thesis" on a review case (RM-119, approved on #138): questions about the
 * exact version under review, answered from its own passages with page links. Only the
 * person who asks sees the questions.
 */
export function AskThesis({
  me,
  caseId,
  versionNumber,
}: {
  me: Me;
  caseId: string;
  versionNumber: number;
}) {
  const status = useAssistanceStatus();
  const queryClient = useQueryClient();
  const inputId = useId();
  const fields: readonly FormField<QuestionFormValues>[] = [
    { name: "question", id: inputId, label: "Ask this version" },
  ];
  const [summaryFocus, setSummaryFocus] = useState(0);
  const form = useForm<QuestionFormValues>({
    shouldFocusError: false,
    resolver: zodResolver(questionSchema),
    defaultValues: { question: "" },
  });
  const errors = form.formState.errors;
  const questions = useQuery({
    queryKey: thesisKeys.questions(caseId),
    queryFn: ({ signal }) => getThesisQuestions(caseId, signal),
    enabled: !status.isPending && status.data?.state !== "disabled",
    refetchInterval: (query) =>
      query.state.data?.items.some((item) => item.status === "queued")
        ? POLL_MS
        : false,
  });
  const ask = useMutation({
    mutationFn: (text: string) => askThesis(me.csrf_token, caseId, text),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: thesisKeys.questions(caseId),
      });
    },
  });

  const shared = {
    title: TITLE,
    headingLevel: 2,
    disclaimer: CLOSING,
    provenance: `Version ${versionNumber}`,
  } as const;

  if (status.data?.state === "disabled") {
    return (
      <AdvisoryPanel {...shared}>
        <p className="muted">
          Asking is turned off on this site. The document and the evidence below
          are unchanged.
        </p>
      </AdvisoryPanel>
    );
  }

  const submit = form.handleSubmit(
    async (values) => {
      try {
        await ask.mutateAsync(values.question);
        form.reset();
      } catch (failure) {
        if (applyServerErrors(failure, form.setError, fields)) {
          setSummaryFocus((count) => count + 1);
        }
      }
    },
    () => setSummaryFocus((count) => count + 1),
  );
  const items = questions.data?.items ?? [];

  return (
    <AdvisoryPanel {...shared}>
      <div className="thesis">
        <p className="thesis__private">
          <Icon name="lock" size={12} />
          <span>Only you see your questions</span>
        </p>
        {items.length === 0 ? (
          <p>
            Ask about what this version says. Answers cite the pages they come
            from.
          </p>
        ) : null}
        <div
          className="thesis__starters"
          role="group"
          aria-label="Starter questions"
        >
          {STARTERS.map((starter) => (
            <button
              key={starter}
              type="button"
              className="thesis__starter"
              disabled={ask.isPending}
              onClick={() => ask.mutate(starter)}
            >
              {starter}
            </button>
          ))}
        </div>
        <form className="form" noValidate onSubmit={submit}>
          <ErrorSummary
            action="asking"
            items={summaryItems(errors, fields)}
            focusKey={summaryFocus}
          >
            Nothing was sent.
          </ErrorSummary>
          <Field
            id={inputId}
            label="Ask this version"
            hint="For example: where is the evaluation described?"
            error={errors.question?.message}
          >
            <input className="input" {...form.register("question")} />
          </Field>
          <div className="form-actions">
            <Button type="submit" variant="advisory" disabled={ask.isPending}>
              {ask.isPending ? "Asking…" : "Ask"}
            </Button>
          </div>
        </form>
        {ask.isError ? <AskProblem error={ask.error} /> : null}
        {questions.isPending ? (
          <Skeleton label="Loading your questions…" rows={2} />
        ) : questions.isError ? (
          <ProblemNotice
            error={questions.error}
            fallback="Your questions couldn't be loaded."
            onRetry={() => void questions.refetch()}
          />
        ) : items.length > 0 ? (
          <ol className="thesis__questions" aria-label="Your questions">
            {items.map((item) => (
              <QuestionCard
                key={item.id}
                item={item}
                versionNumber={versionNumber}
              />
            ))}
          </ol>
        ) : null}
        <p className="thesis__sends">
          <Icon name="send" size={14} />
          <span>
            Sends your question and the matching passages of this version to the
            site's AI provider.
          </span>
        </p>
      </div>
    </AdvisoryPanel>
  );
}

function QuestionCard({
  item,
  versionNumber,
}: {
  item: ThesisQuestion;
  versionNumber: number;
}) {
  return (
    <li className="thesis__question">
      <p className="thesis__asked">
        <span>{item.question}</span>
        <When value={item.asked_at} />
      </p>
      {item.out_of_date ? (
        <p className="advisory__stale">
          <Icon name="warning" size={15} />
          <span>
            Out of date: asked about version {item.version_number}; this review
            examines version {versionNumber}.
          </span>
        </p>
      ) : null}
      <QuestionBody item={item} />
    </li>
  );
}

function QuestionBody({ item }: { item: ThesisQuestion }) {
  switch (item.status) {
    case "queued":
      return (
        <p className="advisory__working" role="status">
          <Icon name="refresh" size={15} />
          <span>Reading the matching pages…</span>
        </p>
      );
    case "not_found":
      return (
        <p className="thesis__text">
          This version doesn't seem to say. No passage matched closely enough to
          answer. Try other words, or check the document itself.
        </p>
      );
    case "declined":
      return (
        <p className="thesis__text">
          Questions here help you find what the document says. Judging it is
          your decision, recorded in the review form.
        </p>
      );
    case "unavailable":
      return (
        <p className="thesis__text">
          This question couldn't be answered right now. Try asking it again in a
          moment.
        </p>
      );
    default:
      return <Answer item={item} />;
  }
}

function Answer({ item }: { item: ThesisQuestion }) {
  const cited = item.statements.filter(
    (statement) => statement.passages.length,
  );
  const viewUrl = versionViewUrl(item.submission_version_id);
  return (
    <>
      <p className="thesis__text">
        {item.statements.map((statement, index) => (
          <span key={index} className="thesis__statement">
            {statement.statement}
            {statement.passages.length > 0 ? (
              statement.passages.map((n) => (
                <a
                  key={n}
                  className="thesis__cite"
                  href={`#passage-${item.id}-${n}`}
                  aria-label={`Passage ${n}`}
                >
                  {n}
                </a>
              ))
            ) : (
              <Badge tone="attention">Unsupported</Badge>
            )}{" "}
          </span>
        ))}
      </p>
      <p>
        <Badge
          tone={
            cited.length === item.statements.length ? "success" : "attention"
          }
        >
          {cited.length} of {item.statements.length}{" "}
          {item.statements.length === 1 ? "statement" : "statements"} cited
        </Badge>
      </p>
      <ol className="thesis__sources" aria-label="Passages">
        {item.passages.map((passage) => (
          <li key={passage.n} id={`passage-${item.id}-${passage.n}`}>
            <span className="thesis__n">[{passage.n}]</span>
            <span>
              <q>{passage.excerpt}</q>{" "}
              {passage.page_number !== null ? (
                <>
                  <span className="muted">· page {passage.page_number} ·</span>{" "}
                  <a
                    href={`${viewUrl}#page=${passage.page_number}`}
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    Open page {passage.page_number}
                    <span className="visually-hidden">
                      , opens in a new tab
                    </span>
                  </a>
                </>
              ) : null}
            </span>
          </li>
        ))}
      </ol>
    </>
  );
}

function AskProblem({ error }: { error: unknown }) {
  if (isApiProblemError(error) && error.code === "thesis_question_limited") {
    const minutes = Number(error.details.retry_after_minutes) || 60;
    return (
      <p className="advisory__stale" role="alert">
        <Icon name="warning" size={15} />
        <span>
          You've asked 30 questions in the last hour. Try again in {minutes}{" "}
          {minutes === 1 ? "minute" : "minutes"}.
        </span>
      </p>
    );
  }
  return (
    <ProblemNotice
      error={formLevelError(error)}
      fallback="The question couldn't be asked. Nothing was changed."
    />
  );
}

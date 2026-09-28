import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useId, useRef, useState } from "react";

import { isApiProblemError } from "../../api/client";
import { Badge } from "../../ui/Badge";
import { Button } from "../../ui/Button";
import { ErrorSummary } from "../../ui/ErrorSummary";
import { Field, SelectInput } from "../../ui/Field";
import { formLevelError, serverFieldErrors } from "../../ui/forms";
import { ProblemNotice, Skeleton } from "../../ui/States";
import { ExactTime, When } from "../../ui/When";
import type { Me } from "../identity/api";
import {
  addCoResearcher,
  type Assignment,
  type AssignmentRole,
  assignPerson,
  type CandidateFor,
  endAssignment,
  endParticipation,
  type Participation,
  researchWorkKeys,
  type Team,
} from "./api";
import { useCandidates, useTeam } from "./queries";

const REASON_MIN = 10;
const REASON_MAX = 2000;
const ROLE_LABELS: Record<AssignmentRole | "lead" | "co_researcher", string> = {
  lead: "Lead researcher",
  co_researcher: "Co-researcher",
  supervisor: "Supervisor",
  examiner: "Examiner",
};
// These answers mean the team changed after the page loaded: reload it.
const STALE = new Set([
  "team_revision_changed",
  "assignment_not_active",
  "participant_not_active",
  "assignment_role_filled",
]);

type Editing =
  | { kind: "assign"; role: AssignmentRole; replaces: Assignment | null }
  | { kind: "add" }
  | { kind: "end_assignment"; assignment: Assignment }
  | { kind: "end_participant"; participant: Participation };

function reasonProblem(reason: string): string | null {
  const length = reason.trim().length;
  if (length < REASON_MIN) {
    return `Give a reason of at least ${REASON_MIN} characters.`;
  }
  if (length > REASON_MAX) {
    return "Keep the reason to 2,000 characters or fewer.";
  }
  return null;
}

/** One change to the team: who, and why when something ends. */
function ChangeForm({
  me,
  workId,
  team,
  editing,
  onDone,
}: {
  me: Me;
  workId: string;
  team: Team;
  editing: Editing;
  onDone: () => void;
}) {
  const searchId = useId();
  const personId = useId();
  const reasonId = useId();
  const queryClient = useQueryClient();
  const [search, setSearch] = useState("");
  const [person, setPerson] = useState("");
  const [reason, setReason] = useState("");
  const [problems, setProblems] = useState<Record<string, string>>({});
  const [focusKey, setFocusKey] = useState(0);
  // One key per intended change: a retry after a lost response reuses it.
  const attempt = useRef<string | null>(null);
  const choosing = editing.kind === "assign" || editing.kind === "add";
  const needsReason =
    editing.kind !== "add" && !(editing.kind === "assign" && !editing.replaces);
  const position: CandidateFor =
    editing.kind === "assign" ? editing.role : "co_researcher";
  const candidates = useCandidates(workId, position, choosing ? search : "");

  const mutation = useMutation({
    mutationFn: () => {
      attempt.current ??= crypto.randomUUID();
      const command = {
        csrfToken: me.csrf_token,
        idempotencyKey: attempt.current,
        teamRevision: team.team_revision,
      };
      switch (editing.kind) {
        case "assign":
          return assignPerson(workId, command, {
            role: editing.role,
            userId: person,
            replacesId: editing.replaces?.id ?? null,
            reason,
          });
        case "add":
          return addCoResearcher(workId, command, person);
        case "end_assignment":
          return endAssignment(workId, editing.assignment.id, command, reason);
        case "end_participant":
          return endParticipation(
            workId,
            editing.participant.id,
            command,
            reason,
          );
      }
    },
    onSuccess: () => {
      attempt.current = null;
      void queryClient.invalidateQueries({ queryKey: researchWorkKeys.all });
      onDone();
    },
    onError: (error) => {
      if (!isApiProblemError(error)) return;
      // The server answered, so this attempt is settled.
      attempt.current = null;
      const fields = serverFieldErrors(error);
      if (fields.length > 0) {
        setProblems(
          Object.fromEntries(fields.map((item) => [item.field, item.message])),
        );
        setFocusKey((count) => count + 1);
      }
      if (STALE.has(error.code)) {
        void queryClient.invalidateQueries({
          queryKey: researchWorkKeys.team(workId),
        });
      }
    },
  });

  const title =
    editing.kind === "assign"
      ? `${editing.replaces ? "Replace" : "Assign"} ${ROLE_LABELS[editing.role].toLowerCase()}`
      : editing.kind === "add"
        ? "Add co-researcher"
        : editing.kind === "end_assignment"
          ? `End ${editing.assignment.person.display_name}'s assignment`
          : `End ${editing.participant.person.display_name}'s participation`;
  const summary = [
    problems.user_id
      ? { fieldId: personId, label: "Person", message: problems.user_id }
      : null,
    problems.reason
      ? { fieldId: reasonId, label: "Reason", message: problems.reason }
      : null,
  ].filter((item) => item !== null);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const found: Record<string, string> = {};
    if (choosing && !person) found.user_id = "Choose a person.";
    if (needsReason) {
      const problem = reasonProblem(reason);
      if (problem) found.reason = problem;
    }
    setProblems(found);
    if (Object.keys(found).length > 0) {
      setFocusKey((count) => count + 1);
      return;
    }
    mutation.mutate();
  }

  const options = candidates.data?.items ?? [];
  return (
    <form className="form team-form" noValidate onSubmit={submit}>
      <h3 className="team-form__title">{title}</h3>
      <ErrorSummary
        action="changing the team"
        items={summary}
        focusKey={focusKey}
      />
      <ProblemNotice
        error={formLevelError(mutation.error)}
        fallback="The team couldn't be changed. Nothing was changed."
      />
      {choosing ? (
        <>
          <Field
            id={searchId}
            label="Search by name"
            hint={`Only people with the ${
              position === "co_researcher"
                ? "Researcher"
                : position === "supervisor"
                  ? "Supervisor"
                  : "Reviewer / Examiner"
            } role in this department are listed.`}
          >
            <input
              className="input"
              type="search"
              value={search}
              onChange={(event) => {
                setSearch(event.target.value);
                setPerson("");
              }}
            />
          </Field>
          <Field
            id={personId}
            label="Person"
            error={problems.user_id}
            aside={
              candidates.data ? (
                <span className="num">
                  {candidates.data.total === 1
                    ? "1 match"
                    : `${candidates.data.total} matches`}
                </span>
              ) : undefined
            }
          >
            <SelectInput
              value={person}
              onChange={(event) => {
                setPerson(event.target.value);
                setProblems({});
              }}
            >
              <option value="">
                {candidates.isPending
                  ? "Loading people…"
                  : options.length === 0
                    ? "Nobody matches"
                    : "Choose a person"}
              </option>
              {options.map((option) => (
                <option key={option.id} value={option.id}>
                  {option.display_name}
                </option>
              ))}
            </SelectInput>
          </Field>
        </>
      ) : null}
      {needsReason ? (
        <Field
          id={reasonId}
          label="Reason"
          hint="Kept with the history. Coordinators and faculty administrators can read it."
          error={problems.reason}
          aside={
            <span className="num">
              {reason.trim().length.toLocaleString("en-GB")} of 2,000
            </span>
          }
        >
          <textarea
            className="input"
            rows={3}
            value={reason}
            onChange={(event) => {
              setReason(event.target.value);
              setProblems({});
            }}
          />
        </Field>
      ) : null}
      <div className="form-actions">
        <Button variant="secondary" onClick={onDone}>
          Cancel
        </Button>
        <Button type="submit" variant="primary" disabled={mutation.isPending}>
          {mutation.isPending ? "Saving…" : title}
        </Button>
      </div>
    </form>
  );
}

function Since({ from }: { from: string }) {
  return (
    <span className="muted">
      since <When value={from} />
    </span>
  );
}

/**
 * The research team: the lead researcher, co-researchers, and the supervisor and
 * examiner, with earlier members kept. The department coordinator changes it here.
 */
export function TeamPanel({ me, workId }: { me: Me; workId: string }) {
  const titleId = useId();
  const team = useTeam(workId);
  const [editing, setEditing] = useState<Editing | null>(null);

  if (team.isPending) return <Skeleton label="Loading the team…" rows={2} />;
  if (team.isError) {
    return (
      <ProblemNotice
        error={team.error}
        title="The team couldn't be loaded"
        fallback="Nothing was changed. Try again in a moment."
        onRetry={() => void team.refetch()}
      />
    );
  }
  const data = team.data;
  const manage = data.can_manage;
  const current = data.participants.filter((item) => item.ended_at === null);
  const earlier = [
    ...data.participants
      .filter((item) => item.ended_at !== null)
      .map((item) => ({ ...item, label: ROLE_LABELS[item.contribution_role] })),
    ...data.assignments
      .filter((item) => item.ended_at !== null)
      .map((item) => ({ ...item, label: ROLE_LABELS[item.role] })),
  ].sort((a, b) => (b.ended_at ?? "").localeCompare(a.ended_at ?? ""));
  const active = (role: AssignmentRole) =>
    data.assignments.find(
      (item) => item.role === role && item.ended_at === null,
    ) ?? null;

  return (
    <section className="section" aria-labelledby={titleId}>
      <h2 id={titleId} className="section__title">
        People
      </h2>
      <div className="panel">
        <ul className="team-list" aria-label="Current team">
          {current.map((member) => (
            <li className="team-list__item" key={member.id}>
              <div className="team-list__who">
                <strong>{member.person.display_name}</strong>
                <span className="muted">
                  {ROLE_LABELS[member.contribution_role]} ·{" "}
                  <Since from={member.started_at} />
                </span>
              </div>
              {manage && member.contribution_role === "co_researcher" ? (
                <Button
                  variant="ghost"
                  onClick={() =>
                    setEditing({ kind: "end_participant", participant: member })
                  }
                >
                  End
                </Button>
              ) : null}
            </li>
          ))}
          {(["supervisor", "examiner"] as const).map((role) => {
            const held = active(role);
            return (
              <li className="team-list__item" key={role}>
                <div className="team-list__who">
                  {held ? (
                    <strong>{held.person.display_name}</strong>
                  ) : (
                    <span className="muted">Not assigned</span>
                  )}
                  <span className="muted">
                    {ROLE_LABELS[role]}
                    {held ? (
                      <>
                        {" · "}
                        <Since from={held.started_at} />
                      </>
                    ) : null}
                  </span>
                  {held?.eligible === false ? (
                    <Badge tone="attention">
                      No longer holds the {ROLE_LABELS[role]} role
                    </Badge>
                  ) : null}
                </div>
                {manage ? (
                  <div className="team-list__actions">
                    <Button
                      variant="ghost"
                      onClick={() =>
                        setEditing({ kind: "assign", role, replaces: held })
                      }
                    >
                      {held ? "Replace" : `Assign ${role}`}
                    </Button>
                    {held ? (
                      <Button
                        variant="ghost"
                        onClick={() =>
                          setEditing({
                            kind: "end_assignment",
                            assignment: held,
                          })
                        }
                      >
                        End
                      </Button>
                    ) : null}
                  </div>
                ) : null}
              </li>
            );
          })}
        </ul>
        {manage && !editing ? (
          <div className="panel__foot">
            <Button
              variant="secondary"
              onClick={() => setEditing({ kind: "add" })}
            >
              Add co-researcher
            </Button>
          </div>
        ) : null}
        {manage && editing ? (
          <div className="panel__foot">
            <ChangeForm
              key={JSON.stringify(editing)}
              me={me}
              workId={workId}
              team={data}
              editing={editing}
              onDone={() => setEditing(null)}
            />
          </div>
        ) : null}
      </div>
      {earlier.length > 0 ? (
        <div className="team-history">
          <h3 className="team-history__title">Earlier members</h3>
          <ul className="team-history__list" aria-label="Earlier members">
            {earlier.map((member) => (
              <li key={member.id}>
                <span>
                  <strong>{member.person.display_name}</strong>, {member.label}
                </span>
                <span className="muted">
                  <ExactTime value={member.started_at} /> to{" "}
                  {member.ended_at ? (
                    <ExactTime value={member.ended_at} />
                  ) : null}
                  {member.ended_by
                    ? `, ended by ${member.ended_by.display_name}`
                    : ""}
                </span>
                {member.end_reason ? (
                  <blockquote className="timeline__quote">
                    {member.end_reason}
                  </blockquote>
                ) : null}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </section>
  );
}

import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Controller, useForm } from "react-hook-form";
import { useLocation } from "react-router-dom";
import { z } from "zod";

import { Button } from "../../ui/Button";
import { ErrorSummary } from "../../ui/ErrorSummary";
import { Field, SelectInput } from "../../ui/Field";
import { type FormField, summaryItems } from "../../ui/forms";
import { SegmentedControl } from "../../ui/SegmentedControl";
import { EmptyState, Notice, ProblemNotice, Skeleton } from "../../ui/States";
import { When } from "../../ui/When";
import type { Me } from "../identity/api";
import { AuthLayout } from "../identity/AuthLayout";
import { describeScope } from "../identity/navigation";
import {
  agentKeys,
  agentName,
  approveAuthorization,
  denyAuthorization,
  describeAuthorization,
  RESPONSIBILITY,
} from "./api";
import { leaveFor } from "./leave";

type Access = "write" | "read";

const schema = z.object({
  role: z.string().min(1, "Choose the role your agent acts in."),
  access: z.enum(["write", "read"]),
});

type ConsentValues = z.infer<typeof schema>;

const FIELDS: readonly FormField<ConsentValues>[] = [
  { name: "role", id: "connect-role", label: "Role" },
];

/** The consent token travels in the URL fragment, which never reaches a server log. */
function consentToken(hash: string): string | null {
  const token = new URLSearchParams(hash.replace(/^#/, "")).get("request");
  return token && /^rmq_[\w-]{10,200}$/.test(token) ? token : null;
}

/** RM-098: the user allows or denies an agent's request to act for them. */
export function ConnectAgentPage({ me }: { me: Me }) {
  const location = useLocation();
  const token = consentToken(location.hash);
  const request = useQuery({
    queryKey: agentKeys.authorization(token ?? ""),
    queryFn: () => describeAuthorization(token ?? "", me.csrf_token),
    enabled: token !== null,
    retry: false,
    staleTime: Infinity,
  });

  return (
    <AuthLayout>
      <section className="auth__card" aria-labelledby="connect-heading">
        <div className="auth__intro">
          <h1 id="connect-heading" className="auth__title">
            Connect an agent
          </h1>
          <p className="auth__lede">
            An AI agent you use asks to work in ResearchMAP as you, signed in as{" "}
            {me.user.email}.
          </p>
        </div>
        {token === null ? (
          <EmptyState icon="alert" title="This link isn't complete">
            <p>Start connecting again from your agent.</p>
          </EmptyState>
        ) : request.isPending ? (
          <Skeleton label="Loading the agent's request…" rows={3} />
        ) : request.isError ? (
          <ProblemNotice
            error={request.error}
            fallback="The agent's request couldn't be loaded."
            title="This request can't be answered"
          />
        ) : (
          <ConsentForm
            me={me}
            token={token}
            clientName={request.data.client_name}
            redirectTarget={request.data.redirect_target}
            requestedWrite={request.data.requested_write}
            expiresAt={request.data.expires_at}
          />
        )}
      </section>
    </AuthLayout>
  );
}

function ConsentForm({
  me,
  token,
  clientName,
  redirectTarget,
  requestedWrite,
  expiresAt,
}: {
  me: Me;
  token: string;
  clientName: string | null;
  redirectTarget: string;
  requestedWrite: boolean;
  expiresAt: string;
}) {
  const [summaryFocus, setSummaryFocus] = useState(0);
  const form = useForm<ConsentValues>({
    shouldFocusError: false,
    resolver: zodResolver(schema),
    defaultValues: {
      role: me.active_role?.assignment_id ?? "",
      access: requestedWrite ? "write" : "read",
    },
  });
  const leave = (answer: { redirect_to: string }) => {
    leaveFor(answer.redirect_to);
  };
  const allow = useMutation({
    mutationFn: (values: ConsentValues) =>
      approveAuthorization(
        token,
        values.role,
        values.access === "write",
        me.csrf_token,
      ),
    onSuccess: leave,
  });
  const deny = useMutation({
    mutationFn: () => denyAuthorization(token, me.csrf_token),
    onSuccess: leave,
  });
  const answered = allow.isSuccess || deny.isSuccess;
  const busy = allow.isPending || deny.isPending || answered;
  const errors = form.formState.errors;
  const name = agentName(clientName);

  return (
    <form
      className="form"
      noValidate
      aria-label="Answer the agent"
      onSubmit={form.handleSubmit(
        (values) => allow.mutate(values),
        () => setSummaryFocus((count) => count + 1),
      )}
    >
      <ErrorSummary
        action="connecting the agent"
        items={summaryItems(errors, FIELDS)}
        focusKey={summaryFocus}
      />
      <dl className="facts">
        <dt>Agent</dt>
        <dd>
          <strong>{name}</strong>
          {clientName ? null : (
            <span className="muted"> (it didn't give a name)</span>
          )}
        </dd>
        <dt>Returns to</dt>
        <dd className="mono">{redirectTarget}</dd>
        <dt>Answer by</dt>
        <dd>
          <When value={expiresAt} />
        </dd>
      </dl>
      <Field
        id="connect-role"
        label="Role"
        hint="The agent acts only in this role. To use another role, connect again."
        error={errors.role?.message}
      >
        <SelectInput {...form.register("role")}>
          {me.roles.map((role) => (
            <option key={role.assignment_id} value={role.assignment_id}>
              {role.role_name} · {describeScope(role)}
            </option>
          ))}
        </SelectInput>
      </Field>
      {requestedWrite ? (
        <Controller
          control={form.control}
          name="access"
          render={({ field }) => (
            <SegmentedControl<Access>
              label="Access"
              value={field.value}
              onValueChange={field.onChange}
              options={[
                { value: "write", label: "Read and write" },
                { value: "read", label: "Read only" },
              ]}
            />
          )}
        />
      ) : (
        <p className="muted">The agent asked only to read.</p>
      )}
      <Notice tone="warning" title="You are responsible for your agent">
        <p>{RESPONSIBILITY}</p>
      </Notice>
      <ProblemNotice
        error={allow.error ?? deny.error}
        fallback="Your answer couldn't be saved. Try again."
      />
      {answered ? (
        <p role="status" className="muted">
          Returning you to {name}…
        </p>
      ) : null}
      <div className="form-actions">
        <Button type="submit" variant="primary" size="lg" disabled={busy}>
          {allow.isPending ? "Connecting…" : "Allow"}
        </Button>
        <Button size="lg" disabled={busy} onClick={() => deny.mutate()}>
          Deny
        </Button>
      </div>
    </form>
  );
}

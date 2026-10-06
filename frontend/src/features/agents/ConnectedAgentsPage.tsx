import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";

import { Badge } from "../../ui/Badge";
import { Button } from "../../ui/Button";
import { PageHeader } from "../../ui/PageHeader";
import { EmptyState, Notice, ProblemNotice, Skeleton } from "../../ui/States";
import { When } from "../../ui/When";
import type { Me } from "../identity/api";
import {
  type AgentAction,
  type AgentConnection,
  agentKeys,
  agentName,
  disconnect,
  getPendingActions,
  isAgentAccessOff,
  RESPONSIBILITY,
  useAgentAccess,
} from "./api";

const CONNECTION_STATUS: Record<
  AgentConnection["status"],
  { label: string; tone: "success" | "neutral" | "warning" }
> = {
  active: { label: "Active", tone: "success" },
  expired: { label: "Expired", tone: "neutral" },
  role_ended: { label: "Role ended", tone: "warning" },
};

function RequestRow({ action }: { action: AgentAction }) {
  return (
    <li className="rows__row agent-request-row">
      <div className="agent-cell">
        <strong>{action.description}</strong>
        <p className="muted">
          {agentName(action.client_name)}, as {action.role_name}
        </p>
        {action.status === "running" ? (
          <span>
            <Badge tone={action.stalled ? "warning" : "info"}>
              {action.stalled ? "Interrupted" : "Running"}
            </Badge>
          </span>
        ) : null}
      </div>
      <div className="muted">
        <When value={action.created_at} />
      </div>
      <div className="muted">
        {action.status === "pending" ? (
          <>
            Expires <When value={action.expires_at} />
          </>
        ) : (
          "—"
        )}
      </div>
      <div className="agent-row__actions">
        <Button asChild size="sm" variant="primary">
          <Link
            to={`/connected-agents/actions/${action.id}`}
            aria-label={`Review: ${action.description}`}
          >
            Review
          </Link>
        </Button>
      </div>
    </li>
  );
}

function ConnectionRow({
  connection,
  me,
}: {
  connection: AgentConnection;
  me: Me;
}) {
  const queryClient = useQueryClient();
  const [confirming, setConfirming] = useState(false);
  const name = agentName(connection.client_name);
  const remove = useMutation({
    mutationFn: () => disconnect(connection.id, me.csrf_token),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: agentKeys.all }),
  });
  const status = CONNECTION_STATUS[connection.status];

  return (
    <li className="rows__row agent-connection-row">
      <div className="agent-cell">
        <strong>{name}</strong>
        <p className="muted">
          Returns to <span className="mono">{connection.redirect_target}</span>
        </p>
      </div>
      <div className="agent-cell">
        <span>{connection.role_name}</span>
        <p className="muted">
          {connection.can_write ? "Read and write" : "Read only"}
        </p>
      </div>
      <div className="agent-cell muted">
        <span>
          Connected <When value={connection.created_at} />
        </span>
        <span>
          {connection.last_used_at ? (
            <>
              Last used <When value={connection.last_used_at} />
            </>
          ) : (
            "Not used yet"
          )}
        </span>
      </div>
      <div>
        <Badge tone={status.tone}>{status.label}</Badge>
      </div>
      <div className="agent-row__actions">
        {confirming ? null : (
          <Button
            size="sm"
            variant="danger"
            onClick={() => setConfirming(true)}
          >
            Disconnect <span className="visually-hidden">{name}</span>
          </Button>
        )}
      </div>
      {confirming ? (
        <div
          className="agent-row__confirm"
          role="group"
          aria-label={`Disconnect ${name}`}
        >
          <p>
            {name} stops at once: it can't read or do anything more, and the
            decisions it prepared that you haven't confirmed are cancelled.
          </p>
          <ProblemNotice
            error={remove.error}
            fallback="The agent couldn't be disconnected. Try again."
          />
          <div className="form-actions">
            <Button onClick={() => setConfirming(false)}>Cancel</Button>
            <Button
              variant="danger"
              disabled={remove.isPending}
              onClick={() => remove.mutate()}
            >
              {remove.isPending ? "Disconnecting…" : "Disconnect"}
            </Button>
          </div>
        </div>
      ) : null}
    </li>
  );
}

/** RM-098: the user's connected agents and the decisions they wait to confirm. */
export function ConnectedAgentsPage({ me }: { me: Me }) {
  const connections = useAgentAccess();
  const requests = useQuery({
    queryKey: agentKeys.pending,
    queryFn: ({ signal }) => getPendingActions(signal),
  });

  if (isAgentAccessOff(connections.error)) {
    return (
      <div className="page">
        <PageHeader title="Connected agents" />
        <EmptyState icon="info" title="Agent access is turned off">
          <p>
            This ResearchMAP doesn't accept AI agents. You can still do
            everything here yourself.
          </p>
        </EmptyState>
      </div>
    );
  }

  return (
    <div className="page agents-page">
      <PageHeader
        title="Connected agents"
        description="AI agents you allowed to work in ResearchMAP as you, each in one of your roles."
      />
      <Notice tone="info" title="You are responsible for your agents">
        <p>{RESPONSIBILITY}</p>
      </Notice>
      <section className="section" aria-labelledby="agent-requests-title">
        <h2 id="agent-requests-title" className="section__title">
          Waiting for you
        </h2>
        {requests.isPending ? (
          <Skeleton label="Loading agent requests…" rows={2} />
        ) : requests.isError ? (
          <ProblemNotice
            error={requests.error}
            fallback="Agent requests couldn't be loaded."
            onRetry={() => void requests.refetch()}
          />
        ) : requests.data.items.length === 0 ? (
          <EmptyState icon="check" title="Nothing is waiting for you">
            <p>
              Decisions your agents prepare appear here until you confirm or
              decline them. Unconfirmed decisions expire after a day.
            </p>
          </EmptyState>
        ) : (
          <div className="rows agent-request-rows">
            <div className="rows__head" aria-hidden="true">
              <span>Prepared decision</span>
              <span>Prepared</span>
              <span>Expires</span>
              <span>Actions</span>
            </div>
            <ul className="rows__list" aria-label="Agent requests">
              {requests.data.items.map((action) => (
                <RequestRow key={action.id} action={action} />
              ))}
            </ul>
          </div>
        )}
      </section>
      <section className="section" aria-labelledby="agent-connections-title">
        <h2 id="agent-connections-title" className="section__title">
          Connections
        </h2>
        {connections.isPending ? (
          <Skeleton label="Loading connected agents…" rows={2} />
        ) : connections.isError ? (
          <ProblemNotice
            error={connections.error}
            fallback="Connected agents couldn't be loaded."
            onRetry={() => void connections.refetch()}
          />
        ) : connections.data.items.length === 0 ? (
          <EmptyState icon="info" title="No agents are connected">
            <p>
              Connect an agent from the agent itself, using ResearchMAP's MCP
              address. You'll be asked here to allow it, and to choose the role
              it acts in.
            </p>
          </EmptyState>
        ) : (
          <div className="rows agent-connection-rows">
            <div className="rows__head" aria-hidden="true">
              <span>Agent</span>
              <span>Role and access</span>
              <span>Activity</span>
              <span>Status</span>
              <span>Actions</span>
            </div>
            <ul className="rows__list" aria-label="Connected agents">
              {connections.data.items.map((connection) => (
                <ConnectionRow
                  key={connection.id}
                  connection={connection}
                  me={me}
                />
              ))}
            </ul>
          </div>
        )}
      </section>
    </div>
  );
}

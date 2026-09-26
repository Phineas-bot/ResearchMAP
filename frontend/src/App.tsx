import { useQuery } from "@tanstack/react-query";

import { isApiProblemError } from "./api/client";
import { fetchSystemReadiness } from "./api/system";

const displayNames: Record<string, string> = {
  postgres: "PostgreSQL + pgvector",
  neo4j: "Neo4j graph",
  document_storage: "Document storage",
};

function StatusBadge({
  status,
}: {
  status: "ready" | "degraded" | "unavailable";
}) {
  return (
    <span className={`status-badge status-badge--${status}`}>{status}</span>
  );
}

export function WorkspacePage() {
  const readiness = useQuery({
    queryKey: ["system-readiness"],
    queryFn: ({ signal }) => fetchSystemReadiness(signal),
    retry: false,
    refetchInterval: 10_000,
  });
  const problem = isApiProblemError(readiness.error) ? readiness.error : null;

  return (
    <main className="workspace">
      <header className="hero">
        <div>
          <p className="eyebrow">Local research infrastructure</p>
          <h1>ResearchMAP</h1>
          <p className="lede">
            A visible foundation for turning research activity into connected,
            inspectable knowledge.
          </p>
        </div>
        <div className="brand-mark" aria-hidden="true">
          RM
        </div>
      </header>

      <section
        className="status-panel"
        aria-labelledby="runtime-heading"
        aria-live="polite"
      >
        <div className="status-panel__heading">
          <div>
            <p className="eyebrow">Runtime</p>
            <h2 id="runtime-heading">Workspace status</h2>
          </div>
          {readiness.data ? (
            <StatusBadge status={readiness.data.status} />
          ) : null}
        </div>

        {readiness.isPending ? (
          <div className="notice notice--loading" role="status">
            <span className="spinner" aria-hidden="true" />
            Checking the local stack…
          </div>
        ) : null}

        {readiness.isError ? (
          <div className="notice notice--error" role="alert">
            <strong>The API cannot be reached.</strong>
            <span>
              {problem?.message ??
                "Check the frontend and API container logs, then retry."}
            </span>
            {problem ? <span>Reference: {problem.requestId}</span> : null}
            <button type="button" onClick={() => readiness.refetch()}>
              Retry check
            </button>
          </div>
        ) : null}

        {readiness.data ? (
          <>
            {readiness.data.status === "degraded" ? (
              <div className="notice notice--warning" role="status">
                <strong>The workspace is running in degraded mode.</strong>
                <span>Resolve the unavailable dependency shown below.</span>
              </div>
            ) : (
              <div className="notice notice--success" role="status">
                <strong>The local stack is ready.</strong>
                <span>All required dependency checks passed.</span>
              </div>
            )}

            <ul className="dependency-grid" aria-label="Dependency readiness">
              {readiness.data.dependencies.map((dependency) => (
                <li className="dependency-card" key={dependency.name}>
                  <div>
                    <h3>{displayNames[dependency.name] ?? dependency.name}</h3>
                    <p>{dependency.detail}</p>
                  </div>
                  <StatusBadge status={dependency.status} />
                </li>
              ))}
            </ul>
          </>
        ) : null}
      </section>

      <footer>
        <span>Walking skeleton · local environment</span>
        <a href="/api/docs">API documentation</a>
      </footer>
    </main>
  );
}

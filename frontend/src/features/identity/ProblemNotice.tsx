import { isApiProblemError } from "../../api/client";

function problemMessage(error: unknown, fallback: string): string {
  return isApiProblemError(error) ? error.message : fallback;
}

export function ProblemNotice({
  error,
  fallback,
}: {
  error: unknown;
  fallback: string;
}) {
  if (!error) return null;
  return (
    <div className="notice notice--error" role="alert">
      <strong>{problemMessage(error, fallback)}</strong>
      {isApiProblemError(error) ? (
        <span>Reference: {error.requestId}</span>
      ) : null}
    </div>
  );
}

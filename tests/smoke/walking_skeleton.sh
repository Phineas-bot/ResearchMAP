#!/usr/bin/env bash
set -euo pipefail

compose=(docker compose)

cleanup() {
  "${compose[@]}" down --volumes --remove-orphans
}
trap cleanup EXIT

"${compose[@]}" up -d --build --wait

"${compose[@]}" exec -T api alembic upgrade head
"${compose[@]}" exec -T api alembic downgrade base
"${compose[@]}" exec -T api alembic upgrade head

curl --fail --silent --show-error http://localhost:${FRONTEND_PORT:-3000}/ \
  | grep --quiet "ResearchMAP"

ready_response="$(curl --fail --silent --show-error \
  http://localhost:${API_PORT:-8000}/api/v1/system/readiness)"
grep --quiet '"status":"ready"' <<<"${ready_response}"
grep --quiet '"name":"postgres"' <<<"${ready_response}"
grep --quiet '"name":"neo4j"' <<<"${ready_response}"
grep --quiet '"name":"document_storage"' <<<"${ready_response}"

"${compose[@]}" stop neo4j

degraded_response=""
for _attempt in $(seq 1 20); do
  degraded_response="$(curl --silent --show-error \
    http://localhost:${API_PORT:-8000}/api/v1/system/readiness || true)"
  if grep --quiet '"status":"degraded"' <<<"${degraded_response}"; then
    break
  fi
  sleep 1
done

grep --quiet '"status":"degraded"' <<<"${degraded_response}"
grep --quiet '"name":"neo4j","status":"unavailable"' <<<"${degraded_response}"

echo "ResearchMAP walking-skeleton smoke test passed."

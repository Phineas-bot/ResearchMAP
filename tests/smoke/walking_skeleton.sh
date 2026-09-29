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

# PostgreSQL-backed backend tests run against a disposable database on the Compose network.
postgres_user="${POSTGRES_USER:-researchmap}"
"${compose[@]}" exec -T postgres createdb -U "${postgres_user}" researchmap_test
docker build --target test -t researchmap-backend-test backend
docker run --rm --network researchmap \
  -e TEST_DATABASE_URL="postgresql://${postgres_user}:${POSTGRES_PASSWORD:-researchmap-local-only}@postgres:5432/researchmap_test" \
  -e RESEARCHMAP_REQUIRE_POSTGRES_TESTS=1 \
  researchmap-backend-test pytest -m postgres

# Durable work queued while the worker is down completes after it restarts.
"${compose[@]}" stop worker
seed_output="$("${compose[@]}" exec -T api python -m app.system.devtools seed)"
correlation_id="$(sed -E 's/.*"correlation_id": "([0-9a-f-]+)".*/\1/' <<<"${seed_output}")"
"${compose[@]}" start worker

work_status=""
for _attempt in $(seq 1 30); do
  work_status="$("${compose[@]}" exec -T api python -m app.system.devtools status "${correlation_id}")"
  if grep --quiet '"status": "succeeded"' <<<"${work_status}"; then
    break
  fi
  sleep 2
done
grep --quiet '"status": "succeeded"' <<<"${work_status}"
grep --quiet '"verification_status": "verified"' <<<"${work_status}"
"${compose[@]}" logs worker | grep "${correlation_id}" | grep --quiet '"message": "job succeeded"'

# Destructive development reset is refused in production.
if "${compose[@]}" exec -T -e RESEARCHMAP_ENV=production api \
  python -m app.system.devtools reset --confirm; then
  echo "development reset ran with RESEARCHMAP_ENV=production" >&2
  exit 1
fi
"${compose[@]}" exec -T api python -m app.system.devtools reset --confirm

# Institutional sign-in yields only the user's own scoped workspace over real HTTP.
api="http://localhost:${API_PORT:-8000}/api/v1"
cookie_jar="$(mktemp)"
"${compose[@]}" exec -T api python -m app.identity.cli seed-demo >/dev/null
if "${compose[@]}" exec -T -e RESEARCHMAP_BOOTSTRAP_PASSWORD=another-strong-password api \
  python -m app.identity.cli bootstrap-admin --email second@researchmap.test --display-name Second; then
  echo "bootstrap-admin ran although an administrator exists" >&2
  exit 1
fi
test "$(curl --silent --output /dev/null --write-out '%{http_code}' "${api}/me")" = "401"
me_response="$(curl --fail --silent --show-error --cookie-jar "${cookie_jar}" \
  --header 'Content-Type: application/json' \
  --data '{"email":"coordinator@researchmap.test","password":"researchmap-demo-only"}' \
  "${api}/auth/sign-in")"
grep --quiet '"role_code":"department_coordinator"' <<<"${me_response}"
grep --quiet '"capabilities":\["users.read_scoped","workspace.department"\]' <<<"${me_response}"
csrf_token="$(sed -E 's/.*"csrf_token":"([^"]+)".*/\1/' <<<"${me_response}")"
mathematician_id="$("${compose[@]}" exec -T postgres psql -U "${postgres_user}" \
  -d "${POSTGRES_DB:-researchmap}" -tAc \
  "SELECT id FROM users WHERE email = 'mathematician@researchmap.test'")"
test "$(curl --silent --output /dev/null --write-out '%{http_code}' --cookie "${cookie_jar}" \
  "${api}/users/${mathematician_id}")" = "404"
test "$(curl --silent --output /dev/null --write-out '%{http_code}' --cookie "${cookie_jar}" \
  --request POST "${api}/auth/sign-out")" = "403"
test "$(curl --silent --output /dev/null --write-out '%{http_code}' --cookie "${cookie_jar}" \
  --header "X-CSRF-Token: ${csrf_token}" --request POST "${api}/auth/sign-out")" = "204"
test "$(curl --silent --output /dev/null --write-out '%{http_code}' --cookie "${cookie_jar}" \
  "${api}/me")" = "401"
rm -f "${cookie_jar}"

# The browser origin proxies the same cookie session through nginx.
frontend_api="http://localhost:${FRONTEND_PORT:-3000}/api/v1"
researcher_me="$(curl --fail --silent --show-error --cookie-jar "${cookie_jar}" \
  --header 'Content-Type: application/json' \
  --data '{"email":"researcher@researchmap.test","password":"researchmap-demo-only"}' \
  "${frontend_api}/auth/sign-in")"
curl --fail --silent --show-error --cookie "${cookie_jar}" "${frontend_api}/me" \
  | grep --quiet '"capabilities":\["workspace.research"\]'

# A researcher drafts a proposal; earlier revisions stay readable and private.
researcher_csrf="$(sed -E 's/.*"csrf_token":"([^"]+)".*/\1/' <<<"${researcher_me}")"
proposal="$(curl --fail --silent --show-error --cookie "${cookie_jar}" \
  --header 'Content-Type: application/json' --header "X-CSRF-Token: ${researcher_csrf}" \
  --data '{"research_type":"BSC_PROJECT","title":"Smoke draft","keywords":["smoke"]}' \
  "${frontend_api}/proposals")"
proposal_id="$(sed -E 's/^\{"id":"([^"]+)".*/\1/' <<<"${proposal}")"
first_revision_id="$(sed -E 's/.*"current_revision":\{"id":"([^"]+)".*/\1/' <<<"${proposal}")"
curl --fail --silent --show-error --cookie "${cookie_jar}" \
  --header 'Content-Type: application/json' --header "X-CSRF-Token: ${researcher_csrf}" \
  --data '{"base_version_number":1,"title":"Smoke draft, revised","keywords":["smoke"]}' \
  "${frontend_api}/proposals/${proposal_id}/versions" | grep --quiet '"current_version_number":2'
curl --fail --silent --show-error --cookie "${cookie_jar}" \
  "${frontend_api}/proposal-versions/${first_revision_id}" | grep --quiet '"title":"Smoke draft"'

# An incomplete draft cannot be submitted; the complete current revision can, exactly once.
submit_url="${frontend_api}/proposals/${proposal_id}/submit"
test "$(curl --silent --output /dev/null --write-out '%{http_code}' --cookie "${cookie_jar}" \
  --header 'Content-Type: application/json' --header "X-CSRF-Token: ${researcher_csrf}" \
  --data '{"base_version_number":2}' "${submit_url}")" = "422"
complete_revision="$(curl --fail --silent --show-error --cookie "${cookie_jar}" \
  --header 'Content-Type: application/json' --header "X-CSRF-Token: ${researcher_csrf}" \
  --data '{"base_version_number":2,"title":"Smoke draft, revised","abstract":"Smoke abstract.","keywords":["smoke"],"methodology_summary":"Smoke method."}' \
  "${frontend_api}/proposals/${proposal_id}/versions")"
grep --quiet '"current_version_number":3' <<<"${complete_revision}"
submitted_revision_id="$(sed -E 's/.*"current_revision":\{"id":"([^"]+)".*/\1/' <<<"${complete_revision}")"
curl --fail --silent --show-error --cookie "${cookie_jar}" \
  --header 'Content-Type: application/json' --header "X-CSRF-Token: ${researcher_csrf}" \
  --data '{"base_version_number":3}' "${submit_url}" | grep --quiet '"status":"submitted"'
test "$(curl --silent --output /dev/null --write-out '%{http_code}' --cookie "${cookie_jar}" \
  --header 'Content-Type: application/json' --header "X-CSRF-Token: ${researcher_csrf}" \
  --data '{"base_version_number":3}' "${submit_url}")" = "409"
test "$(curl --silent --output /dev/null --write-out '%{http_code}' --cookie "${cookie_jar}" \
  --header 'Content-Type: application/json' --header "X-CSRF-Token: ${researcher_csrf}" \
  --data '{"base_version_number":3,"title":"Changed after submission","keywords":["smoke"]}' \
  "${frontend_api}/proposals/${proposal_id}/versions")" = "409"
rm -f "${cookie_jar}"
curl --fail --silent --show-error --cookie-jar "${cookie_jar}" \
  --header 'Content-Type: application/json' \
  --data '{"email":"mathematician@researchmap.test","password":"researchmap-demo-only"}' \
  "${frontend_api}/auth/sign-in" >/dev/null
test "$(curl --silent --output /dev/null --write-out '%{http_code}' --cookie "${cookie_jar}" \
  "${frontend_api}/proposals/${proposal_id}")" = "404"
rm -f "${cookie_jar}"

# The department coordinator sees exactly the submitted proposal in their queue.
curl --fail --silent --show-error --cookie-jar "${cookie_jar}" \
  --header 'Content-Type: application/json' \
  --data '{"email":"coordinator@researchmap.test","password":"researchmap-demo-only"}' \
  "${frontend_api}/auth/sign-in" >/dev/null
queue="$(curl --fail --silent --show-error --cookie "${cookie_jar}" "${frontend_api}/proposals")"
grep --quiet "\"id\":\"${proposal_id}\"" <<<"${queue}"
grep --quiet '"total":1' <<<"${queue}"
curl --fail --silent --show-error --cookie "${cookie_jar}" \
  "${frontend_api}/proposals/${proposal_id}" | grep --quiet '"status":"submitted"'

# Submitting queued a related-work check for the department. The worker runs it with the
# pinned local model, which loads on the first check.
wait_for_check() {
  local check=""
  for _attempt in $(seq 1 120); do
    check="$(curl --silent --show-error --cookie "${cookie_jar}" \
      "${frontend_api}/proposal-versions/${submitted_revision_id}/analysis" || true)"
    if grep --quiet -E '"state":"(completed|failed)"' <<<"${check}"; then
      break
    fi
    sleep 2
  done
  printf '%s' "${check}"
}
department_check="$(wait_for_check)"
grep --quiet '"state":"completed"' <<<"${department_check}"
grep --quiet '"scope":"department"' <<<"${department_check}"
grep --quiet '"origin":"submission"' <<<"${department_check}"
grep --quiet '"name":"sentence-transformers/all-MiniLM-L6-v2"' <<<"${department_check}"
rm -f "${cookie_jar}"

# The researcher runs their own check, which only compares their own proposals.
researcher_me="$(curl --fail --silent --show-error --cookie-jar "${cookie_jar}" \
  --header 'Content-Type: application/json' \
  --data '{"email":"researcher@researchmap.test","password":"researchmap-demo-only"}' \
  "${frontend_api}/auth/sign-in")"
researcher_csrf="$(sed -E 's/.*"csrf_token":"([^"]+)".*/\1/' <<<"${researcher_me}")"
test "$(curl --silent --output /dev/null --write-out '%{http_code}' --cookie "${cookie_jar}" \
  --request POST --header "X-CSRF-Token: ${researcher_csrf}" \
  "${frontend_api}/proposal-versions/${submitted_revision_id}/analyses")" = "202"
owner_check="$(wait_for_check)"
grep --quiet '"state":"completed"' <<<"${owner_check}"
grep --quiet '"scope":"owner"' <<<"${owner_check}"
rm -f "${cookie_jar}"

# The pinned model still meets the recorded retrieval baseline on the fixed fixture.
"${compose[@]}" exec -T worker python -m app.research_knowledge.evaluate >/dev/null

# The coordinator returns the submitted revision; the researcher revises and resubmits;
# the coordinator approves, which creates exactly one ResearchWork.
sign_in_as() {
  rm -f "${cookie_jar}"
  curl --fail --silent --show-error --cookie-jar "${cookie_jar}" \
    --header 'Content-Type: application/json' \
    --data "{\"email\":\"$1@researchmap.test\",\"password\":\"researchmap-demo-only\"}" \
    "${frontend_api}/auth/sign-in"
}
csrf_of() {
  sed -E 's/.*"csrf_token":"([^"]+)".*/\1/' <<<"$1"
}
coordinator_csrf="$(csrf_of "$(sign_in_as coordinator)")"
test "$(curl --silent --output /dev/null --write-out '%{http_code}' --cookie "${cookie_jar}" \
  --header 'Content-Type: application/json' --header "X-CSRF-Token: ${coordinator_csrf}" \
  --data '{"decision":"request_revision","rationale":"Explain how the smoke data is anonymised."}' \
  "${frontend_api}/proposal-versions/${submitted_revision_id}/reviews")" = "201"
researcher_csrf="$(csrf_of "$(sign_in_as researcher)")"
test "$(curl --silent --output /dev/null --write-out '%{http_code}' --cookie "${cookie_jar}" \
  --header 'Content-Type: application/json' --header "X-CSRF-Token: ${researcher_csrf}" \
  --data '{"base_version_number":3}' "${submit_url}")" = "409"
revised_proposal="$(curl --fail --silent --show-error --cookie "${cookie_jar}" \
  --header 'Content-Type: application/json' --header "X-CSRF-Token: ${researcher_csrf}" \
  --data '{"base_version_number":3,"title":"Smoke draft, anonymised","abstract":"Smoke abstract.","keywords":["smoke"],"methodology_summary":"Smoke method, anonymised."}' \
  "${frontend_api}/proposals/${proposal_id}/versions")"
resubmitted_revision_id="$(sed -E 's/.*"current_revision":\{"id":"([^"]+)".*/\1/' <<<"${revised_proposal}")"
curl --fail --silent --show-error --cookie "${cookie_jar}" \
  --header 'Content-Type: application/json' --header "X-CSRF-Token: ${researcher_csrf}" \
  --data '{"base_version_number":4}' "${submit_url}" | grep --quiet '"status":"submitted"'
coordinator_csrf="$(csrf_of "$(sign_in_as coordinator)")"
approve() {
  curl --silent --output /dev/null --write-out '%{http_code}' --cookie "${cookie_jar}" \
    --header 'Content-Type: application/json' --header "X-CSRF-Token: ${coordinator_csrf}" \
    --data '{"decision":"approve","rationale":"Well scoped."}' \
    "${frontend_api}/proposal-versions/${resubmitted_revision_id}/reviews"
}
test "$(approve)" = "201"
# An exact retry returns the recorded outcome instead of creating anything.
test "$(approve)" = "200"
researcher_csrf="$(csrf_of "$(sign_in_as researcher)")"
approved_proposal="$(curl --fail --silent --show-error --cookie "${cookie_jar}" \
  "${frontend_api}/proposals/${proposal_id}")"
grep --quiet '"status":"approved"' <<<"${approved_proposal}"
grep --quiet '"research_work":{"id":"' <<<"${approved_proposal}"
grep --quiet '"title":"Smoke draft, anonymised","status":"active"' <<<"${approved_proposal}"

# The ResearchWork starts its pinned BSc workflow. The coordinator has no authority over
# the researcher's step and changes nothing; the researcher takes it, and a retry with the
# same idempotency key returns the recorded step.
research_work_id="$(sed -E 's/.*"research_work":\{"id":"([^"]+)".*/\1/' <<<"${approved_proposal}")"
workflow_url="${frontend_api}/research-works/${research_work_id}/workflow"
curl --fail --silent --show-error --cookie "${cookie_jar}" "${workflow_url}" \
  | grep --quiet '"revision":0,"current_stage":{"code":"ACTIVE_RESEARCH"'
first_step() {
  curl --silent --output /dev/null --write-out '%{http_code}' --cookie "${cookie_jar}" \
    --header 'Content-Type: application/json' --header "X-CSRF-Token: $1" \
    --header "Idempotency-Key: $2" \
    --data '{"action":"START_DRAFT_SUBMISSION","workflow_revision":0}' \
    "${frontend_api}/research-works/${research_work_id}/transitions"
}
coordinator_csrf="$(csrf_of "$(sign_in_as coordinator)")"
test "$(first_step "${coordinator_csrf}" smoke-coordinator-step)" = "403"
researcher_csrf="$(csrf_of "$(sign_in_as researcher)")"
test "$(first_step "${researcher_csrf}" smoke-researcher-step)" = "201"
test "$(first_step "${researcher_csrf}" smoke-researcher-step)" = "200"
curl --fail --silent --show-error --cookie "${cookie_jar}" "${workflow_url}" \
  | grep --quiet '"revision":1,"current_stage":{"code":"DRAFT_SUBMISSION"'
rm -f "${cookie_jar}"
test "$("${compose[@]}" exec -T postgres psql -U "${postgres_user}" -d "${POSTGRES_DB:-researchmap}" \
  -tAc "SELECT count(*) FROM research_works WHERE proposal_id = '${proposal_id}'")" = "1"
test "$("${compose[@]}" exec -T postgres psql -U "${postgres_user}" -d "${POSTGRES_DB:-researchmap}" \
  -tAc "SELECT count(*) FROM workflow_history h JOIN workflow_instances i ON i.id = h.instance_id
        WHERE i.research_work_id = '${research_work_id}'")" = "2"

# The coordinator assigns a supervisor, recorded once even when the request is retried.
# After the researcher submits the draft, the assigned supervisor takes the review step.
admin_csrf="$(csrf_of "$(sign_in_as admin)")"
admin_users="$(curl --fail --silent --show-error --cookie "${cookie_jar}" \
  "${frontend_api}/admin/users?page_size=100")"
supervisor_id="$(sed -E 's/.*"id":"([^"]+)","email":"mathematician@researchmap.test".*/\1/' <<<"${admin_users}")"
department_id="$(sed -E 's/.*"department":\{"id":"([^"]+)".*/\1/' <<<"${approved_proposal}")"
curl --fail --silent --show-error --cookie "${cookie_jar}" \
  --header 'Content-Type: application/json' --header "X-CSRF-Token: ${admin_csrf}" \
  --data "{\"role_code\":\"supervisor\",\"department_id\":\"${department_id}\"}" \
  "${frontend_api}/admin/users/${supervisor_id}/role-assignments" >/dev/null
coordinator_csrf="$(csrf_of "$(sign_in_as coordinator)")"
assign_supervisor() {
  curl --silent --output /dev/null --write-out '%{http_code}' --cookie "${cookie_jar}" \
    --header 'Content-Type: application/json' --header "X-CSRF-Token: ${coordinator_csrf}" \
    --header 'Idempotency-Key: smoke-assign-supervisor' \
    --data "{\"role\":\"supervisor\",\"user_id\":\"${supervisor_id}\",\"team_revision\":0}" \
    "${frontend_api}/research-works/${research_work_id}/assignments"
}
test "$(assign_supervisor)" = "201"
test "$(assign_supervisor)" = "200"
curl --fail --silent --show-error --cookie "${cookie_jar}" \
  "${frontend_api}/research-works/summary" | grep --quiet '"key":"department","label":"Department research works","count":1'
step() {
  curl --silent --output /dev/null --write-out '%{http_code}' --cookie "${cookie_jar}" \
    --header 'Content-Type: application/json' --header "X-CSRF-Token: $1" \
    --header "Idempotency-Key: $2" \
    --data "{\"action\":\"$3\",\"workflow_revision\":$4}" \
    "${frontend_api}/research-works/${research_work_id}/transitions"
}
researcher_csrf="$(csrf_of "$(sign_in_as researcher)")"
test "$(step "${researcher_csrf}" smoke-submit-draft SUBMIT_DRAFT 1)" = "201"
supervisor_me="$(sign_in_as mathematician)"
supervisor_csrf="$(csrf_of "${supervisor_me}")"
supervisor_role="$(sed -E 's/.*"assignment_id":"([^"]+)","role_code":"supervisor".*/\1/' <<<"${supervisor_me}")"
curl --fail --silent --show-error --cookie "${cookie_jar}" --request PUT \
  --header 'Content-Type: application/json' --header "X-CSRF-Token: ${supervisor_csrf}" \
  --data "{\"assignment_id\":\"${supervisor_role}\"}" "${frontend_api}/me/active-role" >/dev/null
test "$(step "${supervisor_csrf}" smoke-supervisor-step RECOMMEND_FINAL_SUBMISSION 2)" = "201"
curl --fail --silent --show-error --cookie "${cookie_jar}" "${workflow_url}" \
  | grep --quiet '"revision":3,"current_stage":{"code":"FINAL_SUBMISSION"'
rm -f "${cookie_jar}"
test "$("${compose[@]}" exec -T postgres psql -U "${postgres_user}" -d "${POSTGRES_DB:-researchmap}" \
  -tAc "SELECT count(*) FROM work_assignments WHERE research_work_id = '${research_work_id}'")" = "1"

# The worker created the work's submission requirements from its pinned template; their
# states follow the workflow. The researcher records an output, once even when retried.
researcher_csrf="$(csrf_of "$(sign_in_as researcher)")"
deliverables=""
for _attempt in $(seq 1 30); do
  deliverables="$(curl --fail --silent --show-error --cookie "${cookie_jar}" \
    "${frontend_api}/research-works/${research_work_id}/submissions")"
  if grep --quiet '"prepared":true' <<<"${deliverables}"; then
    break
  fi
  sleep 2
done
grep --quiet '"code":"DRAFT_REPORT","label":"Draft report"},"stage":{"code":"DRAFT_SUBMISSION","name":"Draft submission"},"state":"SUBMITTED"' <<<"${deliverables}"
grep --quiet '"code":"FINAL_REPORT","label":"Final report"},"stage":{"code":"FINAL_SUBMISSION","name":"Final submission"},"state":"MISSING"' <<<"${deliverables}"
add_output() {
  curl --silent --output /dev/null --write-out '%{http_code}' --cookie "${cookie_jar}" \
    --header 'Content-Type: application/json' --header "X-CSRF-Token: ${researcher_csrf}" \
    --header 'Idempotency-Key: smoke-add-output' \
    --data '{"output_type":"DATASET","title":"Smoke dataset"}' \
    "${frontend_api}/research-works/${research_work_id}/outputs"
}
test "$(add_output)" = "201"
test "$(add_output)" = "200"
rm -f "${cookie_jar}"
test "$("${compose[@]}" exec -T postgres psql -U "${postgres_user}" -d "${POSTGRES_DB:-researchmap}" \
  -tAc "SELECT count(*) FROM research_outputs WHERE research_work_id = '${research_work_id}'")" = "1"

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

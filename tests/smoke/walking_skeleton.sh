#!/usr/bin/env bash
set -euo pipefail

# A disposable project of its own. compose.yaml names its project "researchmap", so without
# -p this script would take over that stack, migrate it down and delete its volumes on exit.
project="${SMOKE_PROJECT:-researchmap-smoke}"
if [[ "${project}" == "researchmap" ]]; then
  echo "Refused: the smoke test deletes its project's data; use a disposable project name." >&2
  exit 2
fi
compose=(docker compose -p "${project}")
if [[ -n "$("${compose[@]}" ps -a -q)" ]]; then
  echo "Refused: project ${project} already has containers; remove it before the smoke test." >&2
  exit 2
fi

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
docker run --rm --network "${project}_researchmap" \
  -e TEST_DATABASE_URL="postgresql://${postgres_user}:${POSTGRES_PASSWORD:-researchmap-local-only}@postgres:5432/researchmap_test" \
  -e RESEARCHMAP_REQUIRE_POSTGRES_TESTS=1 \
  -e NEO4J_TEST_URI=bolt://neo4j:7687 \
  -e NEO4J_TEST_USER="${NEO4J_USER:-neo4j}" \
  -e NEO4J_TEST_PASSWORD="${NEO4J_PASSWORD:-researchmap-local-only}" \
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
# It needs a current or upcoming semester (RM-105): the one the form pre-selects.
semesters="$(curl --fail --silent --show-error --cookie "${cookie_jar}" \
  "${frontend_api}/semesters?selectable=true")"
semester_id="$(grep -oE '\{"id":"[^"]+"[^{}]*"default":true\}' <<<"${semesters}" \
  | sed -E 's/^\{"id":"([^"]+)".*/\1/')"
test -n "${semester_id}"
proposal="$(curl --fail --silent --show-error --cookie "${cookie_jar}" \
  --header 'Content-Type: application/json' --header "X-CSRF-Token: ${researcher_csrf}" \
  --data '{"research_type":"BSC_PROJECT","semester_id":"'"${semester_id}"'","title":"Smoke draft","keywords":["smoke"]}' \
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
grep --quiet '"name":"BAAI/bge-m3"' <<<"${department_check}"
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

# Submitting needs a clean file: the generic transition refuses it. The worker created
# the work's submission requirements from its pinned template.
test "$(step "${researcher_csrf}" smoke-generic-submit SUBMIT_DRAFT 1)" = "409"
deliverables=""
for _attempt in $(seq 1 30); do
  deliverables="$(curl --fail --silent --show-error --cookie "${cookie_jar}" \
    "${frontend_api}/research-works/${research_work_id}/submissions")"
  if grep --quiet '"prepared":true' <<<"${deliverables}"; then
    break
  fi
  sleep 2
done
draft_submission_id="$(sed -E 's/.*"items":\[\{"id":"([^"]+)".*/\1/' <<<"${deliverables}")"

# The researcher uploads a PDF through the proxy; a retry with the same key returns it.
# The proxy refuses a body over its limit before the API reads it.
upload_dir="$(mktemp -d)"
"${compose[@]}" exec -T api python - >"${upload_dir}/draft.pdf" <<'PYTHON'
import sys
content = b"BT /F1 12 Tf 72 720 Td (Smoke draft report) Tj ET"
objects = [
    b"<< /Type /Catalog /Pages 2 0 R >>",
    b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
    b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R >>",
    b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
]
out = bytearray(b"%PDF-1.7\n")
offsets = []
for number, item in enumerate(objects, start=1):
    offsets.append(len(out))
    out += b"%d 0 obj\n" % number + item + b"\nendobj\n"
xref = len(out)
out += b"xref\n0 5\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % o for o in offsets)
out += b"trailer\n<< /Size 5 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % xref
sys.stdout.buffer.write(bytes(out))
PYTHON
upload() {
  # A relative name inside --form, so curl builds on Windows can open the file too.
  (cd "${upload_dir}" && curl --silent --output response.json --write-out '%{http_code}' \
    --cookie "${cookie_jar}" --header "X-CSRF-Token: ${researcher_csrf}" \
    --header "Idempotency-Key: $1" \
    --form "file=@$2;type=application/pdf;filename=Smoke draft.pdf" \
    "${frontend_api}/submissions/${draft_submission_id}/versions")
}
test "$(upload smoke-upload-draft draft.pdf)" = "201"
version_id="$(sed -E 's/^\{"id":"([^"]+)".*/\1/' "${upload_dir}/response.json")"
grep --quiet '"scan_status":"PENDING_SCAN"' "${upload_dir}/response.json"
test "$(upload smoke-upload-draft draft.pdf)" = "200"
head -c 54000000 /dev/zero >"${upload_dir}/too-large.pdf"
test "$(upload smoke-upload-too-large too-large.pdf)" = "413"

# The Compose worker scans it with ClamAV; only then can it be downloaded, byte for byte.
version_url="${frontend_api}/submission-versions/${version_id}"
scanned=""
for _attempt in $(seq 1 90); do
  scanned="$(curl --fail --silent --show-error --cookie "${cookie_jar}" "${version_url}")"
  if grep --quiet '"scan_status":"CLEAN"' <<<"${scanned}"; then
    break
  fi
  sleep 2
done
grep --quiet '"scan_status":"CLEAN"' <<<"${scanned}"
curl --fail --silent --show-error --cookie "${cookie_jar}" --dump-header "${upload_dir}/headers" \
  --output "${upload_dir}/downloaded.pdf" "${version_url}/file"
grep --quiet -i '^content-disposition: attachment' "${upload_dir}/headers"
grep --quiet -i '^x-content-type-options: nosniff' "${upload_dir}/headers"
cmp --silent "${upload_dir}/draft.pdf" "${upload_dir}/downloaded.pdf"
grep --quiet "\"sha256\":\"$(sha256sum "${upload_dir}/draft.pdf" | cut -d' ' -f1)\"" <<<"${scanned}"

# Submitting binds that exact version to the workflow step, once even when retried.
submit_draft() {
  curl --silent --output /dev/null --write-out '%{http_code}' --cookie "${cookie_jar}" \
    --header 'Content-Type: application/json' --header "X-CSRF-Token: ${researcher_csrf}" \
    --header 'Idempotency-Key: smoke-submit-draft' \
    --data "{\"submission_version_id\":\"${version_id}\",\"action\":\"SUBMIT_DRAFT\",\"workflow_revision\":1}" \
    "${frontend_api}/submissions/${draft_submission_id}/submit"
}
test "$(submit_draft)" = "201"
test "$(submit_draft)" = "200"
rm -rf "${upload_dir}"

# The API embeds queries with the same pinned model as the worker (RM-096): once the
# submitted version is indexed, the researcher's search is hybrid over a ready index.
search_page=""
for _attempt in $(seq 1 60); do
  search_page="$(curl --fail --silent --show-error --cookie "${cookie_jar}" \
    "${frontend_api}/research-search?q=smoke+draft+report")"
  if grep --quiet '"index_state":"READY"' <<<"${search_page}"; then
    break
  fi
  sleep 2
done
grep --quiet '"index_state":"READY"' <<<"${search_page}"
grep --quiet '"mode":"HYBRID"' <<<"${search_page}"
grep --quiet '"degraded_reason":null' <<<"${search_page}"

supervisor_me="$(sign_in_as mathematician)"
supervisor_csrf="$(csrf_of "${supervisor_me}")"
supervisor_role="$(sed -E 's/.*"assignment_id":"([^"]+)","role_code":"supervisor".*/\1/' <<<"${supervisor_me}")"
curl --fail --silent --show-error --cookie "${cookie_jar}" --request PUT \
  --header 'Content-Type: application/json' --header "X-CSRF-Token: ${supervisor_csrf}" \
  --data "{\"assignment_id\":\"${supervisor_role}\"}" "${frontend_api}/me/active-role" >/dev/null

# The submitted version gets one exact, immutable review case. The reviewer decides through
# that case; the generic workflow endpoint cannot bypass the evidence review.
review_queue=""
for _attempt in $(seq 1 30); do
  review_queue="$(curl --fail --silent --show-error --cookie "${cookie_jar}" \
    "${frontend_api}/submission-reviews")"
  if grep --quiet "\"id\":\"${research_work_id}\"" <<<"${review_queue}"; then
    break
  fi
  sleep 2
done
grep --quiet "\"id\":\"${research_work_id}\"" <<<"${review_queue}"
review_case_id="$(sed -E 's/^\{"items":\[\{"id":"([^"]+)".*/\1/' <<<"${review_queue}")"
test "$(step "${supervisor_csrf}" smoke-supervisor-bypass RECOMMEND_FINAL_SUBMISSION 2)" = "409"
review_submission() {
  curl --silent --output /dev/null --write-out '%{http_code}' --cookie "${cookie_jar}" \
    --header 'Content-Type: application/json' --header "X-CSRF-Token: ${supervisor_csrf}" \
    --header 'Idempotency-Key: smoke-supervisor-review' \
    --data '{"outcome":"APPROVE","rationale":"The exact submitted evidence supports final submission.","workflow_revision":2}' \
    "${frontend_api}/submission-reviews/${review_case_id}/decisions"
}
test "$(review_submission)" = "201"
test "$(review_submission)" = "200"
curl --fail --silent --show-error --cookie "${cookie_jar}" "${workflow_url}" \
  | grep --quiet '"revision":3,"current_stage":{"code":"FINAL_SUBMISSION"'
rm -f "${cookie_jar}"
test "$("${compose[@]}" exec -T postgres psql -U "${postgres_user}" -d "${POSTGRES_DB:-researchmap}" \
  -tAc "SELECT count(*) FROM work_assignments WHERE research_work_id = '${research_work_id}'")" = "1"

# The requirements' states follow the workflow, with the exact version submitted. The
# researcher records an output, once even when retried.
researcher_csrf="$(csrf_of "$(sign_in_as researcher)")"
deliverables="$(curl --fail --silent --show-error --cookie "${cookie_jar}" \
  "${frontend_api}/research-works/${research_work_id}/submissions")"
grep --quiet '"code":"DRAFT_REPORT","label":"Draft report"},"stage":{"code":"DRAFT_SUBMISSION","name":"Draft submission"},"state":"SUBMITTED"' <<<"${deliverables}"
grep --quiet "\"submitted_version_id\":\"${version_id}\"" <<<"${deliverables}"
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

# Verified work, people and output relationships converge in Neo4j. PostgreSQL exposes
# projection lag, reconciliation is read-only, and a confirmed rebuild reproduces it.
graph_status=""
for _attempt in $(seq 1 30); do
  graph_status="$("${compose[@]}" exec -T api python -m app.research_knowledge.graph_cli status)"
  if grep --quiet "\"research_work_id\": \"${research_work_id}\"" <<<"${graph_status}" \
      && grep --quiet '"status": "SYNCED"' <<<"${graph_status}"; then
    break
  fi
  sleep 2
done
grep --quiet '"lagged": 0' <<<"${graph_status}"
"${compose[@]}" exec -T api python -m app.research_knowledge.graph_cli reconcile \
  | grep --quiet '"status": "in_sync"'
if "${compose[@]}" exec -T api python -m app.research_knowledge.graph_cli rebuild; then
  echo "graph rebuild ran without explicit confirmation" >&2
  exit 1
fi
"${compose[@]}" exec -T api python -m app.research_knowledge.graph_cli \
  rebuild --confirm-derived-rebuild | grep --quiet '"status": "rebuilt"'
"${compose[@]}" exec -T api python -m app.research_knowledge.graph_cli reconcile \
  | grep --quiet '"status": "in_sync"'

# Uploads are PDF only (RM-103): a Word file is refused. ClamAV finds the EICAR test file
# embedded in a PDF: the version stays quarantined and can't be downloaded or viewed. The
# test files are built and sent inside the Compose network, so the host's own antivirus
# never sees them.
"${compose[@]}" exec -T -e WORK_ID="${research_work_id}" api python - <<'PYTHON'
import http.cookiejar, io, json, os, time, urllib.error, urllib.request, uuid, zipfile

from app.integrations.public import EICAR

base = "http://frontend:8080/api/v1"
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))


def call(method, path, body=None, headers=None):
    request = urllib.request.Request(base + path, data=body, method=method, headers=headers or {})
    try:
        with opener.open(request) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


credentials = {"email": "researcher@researchmap.test", "password": "researchmap-demo-only"}
status, me = call("POST", "/auth/sign-in", json.dumps(credentials).encode(),
                  {"Content-Type": "application/json"})
assert status == 200, status
csrf = json.loads(me)["csrf_token"]
status, listing = call("GET", f"/research-works/{os.environ['WORK_ID']}/submissions")
final = next(item for item in json.loads(listing)["items"]
             if item["requirement"]["code"] == "FINAL_REPORT")
def multipart(filename, content_type, content):
    boundary = uuid.uuid4().hex
    return boundary, (
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        f"Content-Type: {content_type}\r\n\r\n"
    ).encode() + content + f"\r\n--{boundary}--\r\n".encode()


def pdf_with_embedded_file(payload):
    page = b"BT /F1 12 Tf 72 720 Td (Smoke) Tj ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R /Names << /EmbeddedFiles << /Names [(eicar.com) 5 0 R]"
        b" >> >> >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 << "
        b"/Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >> >> /Contents 4 0 R >>",
        b"<< /Length %d >>\nstream\n" % len(page) + page + b"\nendstream",
        b"<< /Type /Filespec /F (eicar.com) /EF << /F 6 0 R >> >>",
        b"<< /Type /EmbeddedFile /Length %d >>\nstream\n" % len(payload) + payload
        + b"\nendstream",
    ]
    out = bytearray(b"%PDF-1.7\n")
    offsets = []
    for number, item in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + item + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1, xref)
    return bytes(out)


package = io.BytesIO()
with zipfile.ZipFile(package, "w", zipfile.ZIP_DEFLATED) as docx:
    docx.writestr("[Content_Types].xml",
        '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/'
        'content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-'
        'package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-'
        'officedocument.wordprocessingml.document.main+xml"/></Types>')
    docx.writestr("_rels/.rels",
        '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/'
        '2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/'
        'officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
        '</Relationships>')
    docx.writestr("word/document.xml",
        '<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/'
        'wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Smoke</w:t></w:r></w:p>'
        '</w:body></w:document>')
boundary, body = multipart(
    "final.docx",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    package.getvalue(),
)
status, refused = call("POST", f"/submissions/{final['id']}/versions", body, {
    "Content-Type": f"multipart/form-data; boundary={boundary}",
    "X-CSRF-Token": csrf,
    "Idempotency-Key": "smoke-upload-word",
})
assert status == 415 and json.loads(refused)["error"]["code"] == "pdf_required", (status, refused)
boundary, body = multipart("final.pdf", "application/pdf", pdf_with_embedded_file(EICAR))
status, created = call("POST", f"/submissions/{final['id']}/versions", body, {
    "Content-Type": f"multipart/form-data; boundary={boundary}",
    "X-CSRF-Token": csrf,
    "Idempotency-Key": "smoke-upload-eicar",
})
assert status == 201, (status, created)
version_id = json.loads(created)["id"]
for _ in range(90):
    status, version = call("GET", f"/submission-versions/{version_id}")
    if json.loads(version)["scan_status"] != "PENDING_SCAN":
        break
    time.sleep(2)
assert json.loads(version)["scan_status"] == "INFECTED", version
status, _ = call("GET", f"/submission-versions/{version_id}/file")
assert status == 409, status
status, _ = call("GET", f"/submission-versions/{version_id}/view")
assert status == 409, status
PYTHON
test "$("${compose[@]}" exec -T postgres psql -U "${postgres_user}" -d "${POSTGRES_DB:-researchmap}" \
  -tAc "SELECT string_agg(s.status, ',' ORDER BY v.uploaded_at) FROM submission_versions v
        JOIN submission_version_scans s ON s.submission_version_id = v.id
        JOIN submissions u ON u.id = v.submission_id
        WHERE u.research_work_id = '${research_work_id}'")" = "CLEAN,INFECTED"
test "$("${compose[@]}" exec -T postgres psql -U "${postgres_user}" -d "${POSTGRES_DB:-researchmap}" \
  -tAc "SELECT count(*) FROM submission_bindings WHERE research_work_id = '${research_work_id}'")" = "1"
# Reconciliation finds nothing to remove: every stored file has its record. The report is
# captured first: piping into grep --quiet could end the command early under pipefail.
reconcile_report="$("${compose[@]}" exec -T api python -m app.documents_submissions.reconcile)"
grep --quiet '"removed_paths": \[\]' <<<"${reconcile_report}"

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

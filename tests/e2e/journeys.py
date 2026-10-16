"""The four V1 journeys, run over real HTTP against a seeded stack (RM-093).

Run after ``tests.e2e.seed_institution`` on the same stack:

    RESEARCHMAP_DEMO_PASSWORD=<password> python -m tests.e2e.journeys \\
        --api http://localhost:8000 --report journeys.json

Each run tags what it creates with a fresh identifier, so it can run again on the same
stack. The journeys build on each other: the ResearchWork from the first is corrected and
reviewed in the second, found in the third and published in the fourth.

1. Proposal to ResearchWork: return, revise, resubmit, approve exactly once.
2. Submission, correction and review: corrections create a new version and leave the
   first one unchanged; the Dean's final approval completes the work.
3. Authorized discovery and coverage: the people responsible find and count the work;
   another department, another faculty and the public do not.
4. Governed public publication: approved is public, with its file; rejected and embargoed
   are not; a withdrawal removes the record at once.

Embargo release over time and email-code sign-in are covered by their own tests.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import traceback
import uuid
from collections.abc import Callable
from hashlib import sha256
from typing import Any

from tests.e2e.client import Anonymous, JourneyError, Session, pdf_bytes, wait
from tests.e2e.content import FACULTIES, Person
from tests.e2e.seed_institution import LOCAL_PASSWORD, chosen_password
from tests.e2e.workflow import (
    assign,
    decide_publication,
    move,
    request_publication,
    review,
    submit,
    upload,
)

ICT, BMS = FACULTIES
SE, NS = ICT.departments


def check(condition: bool, message: str) -> None:
    if not condition:
        raise JourneyError(message)


class Journeys:
    def __init__(self, api: str, password: str) -> None:
        self.api = api
        self.password = password
        self.tag = uuid.uuid4().hex[:8]
        self.title = f"Journey {self.tag}: edge caching for campus learning platforms"
        self.public = Anonymous(api)
        self.sessions: dict[tuple[str, str | None], Session] = {}
        self.proposal_id = ""
        self.work_id = ""
        self.final: dict[str, Any] = {}
        self.final_content = b""

    def as_(self, person: Person, role: str | None = None) -> Session:
        key = (person.local, role)
        if key not in self.sessions:
            self.sessions[key] = Session(self.api, person.email, self.password, role)
        return self.sessions[key]

    def document(self, label: str) -> bytes:
        return pdf_bytes(
            [self.title, label, "Demonstration data: a journey test document.", self.tag]
        )

    # 1 -------------------------------------------------------------------------------------

    def proposal_to_research_work(self) -> None:
        owner = self.as_(SE.bsc)
        coordinator = self.as_(SE.coordinator)
        semesters = owner.get("/semesters", selectable="true")["items"]
        semester = next(item["id"] for item in semesters if item.get("default"))
        proposal = owner.post(
            "/proposals",
            {
                "research_type": "BSC_PROJECT",
                "semester_id": semester,
                "title": self.title,
                "abstract": "Learning platforms reload the same course files for every student. "
                "This project caches them at the campus edge and measures the bandwidth saved.",
                "keywords": ["edge caching", "learning platforms", self.tag],
                "methodology_summary": "Replay recorded access logs against three cache policies.",
            },
            201,
        )
        self.proposal_id = proposal["id"]
        # A draft is private to its owner, even within the department.
        check(
            self.as_(SE.masters).status(f"/proposals/{self.proposal_id}") == 404,
            "another researcher opened a draft proposal",
        )
        owner.post(f"/proposals/{self.proposal_id}/submit", {"base_version_number": 1}, 200)
        check(
            self.as_(NS.coordinator).status(f"/proposals/{self.proposal_id}") == 404,
            "another department's coordinator opened the proposal",
        )
        coordinator.post(
            f"/proposal-versions/{proposal['current_revision']['id']}/reviews",
            {
                "decision": "request_revision",
                "rationale": "Name the cache policies you will compare.",
            },
            201,
        )
        revised = owner.post(
            f"/proposals/{self.proposal_id}/versions",
            {
                "base_version_number": 1,
                "title": self.title,
                "abstract": "Learning platforms reload the same course files for every student. "
                "This project compares LRU, LFU and size-aware caching at the campus edge.",
                "keywords": ["edge caching", "learning platforms", self.tag],
                "methodology_summary": "Replay recorded access logs against LRU, LFU and "
                "size-aware policies.",
            },
            201,
        )
        check(revised["current_version_number"] == 2, "the revision did not create version 2")
        # The returned revision stays readable, exactly as it was.
        first = owner.get(f"/proposal-versions/{proposal['current_revision']['id']}")
        check("LRU" not in first["abstract"], "the first revision changed")
        owner.post(f"/proposals/{self.proposal_id}/submit", {"base_version_number": 2}, 200)
        key = uuid.uuid4().hex
        body = {"decision": "approve"}
        version = revised["current_revision"]["id"]
        approved = coordinator.post(f"/proposal-versions/{version}/reviews", body, 201, key=key)
        retried = coordinator.post(f"/proposal-versions/{version}/reviews", body, 200, key=key)
        self.work_id = approved["research_work"]["id"]
        check(
            retried["research_work"]["id"] == self.work_id, "a retry created a second ResearchWork"
        )
        work = owner.get(f"/research-works/{self.work_id}")
        check(work["status"] == "active", f"the new work is {work['status']}, not active")

    # 2 -------------------------------------------------------------------------------------

    def stage(self, session: Session) -> str:
        return str(session.get(f"/research-works/{self.work_id}/workflow")["current_stage"]["code"])

    def submission_correction_review(self) -> None:
        owner = self.as_(SE.bsc)
        supervisor = self.as_(SE.supervisors[0], "supervisor")
        dean = self.as_(ICT.dean, "faculty_administrator")
        assign(self.as_(SE.coordinator), self.work_id, "supervisor", supervisor.user_id)
        move(owner, self.work_id, "START_DRAFT_SUBMISSION")
        first_content = self.document("Draft report")
        first = upload(owner, self.work_id, "draft.pdf", first_content)
        submit(owner, self.work_id, first, "SUBMIT_DRAFT")
        review(
            supervisor,
            self.work_id,
            "REQUEST_CORRECTIONS",
            "Report the cache hit ratio per course.",
        )
        check(
            self.stage(owner) == "CORRECTIONS",
            "corrections were requested but the stage did not change",
        )

        corrected = upload(owner, self.work_id, "corrected.pdf", self.document("Corrected report"))
        check(corrected["id"] != first["id"], "a correction replaced the first version")
        submit(owner, self.work_id, corrected, "SUBMIT_CORRECTIONS")
        # The first submitted version is immutable: same record, same bytes.
        kept = owner.get(f"/submission-versions/{first['id']}")
        check(
            kept["submitted"] and kept["sha256"] == sha256(first_content).hexdigest(),
            "the first version changed",
        )
        stored = owner.get(f"/submission-versions/{first['id']}/file")
        check(sha256(stored).hexdigest() == kept["sha256"], "the first version's file changed")

        review(
            supervisor,
            self.work_id,
            "APPROVE",
            "The corrected report is ready for final submission.",
        )
        self.final_content = self.document("Final report")
        self.final = upload(owner, self.work_id, "final.pdf", self.final_content)
        submit(owner, self.work_id, self.final, "SUBMIT_FINAL_VERSION")
        review(dean, self.work_id, "APPROVE", "The final version meets the faculty's requirements.")
        work = owner.get(f"/research-works/{self.work_id}")
        check(work["status"] == "completed", f"after final approval the work is {work['status']}")
        for outsider in (self.as_(NS.coordinator), self.as_(BMS.dean, "faculty_administrator")):
            check(
                outsider.status(f"/research-works/{self.work_id}") == 404,
                f"{outsider.email} opened a work outside their scope",
            )

    # 3 -------------------------------------------------------------------------------------

    def found(self, session: Session) -> bool:
        page = session.get("/research-search", q=self.tag)
        return any(item["research_work_id"] == self.work_id for item in page["items"])

    def discovery_and_coverage(self) -> None:
        owner = self.as_(SE.bsc)
        wait("the work in search", lambda: self.found(owner), 600)
        for insider in (self.as_(SE.coordinator), self.as_(ICT.dean, "faculty_administrator")):
            check(self.found(insider), f"{insider.email} could not find the work")
        for outsider in (self.as_(NS.coordinator), self.as_(BMS.dean, "faculty_administrator")):
            check(not self.found(outsider), f"{outsider.email} found a work outside their scope")
        check(
            self.public.get("/public/research", q=self.tag)["total"] == 0,
            "the public found an unpublished work",
        )

        department = self.as_(RESEARCH_ADMIN_PERSON).get("/departments", page_size=100)["items"]
        bucket = next(item["id"] for item in department if item["code"] == SE.code)

        def counted(session: Session) -> int:
            reply = session.request(
                "GET",
                "/analytics/coverage/drill-down",
                params={"dimension": "department", "bucket": bucket, "limit": 50},
            )
            if reply.status != 200:
                return reply.status
            items = reply.json()["items"]
            return 200 if any(item["research_work_id"] == self.work_id for item in items) else 0

        check(
            counted(self.as_(ICT.dean, "faculty_administrator")) == 200,
            "the Dean's coverage omits the work",
        )
        check(counted(self.as_(SE.coordinator)) == 200, "the coordinator's coverage omits the work")
        check(
            counted(self.as_(BMS.dean, "faculty_administrator")) == 404,
            "another faculty's Dean saw this department's coverage",
        )
        check(
            owner.status("/analytics/coverage") == 403,
            "a researcher opened the coverage explorer",
        )

    # 4 -------------------------------------------------------------------------------------

    def public_total(self) -> int:
        return int(self.public.get("/public/research", q=self.tag)["total"])

    def governed_publication(self) -> None:
        owner = self.as_(SE.bsc)
        dean = self.as_(ICT.dean, "faculty_administrator")
        other_dean = self.as_(BMS.dean, "faculty_administrator")
        summary = "Caching course files at the campus edge cuts repeated downloads."

        approved = request_publication(
            owner, self.work_id, title=self.title, summary=summary, full_text=self.final
        )
        check(self.public_total() == 0, "a pending request was public")
        check(
            other_dean.status(f"/publication-requests/{approved['id']}") == 404,
            "another faculty's Dean opened the request",
        )
        decided = decide_publication(
            dean, approved["id"], "APPROVED", "Rights and eligibility support release."
        )
        record = decided["publication_record"]
        identifier = record["public_identifier"]
        check(self.public_total() == 1, "the approved record is not in public search")
        page = self.public.get(f"/public/research/{identifier}")
        check(page["title"] == self.title, "the public page shows a different title")
        file = self.public.get(f"/public/research/{identifier}/full-text")
        check(
            sha256(file).hexdigest() == sha256(self.final_content).hexdigest(),
            "the public file differs",
        )

        rejected = request_publication(
            owner,
            self.work_id,
            title=f"{self.title}: slides",
            summary=summary,
            output_type="PRESENTATION",
        )
        decide_publication(dean, rejected["id"], "REJECTED", "Slides are not published separately.")
        embargoed = request_publication(
            owner,
            self.work_id,
            title=f"{self.title}: dataset",
            summary=summary,
            output_type="DATASET",
            embargo_days=90,
        )
        hidden = decide_publication(
            dean, embargoed["id"], "APPROVED", "Approved, embargoed for 90 days."
        )
        check(self.public_total() == 1, "a rejected or embargoed record is public")
        check(
            self.public.status(
                f"/public/research/{hidden['publication_record']['public_identifier']}"
            )
            == 404,
            "an embargoed record's page is public",
        )

        dean.post(
            f"/publication-records/{record['id']}/withdrawals",
            {"rationale": "Withdrawn while the authors correct a figure."},
            201,
        )
        check(self.public_total() == 0, "a withdrawn record is still in public search")
        check(
            self.public.status(f"/public/research/{identifier}") == 404,
            "a withdrawn record's page is public",
        )
        check(
            self.public.status(f"/public/research/{identifier}/full-text") == 404,
            "a withdrawn record's file is public",
        )


RESEARCH_ADMIN_PERSON = Person("research.admin", "")


def run(journeys: Journeys) -> list[dict[str, Any]]:
    steps: list[tuple[str, Callable[[], None]]] = [
        ("proposal_to_research_work", journeys.proposal_to_research_work),
        ("submission_correction_review", journeys.submission_correction_review),
        ("authorized_discovery_and_coverage", journeys.discovery_and_coverage),
        ("governed_public_publication", journeys.governed_publication),
    ]
    results: list[dict[str, Any]] = []
    failed = False
    for name, step in steps:
        if failed:
            results.append(
                {"journey": name, "result": "skipped", "reason": "an earlier journey failed"}
            )
            continue
        started = time.monotonic()
        try:
            step()
        except Exception as error:  # noqa: BLE001 - every failure is reported, then the run fails
            failed = True
            results.append(
                {
                    "journey": name,
                    "result": "failed",
                    "seconds": round(time.monotonic() - started, 1),
                    "error": str(error),
                    "trace": traceback.format_exc(limit=4),
                }
            )
            continue
        results.append(
            {"journey": name, "result": "passed", "seconds": round(time.monotonic() - started, 1)}
        )
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").strip().splitlines()[0])
    parser.add_argument("--api", default="http://localhost:8000")
    parser.add_argument("--report", help="write a JSON summary here")
    arguments = parser.parse_args(argv)
    api = arguments.api.rstrip("/")
    journeys = Journeys(api, chosen_password(api) or LOCAL_PASSWORD)
    results = run(journeys)
    report = {"tag": journeys.tag, "journeys": results}
    if arguments.report:
        with open(arguments.report, "w", encoding="utf-8") as handle:
            json.dump(report, handle, indent=2)
    for result in results:
        line = f"{result['result'].upper():8} {result['journey']}"
        if "seconds" in result:
            line += f" ({result['seconds']} s)"
        print(line)
        if result["result"] == "failed":
            print(f"         {result['error']}", file=sys.stderr)
    return 0 if all(result["result"] == "passed" for result in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())

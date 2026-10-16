"""Seed a clean ResearchMAP stack with the demonstration institution (RM-093).

ICT University's name, with fictional people and research (see ``content.py``). Run it
from the repository root against a freshly migrated Compose stack:

    RESEARCHMAP_DEMO_PASSWORD=<password> python -m tests.e2e.seed_institution \\
        --api http://localhost:8000 --report seed-report.json

It refuses to run when:

- the stack's ``RESEARCHMAP_ENV`` is not ``development`` or ``test``;
- the database already has a system administrator, so it never mixes with real data;
- ``--api`` is not the stack that ``--compose`` checked;
- no password is given for an API that is not on this machine (the built-in password is
  for local use only).

The checks run in the stack ``--compose`` reaches. The first administrator comes from the
supported ``bootstrap-admin`` command there, with a fresh one-time password, and the seed
must sign in with it through ``--api`` before it writes anything: only the database that
was just checked knows that password. Everything else goes through the public API, as the
role a person would use, so every rule applies.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import shlex
import subprocess
import sys
import time
import uuid
from datetime import UTC, date, datetime
from hashlib import sha256
from typing import Any
from urllib.parse import urlsplit

from tests.e2e.client import JourneyError, Session, pdf_bytes, wait
from tests.e2e.content import (
    ADMIN,
    FACULTIES,
    IMPORTS,
    NOTICE,
    RESEARCH_ADMIN,
    RESEARCH_AREAS,
    TECHNOLOGIES,
    WORKS,
    Department,
    Draft,
    Faculty,
    Person,
)
from tests.e2e.workflow import (
    assign,
    classify,
    decide_publication,
    move,
    request_publication,
    review,
    submit,
    upload,
)

LOCAL_PASSWORD = "researchmap-demo-only"
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
STAGES = (
    "Draft proposal",
    "Proposal awaiting the coordinator",
    "Proposal returned for revision",
    "Master's dissertation in examiner review",
    "BSc draft with corrections requested",
    "Completed, published with full text",
    "Completed faculty research, published",
    "Completed, published, then archived",
)
# One extra publication request per department, so every outcome is on show.
SPECIALS = {
    "SE": "embargoed",
    "NS": "rejected",
    "BM": "withdrawn",
    "SD": "pending",
}


class Seed:
    def __init__(self, api: str, password: str) -> None:
        self.api = api
        self.password = password
        self.sessions: dict[tuple[str, str | None], Session] = {}
        self.users: dict[str, str] = {}
        self.faculty_ids: dict[str, str] = {}
        self.department_ids: dict[str, str] = {}
        self.areas: dict[str, str] = {}
        self.technologies: dict[str, str] = {}
        self.semester_id = ""
        self.created: list[dict[str, str]] = []

    def as_(self, person: Person, role: str | None = None) -> Session:
        key = (person.local, role)
        if key not in self.sessions:
            self.sessions[key] = Session(self.api, person.email, self.password, role)
        return self.sessions[key]

    # --- People and organization --------------------------------------------------------

    def person(
        self,
        person: Person,
        grants: list[dict[str, Any]],
        profile: dict[str, Any] | None = None,
    ) -> None:
        admin = self.as_(ADMIN)
        temporary = f"Temporary-{uuid.uuid4().hex[:12]}"
        made = admin.post(
            "/admin/users",
            {"email": person.email, "display_name": person.name, "temporary_password": temporary},
            201,
            what=f"create {person.email}",
        )
        self.users[person.local] = made["id"]
        for grant in grants:
            admin.post(f"/admin/users/{made['id']}/role-assignments", grant, 200, 201)
        if profile is not None:
            admin.put(f"/admin/users/{made['id']}/researcher-profile", profile)
        first = Session(self.api, person.email, temporary)
        first.expect(
            first.write(
                "POST",
                "/auth/password",
                {"current_password": temporary, "new_password": self.password},
            ),
            204,
            what=f"{person.email} sets a password",
        )

    def organization(self) -> None:
        self.person(RESEARCH_ADMIN, [{"role_code": "research_administrator"}])
        registrar = self.as_(RESEARCH_ADMIN)
        self.semester_id = semesters(registrar, date.today())
        for faculty in FACULTIES:
            self.faculty_ids[faculty.code] = registrar.post(
                "/admin/faculties", {"code": faculty.code, "name": faculty.name}, 201
            )["id"]
            for department in faculty.departments:
                self.department_ids[department.code] = registrar.post(
                    "/admin/departments",
                    {
                        "code": department.code,
                        "name": department.name,
                        "faculty_id": self.faculty_ids[faculty.code],
                    },
                    201,
                )["id"]
        for faculty in FACULTIES:
            self.person(
                faculty.dean,
                [
                    {
                        "role_code": "faculty_administrator",
                        "faculty_id": self.faculty_ids[faculty.code],
                    }
                ],
            )
            for department in faculty.departments:
                scope = {"department_id": self.department_ids[department.code]}
                self.person(
                    department.coordinator, [{"role_code": "department_coordinator", **scope}]
                )
                for person, kind in (
                    (department.bsc, "bsc_student"),
                    (department.masters, "masters_student"),
                    (department.faculty, "faculty_researcher"),
                ):
                    self.person(
                        person,
                        [{"role_code": "researcher", **scope}],
                        {**scope, "researcher_type": kind, "profile_visibility": "internal"},
                    )
                for supervisor in department.supervisors:
                    self.person(supervisor, [{"role_code": "supervisor", **scope}])
        for kind, names, target in (
            ("research-areas", RESEARCH_AREAS, self.areas),
            ("technologies", TECHNOLOGIES, self.technologies),
        ):
            for name in names:
                target[name] = registrar.post(f"/admin/taxonomy/{kind}", {"name": name}, 201)["id"]

    # --- Research -------------------------------------------------------------------------

    def proposal(self, owner: Session, research_type: str, draft: Draft) -> dict[str, Any]:
        return owner.post(
            "/proposals",
            {
                "research_type": research_type,
                "semester_id": self.semester_id,
                "title": draft.title,
                "abstract": draft.abstract,
                "keywords": list(draft.keywords),
                "methodology_summary": draft.methodology,
            },
            201,
            what=f"propose {draft.title}",
        )

    def approved(
        self, owner: Session, coordinator: Session, research_type: str, draft: Draft
    ) -> str:
        proposal = self.proposal(owner, research_type, draft)
        owner.post(f"/proposals/{proposal['id']}/submit", {"base_version_number": 1}, 200)
        decided = coordinator.post(
            f"/proposal-versions/{proposal['current_revision']['id']}/reviews",
            {"decision": "approve"},
            201,
        )
        return str(decided["research_work"]["id"])

    def department(self, faculty: Faculty, department: Department) -> None:
        drafts = WORKS[department.code]
        coordinator = self.as_(department.coordinator)
        dean = self.as_(faculty.dean, "faculty_administrator")
        bsc, masters, researcher = (
            self.as_(department.bsc),
            self.as_(department.masters),
            self.as_(department.faculty),
        )
        first, second = (self.as_(person, "supervisor") for person in department.supervisors)
        archivist = self.as_(RESEARCH_ADMIN)

        def note(index: int, draft: Draft, owner: Session) -> None:
            print(f"  {department.code}: {STAGES[index]}: {draft.title}", flush=True)
            self.created.append(
                {
                    "department": department.code,
                    "stage": STAGES[index],
                    "owner": owner.email,
                    "title": draft.title,
                }
            )

        def area(draft: Draft) -> tuple[str, str]:
            return self.areas[draft.area], self.technologies[draft.technology]

        # 0: a draft proposal.
        self.proposal(masters, "MASTERS_THESIS", drafts[0])
        note(0, drafts[0], masters)

        # 1: submitted, awaiting the coordinator.
        submitted = self.proposal(bsc, "BSC_PROJECT", drafts[1])
        bsc.post(f"/proposals/{submitted['id']}/submit", {"base_version_number": 1}, 200)
        note(1, drafts[1], bsc)

        # 2: returned for revision.
        returned = self.proposal(researcher, "FACULTY_RESEARCH", drafts[2])
        researcher.post(f"/proposals/{returned['id']}/submit", {"base_version_number": 1}, 200)
        coordinator.post(
            f"/proposal-versions/{returned['current_revision']['id']}/reviews",
            {
                "decision": "request_revision",
                "rationale": "Narrow the scope and name the data you will analyse.",
            },
            201,
        )
        note(2, drafts[2], researcher)

        # 3: a Master's dissertation in examiner review.
        work = self.approved(masters, coordinator, "MASTERS_THESIS", drafts[3])
        assign(coordinator, work, "supervisor", first.user_id)
        assign(coordinator, work, "examiner", second.user_id)
        move(
            masters, work, "REQUEST_PROGRESS_REVIEW", "Literature review and data collection done."
        )
        move(
            coordinator,
            work,
            "APPROVE_PROGRESSION",
            "Progress is satisfactory; proceed to writing.",
        )
        version = upload(masters, work, "dissertation.pdf", document(drafts[3], "Dissertation"))
        submit(masters, work, version, "SUBMIT_DISSERTATION")
        classify(masters, first, work, *area(drafts[3]))
        note(3, drafts[3], masters)

        # 4: a BSc draft with corrections requested.
        work = self.approved(bsc, coordinator, "BSC_PROJECT", drafts[4])
        assign(coordinator, work, "supervisor", first.user_id)
        move(bsc, work, "START_DRAFT_SUBMISSION")
        submit(
            bsc, work, upload(bsc, work, "draft.pdf", document(drafts[4], "Draft")), "SUBMIT_DRAFT"
        )
        review(first, work, "REQUEST_CORRECTIONS", "Strengthen the evaluation and add references.")
        note(4, drafts[4], bsc)

        # 5 and 7: completed BSc projects, published (7 with metadata only, then archived).
        for index in (5, 7):
            draft = drafts[index]
            work = self.approved(bsc, coordinator, "BSC_PROJECT", draft)
            assign(coordinator, work, "supervisor", first.user_id)
            move(bsc, work, "START_DRAFT_SUBMISSION")
            submit(
                bsc, work, upload(bsc, work, "draft.pdf", document(draft, "Draft")), "SUBMIT_DRAFT"
            )
            review(first, work, "APPROVE", "The draft is ready for final submission.")
            final = upload(bsc, work, "final.pdf", document(draft, "Final report"))
            submit(bsc, work, final, "SUBMIT_FINAL_VERSION")
            review(dean, work, "APPROVE", "The final version meets the faculty's requirements.")
            classify(bsc, first, work, *area(draft))
            request = request_publication(
                bsc,
                work,
                title=draft.title,
                summary=draft.abstract,
                full_text=final if index == 5 else None,
            )
            decide_publication(
                dean, request["id"], "APPROVED", "Rights and eligibility support public release."
            )
            if index == 7:
                move(archivist, work, "ARCHIVE", "Completed work archived for the record.")
            note(index, draft, bsc)

        # 6: completed faculty research, published, with one more request on show.
        draft = drafts[6]
        work = self.approved(researcher, coordinator, "FACULTY_RESEARCH", draft)
        move(researcher, work, "START_OUTPUT_SUBMISSION")
        output = upload(researcher, work, "output.pdf", document(draft, "Research output"))
        submit(researcher, work, output, "SUBMIT_OUTPUT")
        review(dean, work, "APPROVE", "The output meets the faculty's research standards.")
        classify(researcher, None, work, *area(draft))
        request = request_publication(researcher, work, title=draft.title, summary=draft.abstract)
        decide_publication(
            dean, request["id"], "APPROVED", "Rights and eligibility support public release."
        )
        note(6, draft, researcher)
        self.special(SPECIALS[department.code], researcher, dean, work, draft)

    def special(self, kind: str, owner: Session, dean: Session, work: str, draft: Draft) -> None:
        title = f"{draft.title}: dataset"
        summary = f"The dataset behind {draft.title.lower()}."
        if kind == "embargoed":
            request = request_publication(
                owner, work, title=title, summary=summary, output_type="DATASET", embargo_days=180
            )
            decide_publication(
                dean, request["id"], "APPROVED", "Approved, embargoed until the article appears."
            )
        elif kind == "rejected":
            request = request_publication(
                owner, work, title=title, summary=summary, output_type="DATASET"
            )
            decide_publication(
                dean,
                request["id"],
                "REJECTED",
                "The rights statement does not cover third-party data.",
            )
        elif kind == "withdrawn":
            request = request_publication(
                owner, work, title=title, summary=summary, output_type="DATASET"
            )
            decided = decide_publication(
                dean, request["id"], "APPROVED", "Rights and eligibility support public release."
            )
            record = decided["publication_record"]["id"]
            dean.post(
                f"/publication-records/{record}/withdrawals",
                {"rationale": "Withdrawn at the authors' request while errors are corrected."},
                201,
            )
        else:
            request_publication(owner, work, title=title, summary=summary, output_type="DATASET")
        print(f"    extra request: {kind}: {title}", flush=True)

    def imports(self) -> None:
        registrar = self.as_(RESEARCH_ADMIN)
        departments = {
            department.code: department
            for faculty in FACULTIES
            for department in faculty.departments
        }
        for code, drafts in IMPORTS.items():
            department = departments[code]
            contents: dict[str, bytes] = {}
            records = []
            for index, draft in enumerate(drafts, start=1):
                source = f"{code}-ARCHIVE-{index:02d}"
                content = document(draft, f"Historical record {source}")
                contents[source] = content
                lead = (department.bsc, department.masters, department.faculty)[index - 1]
                supervisor = department.supervisors[index % 2]
                records.append(
                    {
                        "source_id": source,
                        "research_type": "MASTERS_THESIS" if index == 2 else "BSC_PROJECT",
                        "title": draft.title,
                        "abstract": draft.abstract,
                        "keywords": list(draft.keywords),
                        "academic_year": "2023/2024",
                        "status": "archived" if index % 2 else "completed",
                        "lead": {"name": lead.name, "email": lead.email},
                        "co_researchers": [],
                        "supervisor": {"name": supervisor.name, "email": supervisor.email},
                        "research_areas": [draft.area],
                        "document": {
                            "filename": f"{source}.pdf",
                            "sha256": sha256(content).hexdigest(),
                        },
                    }
                )
            label = f"{department.name} archive 2023/24"
            batch = registrar.post(
                "/import-batches",
                {
                    "department_id": self.department_ids[code],
                    "label": label,
                    "manifest": {"schema": "researchmap-import-v1", "records": records},
                },
                201,
            )
            for record in batch["records"]:
                registrar.upload(
                    f"/import-records/{record['id']}/file",
                    f"{record['source_id']}.pdf",
                    contents[record["source_id"]],
                    200,
                )

            def valid(batch_id: str = batch["id"]) -> Any:
                result = registrar.post(f"/import-batches/{batch_id}/validation", None, 200)
                return (
                    result if {item["status"] for item in result["records"]} == {"VALID"} else None
                )

            wait(f"a valid import batch for {code}", valid, 600)
            self.as_(department.coordinator).post(
                f"/import-batches/{batch['id']}/decisions",
                {
                    "outcome": "APPROVED",
                    "rationale": "Records reconciled against the department archive.",
                },
                201,
            )
            registrar.post(f"/import-batches/{batch['id']}/commit", None, 200, 201)
            for draft in drafts:
                self.created.append(
                    {
                        "department": code,
                        "stage": f"Imported ({label})",
                        "owner": "",
                        "title": draft.title,
                    }
                )
            print(f"  {code}: imported {len(drafts)} past works", flush=True)


def document(draft: Draft, label: str) -> bytes:
    """A deterministic PDF: the same draft and label always give the same bytes."""
    return pdf_bytes(
        [
            draft.title,
            label,
            NOTICE,
            "",
            "Abstract",
            draft.abstract,
            "",
            "Keywords",
            ", ".join(draft.keywords),
            "",
            "Methodology",
            draft.methodology,
        ]
    )


def semesters(registrar: Session, today: date) -> str:
    """The academic year containing today and the next one, September to August, with
    their three semesters. Returns the semester containing today."""
    first = today.year if today.month >= 9 else today.year - 1
    current = ""
    for start in (first, first + 1):
        code = f"{start}-{(start + 1) % 100:02d}"
        period = registrar.post(
            "/admin/academic-periods",
            {
                "code": code,
                "name": f"Academic year {start}/{(start + 1) % 100:02d}",
                "starts_on": f"{start}-09-01",
                "ends_on": f"{start + 1}-08-31",
            },
            201,
        )
        for term, starts_on, ends_on in (
            ("FALL", date(start, 9, 1), date(start, 12, 31)),
            ("SPRING", date(start + 1, 1, 1), date(start + 1, 5, 31)),
            ("SUMMER", date(start + 1, 6, 1), date(start + 1, 8, 31)),
        ):
            made = registrar.post(
                "/admin/semesters",
                {
                    "academic_period_id": period["id"],
                    "term": term,
                    "starts_on": starts_on.isoformat(),
                    "ends_on": ends_on.isoformat(),
                },
                201,
            )
            if starts_on <= today <= ends_on:
                current = made["id"]
    return current


def compose(
    command: str, *arguments: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [*shlex.split(command), *arguments],
        capture_output=True,
        text=True,
        env={**os.environ, **(env or {})},
        check=False,
    )


def guard_and_bootstrap(command: str) -> str:
    """Check the stack Compose reaches, then create its administrator with a fresh
    one-time password. Returns that password, which only this stack's database knows."""
    one_time = secrets.token_urlsafe(32)
    refused = compose(
        command,
        "exec",
        "-T",
        "api",
        "python",
        "-c",
        "import os, sys\n"
        "from app.system.devtools import GuardRefused, ensure_non_production\n"
        "try:\n    ensure_non_production(os.environ, 'demonstration seed')\n"
        "except GuardRefused as error:\n    sys.exit(str(error))\n",
    )
    if refused.returncode != 0:
        raise SystemExit(f"Refused: {refused.stderr.strip() or refused.stdout.strip()}")
    bootstrap = compose(
        command,
        "exec",
        "-T",
        "-e",
        "RESEARCHMAP_BOOTSTRAP_PASSWORD",
        "api",
        "python",
        "-m",
        "app.identity.cli",
        "bootstrap-admin",
        "--email",
        ADMIN.email,
        "--display-name",
        ADMIN.name,
        env={"RESEARCHMAP_BOOTSTRAP_PASSWORD": one_time},
    )
    if bootstrap.returncode != 0:
        raise SystemExit(
            "Refused: this stack already has an administrator, so it is not empty. "
            "Seed only a fresh stack. " + (bootstrap.stderr.strip() or bootstrap.stdout.strip())
        )
    return one_time


def bind_to_target(api: str, one_time: str, password: str) -> None:
    """Prove that ``--api`` serves the stack the guard checked, before any write.

    Only the database where the administrator was just created accepts the one-time
    password. Any other target, such as a remote URL or a port-forward while Compose
    reaches a local stack, refuses the sign-in, so the seed stops having written nothing
    through the API. Then the administrator takes the demonstration password."""
    try:
        admin = Session(api, ADMIN.email, one_time)
    except JourneyError as error:
        raise SystemExit(
            f"Refused: the API at {api} is not the stack that --compose checked: the "
            "administrator just created there cannot sign in through it. Nothing was written "
            "through the API. The checked stack now has an administrator with an unknown "
            "password; reset it before seeding again."
        ) from error
    admin.expect(
        admin.write(
            "POST", "/auth/password", {"current_password": one_time, "new_password": password}
        ),
        204,
        what="the administrator sets the demonstration password",
    )


def chosen_password(api: str) -> str:
    password = os.environ.get("RESEARCHMAP_DEMO_PASSWORD", "")
    if password:
        return password
    if (urlsplit(api).hostname or "") not in LOCAL_HOSTS:
        raise SystemExit(
            "Refused: set RESEARCHMAP_DEMO_PASSWORD. The built-in password is for a stack "
            "on this machine only."
        )
    return LOCAL_PASSWORD


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").strip().splitlines()[0])
    parser.add_argument("--api", default="http://localhost:8000")
    parser.add_argument("--compose", default="docker compose", help="how to run Docker Compose")
    parser.add_argument("--report", help="write a JSON summary here")
    arguments = parser.parse_args(argv)
    api = arguments.api.rstrip("/")
    password = chosen_password(api)
    started = time.monotonic()
    bind_to_target(api, guard_and_bootstrap(arguments.compose), password)
    seed = Seed(api, password)
    try:
        print("People, organization, semesters and terms…", flush=True)
        seed.organization()
        for faculty in FACULTIES:
            for department in faculty.departments:
                seed.department(faculty, department)
        print("Historical imports…", flush=True)
        seed.imports()
    except JourneyError as error:
        print(f"Seeding failed: {error}", file=sys.stderr)
        return 1
    accounts = [ADMIN, RESEARCH_ADMIN] + [
        person
        for faculty in FACULTIES
        for person in (
            faculty.dean,
            *(
                member
                for department in faculty.departments
                for member in (
                    department.coordinator,
                    department.bsc,
                    department.masters,
                    department.faculty,
                    *department.supervisors,
                )
            ),
        )
    ]
    summary = {
        "seeded_at": datetime.now(UTC).isoformat(),
        "seconds": round(time.monotonic() - started, 1),
        "accounts": [{"email": person.email, "name": person.name} for person in accounts],
        "works": seed.created,
    }
    if arguments.report:
        with open(arguments.report, "w", encoding="utf-8") as handle:
            json.dump(summary, handle, indent=2)
    print(
        f"\nSeeded {len(seed.created)} works and {len(accounts)} accounts "
        f"in {summary['seconds']} s."
    )
    print("Every account uses the password you set (or the local demonstration password).")
    for person in accounts:
        print(f"  {person.email:36} {person.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

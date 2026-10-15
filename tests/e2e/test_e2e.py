"""Fast checks of the demonstration seed and the journeys, with no stack (RM-093)."""

from __future__ import annotations

import os
import unittest
from datetime import date
from typing import Any
from unittest import mock

from tests.e2e import journeys, seed_institution
from tests.e2e.client import pdf_bytes
from tests.e2e.content import (
    ADMIN,
    DOMAIN,
    FACULTIES,
    IMPORTS,
    RESEARCH_ADMIN,
    RESEARCH_AREAS,
    TECHNOLOGIES,
    WORKS,
)


def people() -> list[Any]:
    found = [ADMIN, RESEARCH_ADMIN]
    for faculty in FACULTIES:
        found.append(faculty.dean)
        for department in faculty.departments:
            found += [
                department.coordinator,
                department.bsc,
                department.masters,
                department.faculty,
                *department.supervisors,
            ]
    return found


class ContentTests(unittest.TestCase):
    def test_every_address_is_reserved_and_unique(self) -> None:
        emails = [person.email for person in people()]
        self.assertEqual(DOMAIN, "ictuniversity.test")
        self.assertTrue(all(email.endswith("@ictuniversity.test") for email in emails))
        self.assertEqual(len(emails), len(set(emails)))
        self.assertEqual(len(emails), 28)

    def test_the_two_faculties_are_ict_and_bms(self) -> None:
        self.assertEqual([faculty.name for faculty in FACULTIES][0], "Faculty of ICT")
        self.assertTrue(FACULTIES[1].name.startswith("Faculty of BMS"))

    def test_every_draft_fits_the_api_and_names_known_terms(self) -> None:
        drafts = [draft for items in (*WORKS.values(), *IMPORTS.values()) for draft in items]
        titles = [draft.title for draft in drafts]
        self.assertEqual(len(titles), len(set(titles)))
        for draft in drafts:
            self.assertLessEqual(len(draft.title), 300, draft.title)
            self.assertLessEqual(len(draft.keywords), 10, draft.title)
            self.assertTrue(all(0 < len(keyword) <= 50 for keyword in draft.keywords), draft.title)
            self.assertIn(draft.area, RESEARCH_AREAS, draft.title)
            self.assertIn(draft.technology, TECHNOLOGIES, draft.title)
        for name in (*RESEARCH_AREAS, *TECHNOLOGIES):
            self.assertTrue(2 <= len(name) <= 160, name)

    def test_every_department_has_one_work_per_stage_and_one_extra_request(self) -> None:
        codes = [department.code for faculty in FACULTIES for department in faculty.departments]
        self.assertEqual(sorted(WORKS), sorted(codes))
        self.assertTrue(all(len(WORKS[code]) == len(seed_institution.STAGES) for code in codes))
        self.assertEqual(sorted(seed_institution.SPECIALS), sorted(codes))
        self.assertTrue(set(IMPORTS) <= set(codes))


class SeedTests(unittest.TestCase):
    def test_the_built_in_password_is_only_for_this_machine(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(
                seed_institution.chosen_password("http://localhost:8000"), "researchmap-demo-only"
            )
            with self.assertRaises(SystemExit):
                seed_institution.chosen_password("https://demo.example.org")
        with mock.patch.dict(os.environ, {"RESEARCHMAP_DEMO_PASSWORD": "a-chosen-password"}):
            self.assertEqual(
                seed_institution.chosen_password("https://demo.example.org"), "a-chosen-password"
            )

    def test_documents_are_deterministic_pdfs(self) -> None:
        draft = WORKS["SE"][0]
        first = seed_institution.document(draft, "Draft")
        self.assertTrue(first.startswith(b"%PDF-1.7"))
        self.assertEqual(first, seed_institution.document(draft, "Draft"))
        self.assertNotEqual(first, seed_institution.document(draft, "Final"))
        self.assertTrue(pdf_bytes(["é", "x" * 300]).endswith(b"%%EOF\n"))

    def test_semesters_cover_this_year_and_next_and_pick_today(self) -> None:
        class Registrar:
            def __init__(self) -> None:
                self.posts: list[tuple[str, dict[str, Any]]] = []

            def post(self, path: str, body: dict[str, Any], *_: int) -> dict[str, str]:
                self.posts.append((path, body))
                return {"id": f"{body.get('code') or body['term']}-{body['starts_on']}"}

        for today, expected in (
            (date(2026, 10, 16), "FALL-2026-09-01"),
            (date(2027, 3, 2), "SPRING-2027-01-01"),
            (date(2027, 7, 31), "SUMMER-2027-06-01"),
        ):
            registrar = Registrar()
            self.assertEqual(seed_institution.semesters(registrar, today), expected)  # type: ignore[arg-type]
            periods = [
                body["code"] for path, body in registrar.posts if path == "/admin/academic-periods"
            ]
            self.assertEqual(periods, ["2026-27", "2027-28"])
            self.assertEqual(sum(path == "/admin/semesters" for path, _ in registrar.posts), 6)


class JourneyRunTests(unittest.TestCase):
    def test_a_failure_skips_the_journeys_that_depend_on_it(self) -> None:
        calls: list[str] = []

        class Fake:
            def proposal_to_research_work(self) -> None:
                calls.append("first")

            def submission_correction_review(self) -> None:
                raise journeys.JourneyError("the work did not complete")

            def discovery_and_coverage(self) -> None:
                calls.append("third")

            def governed_publication(self) -> None:
                calls.append("fourth")

        results = journeys.run(Fake())  # type: ignore[arg-type]
        self.assertEqual(calls, ["first"])
        self.assertEqual(
            [result["result"] for result in results], ["passed", "failed", "skipped", "skipped"]
        )
        self.assertEqual(results[1]["error"], "the work did not complete")


if __name__ == "__main__":
    unittest.main()

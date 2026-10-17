"""Which API operations a connected agent may use, and how (RM-098, ADR-016).

Every operation of the REST API is classified here, and a test fails when one is not, so
an endpoint added later can't become an agent tool by accident:

- READ: anything the user's role can see in the UI.
- WRITE: work that isn't a decision; it runs at once.
- CONFIRM: an academic, publication or authorization decision. The agent only prepares
  it; it runs when the user confirms that exact action in ResearchMAP.
- WORKFLOW: a workflow step. For a researcher it is their own step (WRITE); for any other
  role it is a decision (CONFIRM). The workflow itself lets only the stage's responsible
  role act.
- NEVER: credentials, sessions, role switching and agent access itself.

Tools run through the REST API as the user, so their inputs and results are the API's.
"""

from dataclasses import dataclass
from enum import StrEnum


class Kind(StrEnum):
    READ = "read"
    WRITE = "write"
    CONFIRM = "confirm"
    WORKFLOW = "workflow"
    NEVER = "never"


@dataclass(frozen=True, slots=True)
class Operation:
    name: str
    method: str
    path: str
    kind: Kind
    description: str
    # The request is a file upload (multipart `file`); the tool takes base64 content.
    upload: bool = False
    # The response is a file; the tool returns it as base64, within the size limit.
    binary: bool = False


_API = "/api/v1"


def _op(
    name: str,
    method: str,
    path: str,
    kind: Kind,
    description: str,
    *,
    upload: bool = False,
    binary: bool = False,
) -> Operation:
    return Operation(name, method, _API + path, kind, description, upload, binary)


R, W, C, F = Kind.READ, Kind.WRITE, Kind.CONFIRM, Kind.WORKFLOW

OPERATIONS: tuple[Operation, ...] = (
    # Who you are and what you can see
    _op("get_me", "GET", "/me", R, "Your account, your roles and the role this agent acts in."),
    _op("get_user_profile", "GET", "/users/{user_id}", R, "A person's profile, within your scope."),
    _op("list_notifications", "GET", "/notifications", R, "Your notifications, newest first."),
    _op(
        "mark_notification_read",
        "POST",
        "/notifications/{notification_id}/read",
        W,
        "Mark one notification as read.",
    ),
    _op(
        "mark_all_notifications_read",
        "POST",
        "/notifications/read-all",
        W,
        "Mark all your notifications as read.",
    ),
    _op(
        "get_notification_preferences",
        "GET",
        "/notification-preferences",
        R,
        "Your notification preferences.",
    ),
    _op(
        "update_notification_preferences",
        "PATCH",
        "/notification-preferences",
        W,
        "Change your notification preferences.",
    ),
    # Organization and reference data
    _op("list_faculties", "GET", "/faculties", R, "Faculties."),
    _op("list_departments", "GET", "/departments", R, "Departments."),
    _op("list_academic_periods", "GET", "/academic-periods", R, "Academic periods."),
    _op("list_semesters", "GET", "/semesters", R, "Semesters of the academic years."),
    _op("create_faculty", "POST", "/admin/faculties", W, "Create a faculty."),
    _op(
        "update_faculty",
        "PATCH",
        "/admin/faculties/{faculty_id}",
        W,
        "Rename, deactivate or reactivate a faculty.",
    ),
    _op("create_department", "POST", "/admin/departments", W, "Create a department."),
    _op(
        "update_department",
        "PATCH",
        "/admin/departments/{department_id}",
        W,
        "Rename, deactivate or reactivate a department.",
    ),
    _op(
        "create_academic_period", "POST", "/admin/academic-periods", W, "Create an academic period."
    ),
    _op(
        "update_academic_period",
        "PATCH",
        "/admin/academic-periods/{period_id}",
        W,
        "Rename, deactivate or reactivate an academic period.",
    ),
    _op("create_semester", "POST", "/admin/semesters", W, "Add a semester to an academic year."),
    _op(
        "update_semester",
        "PATCH",
        "/admin/semesters/{semester_id}",
        W,
        "Change a semester's dates, or deactivate or reactivate it.",
    ),
    _op(
        "list_taxonomy_terms",
        "GET",
        "/admin/taxonomy/{kind}",
        R,
        "Research areas or technologies, with how many works use each.",
    ),
    _op(
        "create_taxonomy_term",
        "POST",
        "/admin/taxonomy/{kind}",
        W,
        "Add a research area or technology.",
    ),
    _op(
        "update_taxonomy_term",
        "PATCH",
        "/admin/taxonomy/{kind}/{term_id}",
        W,
        "Rename, deactivate or reactivate a research area or technology.",
    ),
    # Account administration: decisions about people's access
    _op("list_users", "GET", "/admin/users", R, "User accounts and their roles."),
    _op("create_user", "POST", "/admin/users", C, "Prepare creating a user account."),
    _op(
        "update_user",
        "PATCH",
        "/admin/users/{user_id}",
        C,
        "Prepare changing a user account (name or status).",
    ),
    _op(
        "reset_user_password",
        "POST",
        "/admin/users/{user_id}/password",
        C,
        "Prepare a temporary password for a user.",
    ),
    _op(
        "unlock_user",
        "POST",
        "/admin/users/{user_id}/unlock",
        C,
        "Prepare unlocking a user account.",
    ),
    _op(
        "set_researcher_profile",
        "PUT",
        "/admin/users/{user_id}/researcher-profile",
        C,
        "Prepare setting a user's researcher profile.",
    ),
    _op(
        "grant_role",
        "POST",
        "/admin/users/{user_id}/role-assignments",
        C,
        "Prepare granting a role to a user.",
    ),
    _op(
        "revoke_role",
        "DELETE",
        "/admin/users/{user_id}/role-assignments/{assignment_id}",
        C,
        "Prepare revoking a user's role.",
    ),
    _op(
        "search_audit_records",
        "GET",
        "/audit-records",
        R,
        "Audit records for your administrator role (RM-102).",
    ),
    # Proposals
    _op("list_proposals", "GET", "/proposals", R, "Proposals your role can see."),
    _op(
        "get_proposal",
        "GET",
        "/proposals/{proposal_id}",
        R,
        "A proposal with its current revision.",
    ),
    _op("create_proposal", "POST", "/proposals", W, "Create a draft proposal."),
    _op(
        "change_proposal_semester",
        "PUT",
        "/proposals/{proposal_id}/semester",
        W,
        "Move a draft or returned proposal to another semester.",
    ),
    _op(
        "revise_proposal",
        "POST",
        "/proposals/{proposal_id}/versions",
        W,
        "Save a new revision of your draft proposal.",
    ),
    _op(
        "submit_proposal",
        "POST",
        "/proposals/{proposal_id}/submit",
        W,
        "Submit your proposal for the coordinator's decision.",
    ),
    _op(
        "get_proposal_version",
        "GET",
        "/proposal-versions/{version_id}",
        R,
        "One proposal revision.",
    ),
    _op(
        "list_proposal_decisions",
        "GET",
        "/proposals/{proposal_id}/decisions",
        R,
        "Decisions recorded on a proposal.",
    ),
    _op(
        "decide_proposal",
        "POST",
        "/proposal-versions/{version_id}/reviews",
        C,
        "Prepare a decision on a submitted proposal revision.",
    ),
    _op(
        "run_related_work_check",
        "POST",
        "/proposal-versions/{version_id}/analyses",
        W,
        "Run the related-work check on a proposal revision.",
    ),
    _op(
        "get_related_work_check",
        "GET",
        "/proposal-versions/{version_id}/analysis",
        R,
        "The related-work check of a proposal revision.",
    ),
    _op(
        "list_proposal_analyses",
        "GET",
        "/proposal-analyses",
        R,
        "Related-work checks your role can see.",
    ),
    _op(
        "find_published_literature",
        "POST",
        "/proposal-versions/{version_id}/literature-searches",
        W,
        "Search OpenAlex for published literature on your proposal revision's title and keywords.",
    ),
    _op(
        "get_published_literature",
        "GET",
        "/proposals/{proposal_id}/literature",
        R,
        "Your latest published-literature search of a proposal.",
    ),
    # Research works, workflow and teams
    _op("list_research_works", "GET", "/research-works", R, "Research works your role can see."),
    _op(
        "get_research_works_summary",
        "GET",
        "/research-works/summary",
        R,
        "Counts of research works for your role.",
    ),
    _op("get_research_work", "GET", "/research-works/{research_work_id}", R, "One research work."),
    _op(
        "get_workflow",
        "GET",
        "/research-works/{research_work_id}/workflow",
        R,
        "A work's stage, history and the next steps available to you.",
    ),
    _op(
        "take_workflow_step",
        "POST",
        "/research-works/{research_work_id}/transitions",
        F,
        "Take an available workflow step. For staff roles this is a decision: it is prepared "
        "and runs when the user confirms it.",
    ),
    _op(
        "get_team",
        "GET",
        "/research-works/{research_work_id}/team",
        R,
        "A work's researchers, supervisors and examiners.",
    ),
    _op(
        "list_participants",
        "GET",
        "/research-works/{research_work_id}/participants",
        R,
        "A work's co-researchers.",
    ),
    _op(
        "add_participant",
        "POST",
        "/research-works/{research_work_id}/participants",
        C,
        "Prepare adding a co-researcher.",
    ),
    _op(
        "end_participation",
        "POST",
        "/research-works/{research_work_id}/participants/{participant_id}/end",
        C,
        "Prepare ending a co-researcher's participation.",
    ),
    _op(
        "list_assignments",
        "GET",
        "/research-works/{research_work_id}/assignments",
        R,
        "A work's supervisor and examiner assignments.",
    ),
    _op(
        "assign_supervisor_or_examiner",
        "POST",
        "/research-works/{research_work_id}/assignments",
        C,
        "Prepare assigning a supervisor or examiner.",
    ),
    _op(
        "end_assignment",
        "POST",
        "/research-works/{research_work_id}/assignments/{assignment_id}/end",
        C,
        "Prepare ending a supervisor or examiner assignment.",
    ),
    _op(
        "list_assignment_candidates",
        "GET",
        "/research-works/{research_work_id}/candidates",
        R,
        "People who could be assigned to a work.",
    ),
    # Classification
    _op(
        "list_classifications",
        "GET",
        "/research-works/{research_work_id}/classifications",
        R,
        "A work's research areas and technologies, decided or not.",
    ),
    _op(
        "propose_classification",
        "POST",
        "/research-works/{research_work_id}/classifications",
        W,
        "Propose a research area or technology for your work.",
    ),
    _op(
        "withdraw_classification",
        "DELETE",
        "/research-works/{research_work_id}/classifications/{kind}/{entry_id}",
        W,
        "Withdraw a research area proposal nobody has decided yet.",
    ),
    _op(
        "decide_classification",
        "POST",
        "/research-works/{research_work_id}/classifications/{kind}/{entry_id}/decision",
        C,
        "Prepare verifying or rejecting a research area (the work's supervisor).",
    ),
    # Submissions and documents
    _op(
        "list_submissions",
        "GET",
        "/research-works/{research_work_id}/submissions",
        R,
        "A work's deliverables and their versions.",
    ),
    _op("get_submission", "GET", "/submissions/{submission_id}", R, "One deliverable."),
    _op(
        "upload_submission_version",
        "POST",
        "/submissions/{submission_id}/versions",
        W,
        "Upload a new version of a deliverable (PDF or Word), as base64.",
        upload=True,
    ),
    _op(
        "submit_deliverable",
        "POST",
        "/submissions/{submission_id}/submit",
        W,
        "Submit a clean version of a deliverable.",
    ),
    _op(
        "get_submission_version",
        "GET",
        "/submission-versions/{version_id}",
        R,
        "One uploaded version and its scan state.",
    ),
    _op(
        "download_submission_file",
        "GET",
        "/submission-versions/{version_id}/file",
        R,
        "Download a clean version's file, as base64.",
        binary=True,
    ),
    _op(
        "get_version_processing",
        "GET",
        "/submission-versions/{version_id}/processing",
        R,
        "Text extraction of a version.",
    ),
    _op(
        "get_processing_artifacts",
        "GET",
        "/processing-runs/{run_id}/artifacts",
        R,
        "What a text extraction produced.",
    ),
    _op(
        "retry_processing_run",
        "POST",
        "/processing-runs/{run_id}/retries",
        W,
        "Retry a failed text extraction.",
    ),
    _op(
        "get_work_metadata",
        "GET",
        "/research-works/{research_work_id}/metadata",
        R,
        "Validated metadata and the suggestions waiting for validation.",
    ),
    _op(
        "decide_metadata_candidate",
        "POST",
        "/metadata-candidates/{candidate_id}/decisions",
        C,
        "Prepare accepting, correcting or rejecting a metadata suggestion.",
    ),
    _op(
        "list_research_outputs",
        "GET",
        "/research-works/{research_work_id}/outputs",
        R,
        "A work's outputs.",
    ),
    _op(
        "add_research_output",
        "POST",
        "/research-works/{research_work_id}/outputs",
        W,
        "Record an output of your work.",
    ),
    _op("get_research_output", "GET", "/research-outputs/{output_id}", R, "One output."),
    # Evidence: compliance, similarity and AI assistance
    _op(
        "run_compliance_check",
        "POST",
        "/submission-versions/{version_id}/compliance-checks",
        W,
        "Run the compliance check on a version.",
    ),
    _op(
        "list_compliance_reports",
        "GET",
        "/submission-versions/{version_id}/compliance-reports",
        R,
        "Compliance reports of a version.",
    ),
    _op("get_compliance_run", "GET", "/compliance-runs/{run_id}", R, "One compliance run."),
    _op(
        "retry_compliance_run",
        "POST",
        "/compliance-runs/{run_id}/retries",
        W,
        "Retry a compliance run that couldn't finish.",
    ),
    _op(
        "run_similarity_check",
        "POST",
        "/submission-versions/{version_id}/similarity-runs",
        W,
        "Run the internal similarity check on a version.",
    ),
    _op(
        "list_similarity_reports",
        "GET",
        "/submission-versions/{version_id}/similarity-reports",
        R,
        "Similarity reports of a version.",
    ),
    _op(
        "get_ai_assistance_status",
        "GET",
        "/ai-assistance/status",
        R,
        "Whether ResearchMAP's own AI assistance is on.",
    ),
    _op(
        "request_version_assistance",
        "POST",
        "/submission-versions/{version_id}/ai-assistance",
        W,
        "Ask ResearchMAP's AI assistance about a version.",
    ),
    _op(
        "list_version_assistance",
        "GET",
        "/submission-versions/{version_id}/ai-assistance",
        R,
        "AI assistance reports on a version.",
    ),
    _op(
        "request_related_work_explanation",
        "POST",
        "/research-works/{work_id}/ai-assistance/related-work",
        W,
        "Ask ResearchMAP's AI assistance to explain how two works relate.",
    ),
    _op(
        "list_related_work_explanations",
        "GET",
        "/research-works/{work_id}/ai-assistance/related-work",
        R,
        "Your related-work explanations for a work.",
    ),
    # Reviews
    _op("list_review_cases", "GET", "/submission-reviews", R, "Review cases assigned to you."),
    _op(
        "get_review_case",
        "GET",
        "/submission-reviews/{case_id}",
        R,
        "One review case with its evidence.",
    ),
    _op(
        "decide_review_case",
        "POST",
        "/submission-reviews/{case_id}/decisions",
        C,
        "Prepare a review decision.",
    ),
    # Discovery and coverage
    _op(
        "search_research",
        "GET",
        "/research-search",
        R,
        "Search the research your role can see, by words and meaning.",
    ),
    _op(
        "list_related_work",
        "GET",
        "/research-works/{work_id}/related",
        R,
        "Works related to a work.",
    ),
    _op(
        "get_lineage", "GET", "/research-works/{work_id}/lineage", R, "Verified lineage of a work."
    ),
    _op(
        "explore_research_area",
        "GET",
        "/graph/research-areas/{area_id}",
        R,
        "Works in a research area.",
    ),
    _op("get_coverage", "GET", "/analytics/coverage", R, "Research coverage by a dimension."),
    _op(
        "get_coverage_drill_down",
        "GET",
        "/analytics/coverage/drill-down",
        R,
        "The works behind a coverage count.",
    ),
    # Publication
    _op(
        "get_publication_options",
        "GET",
        "/research-outputs/{output_id}/publication-options",
        R,
        "What may be published from an output.",
    ),
    _op(
        "request_publication",
        "POST",
        "/research-outputs/{output_id}/publication-requests",
        W,
        "Request publication of your output.",
    ),
    _op(
        "list_output_publication_requests",
        "GET",
        "/research-outputs/{output_id}/publication-requests",
        R,
        "Publication requests of an output.",
    ),
    _op(
        "list_publication_requests",
        "GET",
        "/publication-requests",
        R,
        "Publication requests your role can see.",
    ),
    _op(
        "get_publication_request",
        "GET",
        "/publication-requests/{request_id}",
        R,
        "One publication request.",
    ),
    _op(
        "decide_publication_request",
        "POST",
        "/publication-requests/{request_id}/decisions",
        C,
        "Prepare a publication decision.",
    ),
    _op(
        "withdraw_publication",
        "POST",
        "/publication-records/{record_id}/withdrawals",
        C,
        "Prepare withdrawing a published record.",
    ),
    _op(
        "list_my_thesis_questions",
        "GET",
        "/submission-reviews/{case_id}/questions",
        R,
        "Your own questions about a review case's thesis, with their cited answers.",
    ),
    _op(
        "get_user_guide",
        "GET",
        "/guide",
        R,
        "The ResearchMAP user guide: how each role does its work, section by section.",
    ),
    _op("search_public_research", "GET", "/public/research", R, "Search approved public research."),
    _op("get_public_record", "GET", "/public/research/{identifier}", R, "One public record."),
    _op(
        "download_public_full_text",
        "GET",
        "/public/research/{identifier}/full-text",
        R,
        "Download a public record's approved file, as base64.",
        binary=True,
    ),
    _op(
        "list_public_research_areas",
        "GET",
        "/public/research-areas",
        R,
        "Public research areas with counts.",
    ),
    _op(
        "list_public_faculty_counts",
        "GET",
        "/public/faculties",
        R,
        "Public records by faculty and department.",
    ),
    # Collaboration and recognition
    _op(
        "list_collaboration_requests",
        "GET",
        "/collaboration-requests",
        R,
        "Collaboration requests you sent or received.",
    ),
    _op(
        "get_collaboration_request",
        "GET",
        "/collaboration-requests/{request_id}",
        R,
        "One collaboration request.",
    ),
    _op(
        "list_collaboration_eligible_works",
        "GET",
        "/collaboration/eligible-works",
        R,
        "Your works you can collaborate from.",
    ),
    _op(
        "list_work_collaboration_requests",
        "GET",
        "/research-works/{research_work_id}/collaboration-requests",
        R,
        "Collaboration requests about a work.",
    ),
    _op(
        "send_collaboration_request",
        "POST",
        "/research-works/{research_work_id}/collaboration-requests",
        W,
        "Send a collaboration request.",
    ),
    _op(
        "revise_collaboration_request",
        "POST",
        "/collaboration-requests/{request_id}/revisions",
        W,
        "Revise a collaboration request you sent.",
    ),
    _op(
        "withdraw_collaboration_request",
        "POST",
        "/collaboration-requests/{request_id}/withdraw",
        W,
        "Withdraw a collaboration request you sent.",
    ),
    _op(
        "answer_collaboration_request",
        "POST",
        "/collaboration-requests/{request_id}/decision",
        W,
        "Accept or decline a collaboration request sent to you.",
    ),
    _op(
        "list_recognitions",
        "GET",
        "/research-works/{research_work_id}/recognitions",
        R,
        "Recognitions recorded for a work.",
    ),
    _op(
        "record_recognition",
        "POST",
        "/research-works/{research_work_id}/recognitions",
        C,
        "Prepare recording a recognition.",
    ),
    _op(
        "revoke_recognition",
        "POST",
        "/recognitions/{recognition_id}/revoke",
        C,
        "Prepare revoking a recognition.",
    ),
    # Repositories
    _op(
        "get_repository_link",
        "GET",
        "/research-outputs/{output_id}/repository-link",
        R,
        "An output's linked repository.",
    ),
    _op(
        "link_repository",
        "POST",
        "/research-outputs/{output_id}/repositories",
        W,
        "Link a public GitHub repository to your output.",
    ),
    _op(
        "unlink_repository", "DELETE", "/repository-links/{link_id}", W, "Remove a repository link."
    ),
    _op(
        "sync_repository",
        "POST",
        "/repository-links/{link_id}/sync",
        W,
        "Refresh a linked repository's metadata.",
    ),
    _op(
        "get_repository_sync_status",
        "GET",
        "/repository-links/{link_id}/sync-status",
        R,
        "A repository link's refresh status.",
    ),
    # Standards
    _op("list_standard_profiles", "GET", "/standard-profiles", R, "Standards profiles."),
    _op("create_standard_profile", "POST", "/standard-profiles", W, "Create a standards profile."),
    _op(
        "create_standard_version",
        "POST",
        "/standard-profiles/{profile_id}/versions",
        W,
        "Draft a new standards version.",
    ),
    _op(
        "update_standard_version",
        "PATCH",
        "/standard-versions/{version_id}",
        W,
        "Edit a draft standards version.",
    ),
    _op(
        "validate_standard_version",
        "POST",
        "/standard-versions/{version_id}/validate",
        W,
        "Validate a draft standards version.",
    ),
    _op(
        "activate_standard_version",
        "POST",
        "/standard-versions/{version_id}/activations",
        W,
        "Activate a standards version.",
    ),
    # Historical import
    _op("list_import_batches", "GET", "/import-batches", R, "Historical import batches."),
    _op("get_import_batch", "GET", "/import-batches/{batch_id}", R, "One import batch."),
    _op("stage_import_batch", "POST", "/import-batches", W, "Stage an import batch."),
    _op(
        "upload_import_record_file",
        "POST",
        "/import-records/{record_id}/file",
        W,
        "Upload one import record's file, as base64.",
        upload=True,
    ),
    _op(
        "reconcile_import_record",
        "POST",
        "/import-records/{record_id}/reconciliations",
        W,
        "Map an import record's people or research areas.",
    ),
    _op(
        "list_import_people",
        "GET",
        "/import-batches/{batch_id}/people",
        R,
        "People named in an import batch.",
    ),
    _op(
        "list_import_research_areas",
        "GET",
        "/import-batches/{batch_id}/research-areas",
        R,
        "Research areas named in an import batch.",
    ),
    _op(
        "validate_import_batch",
        "POST",
        "/import-batches/{batch_id}/validation",
        W,
        "Validate an import batch.",
    ),
    _op(
        "supersede_import_batch",
        "POST",
        "/import-batches/{batch_id}/supersession",
        W,
        "Replace an import batch with a corrected one.",
    ),
    _op(
        "decide_import_batch",
        "POST",
        "/import-batches/{batch_id}/decisions",
        C,
        "Prepare approving or rejecting an import batch.",
    ),
    _op(
        "commit_import_batch",
        "POST",
        "/import-batches/{batch_id}/commit",
        C,
        "Prepare committing an approved import batch.",
    ),
)

# Never tools: credentials, sessions, role switching, health probes and agent access itself.
# An agent can never consent for a user, confirm its own prepared action or manage
# connections; those routes also refuse agent requests outright.
NEVER: frozenset[tuple[str, str]] = frozenset(
    {
        ("POST", _API + "/auth/sign-in"),
        ("POST", _API + "/auth/email-code"),
        ("POST", _API + "/auth/email-code/sign-in"),
        ("POST", _API + "/auth/sign-out"),
        ("POST", _API + "/auth/password"),
        # Self-service password reset (RM-104): only the person, from their mailbox.
        ("POST", _API + "/auth/password-reset-requests"),
        ("POST", _API + "/auth/password-resets"),
        ("GET", _API + "/auth/sign-in-options"),
        ("PUT", _API + "/me/active-role"),
        ("GET", _API + "/system/health"),
        ("GET", _API + "/system/readiness"),
        # RM-118: the help assistant is for people. An agent reads the guide itself
        # (get_user_guide) and doesn't spend the site's AI quota on another model.
        ("POST", _API + "/guide/questions"),
        # RM-119: asking a thesis question spends the site's AI quota; examiners ask.
        ("POST", _API + "/submission-reviews/{case_id}/questions"),
        ("POST", _API + "/agent-authorizations/lookup"),
        ("POST", _API + "/agent-authorizations/approve"),
        ("POST", _API + "/agent-authorizations/deny"),
        ("GET", _API + "/agent-connections"),
        ("DELETE", _API + "/agent-connections/{connection_id}"),
        ("GET", _API + "/agent-actions"),
        ("GET", _API + "/agent-actions/{action_id}"),
        ("POST", _API + "/agent-actions/{action_id}/confirm"),
        ("POST", _API + "/agent-actions/{action_id}/decline"),
        # Shows a PDF in a browser tab (RM-103); an agent reads the same exact file through
        # download_submission_file.
        ("GET", _API + "/submission-versions/{version_id}/view"),
    }
)

BY_NAME: dict[str, Operation] = {operation.name: operation for operation in OPERATIONS}


def classified() -> dict[tuple[str, str], Kind]:
    """Every (method, path) the catalogue covers, with its kind."""
    kinds = {(operation.method, operation.path): operation.kind for operation in OPERATIONS}
    kinds.update({key: Kind.NEVER for key in NEVER})
    return kinds

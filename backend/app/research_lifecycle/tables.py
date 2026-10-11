from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Table,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB

from app.system.database import metadata

_TIMESTAMP = DateTime(timezone=True)

PROPOSAL_STATUSES = "('draft', 'submitted', 'revision_requested', 'approved', 'rejected')"
# A draft has never been submitted; every later state keeps its latest submission.
SUBMISSION_STATE = (
    "(status = 'draft' AND submitted_at IS NULL AND submitted_version_id IS NULL"
    " AND submitted_by IS NULL)"
    " OR (status IN ('submitted', 'revision_requested', 'approved', 'rejected')"
    " AND submitted_at IS NOT NULL"
    " AND submitted_version_id IS NOT NULL AND submitted_by IS NOT NULL)"
)
# Only the final outcomes carry a decision time.
DECISION_STATE = "(status IN ('approved', 'rejected')) = (decided_at IS NOT NULL)"
RESEARCH_TYPE_CHECK = "research_type IN ('BSC_PROJECT', 'MASTERS_THESIS', 'FACULTY_RESEARCH')"

research_proposals = Table(
    "research_proposals",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("owner_user_id", Uuid(), ForeignKey("users.id"), nullable=False, index=True),
    Column("department_id", Uuid(), ForeignKey("departments.id"), nullable=False, index=True),
    Column("research_type", String(30), nullable=False),
    Column("status", String(30), nullable=False),
    # Mutable head: the title and pointer of the latest immutable revision.
    Column("title", String(300), nullable=False),
    Column(
        "current_version_id",
        Uuid(),
        ForeignKey(
            "proposal_versions.id",
            use_alter=True,
            name="fk_research_proposals_current_version_id_proposal_versions",
        ),
    ),
    Column("current_version_number", Integer(), nullable=False),
    Column("created_at", _TIMESTAMP, nullable=False),
    Column("updated_at", _TIMESTAMP, nullable=False),
    # RM-105: when the work is carried out. Null only for proposals made before semesters.
    Column("semester_id", Uuid(), ForeignKey("semesters.id"), index=True),
    Column("submitted_at", _TIMESTAMP),
    # The exact revision under review and who submitted it.
    Column(
        "submitted_version_id",
        Uuid(),
        ForeignKey(
            "proposal_versions.id",
            use_alter=True,
            name="fk_research_proposals_submitted_version_id_proposal_versions",
        ),
    ),
    Column("submitted_by", Uuid(), ForeignKey("users.id")),
    Column("decided_at", _TIMESTAMP),
    CheckConstraint(RESEARCH_TYPE_CHECK, name="research_type"),
    CheckConstraint(f"status IN {PROPOSAL_STATUSES}", name="status"),
    CheckConstraint(SUBMISSION_STATE, name="submission"),
    CheckConstraint(DECISION_STATE, name="decision"),
    CheckConstraint("current_version_number >= 1", name="current_version_number"),
    Index("ix_research_proposals_queue", "department_id", "status", "submitted_at"),
)

# Append-only: the migration installs a PostgreSQL trigger rejecting UPDATE/DELETE.
proposal_versions = Table(
    "proposal_versions",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("proposal_id", Uuid(), ForeignKey("research_proposals.id"), nullable=False),
    Column("version_number", Integer(), nullable=False),
    Column("title", String(300), nullable=False),
    Column("abstract", Text(), nullable=False),
    Column("keywords", JSON().with_variant(JSONB(), "postgresql"), nullable=False),
    Column("methodology_summary", Text(), nullable=False),
    Column("created_by", Uuid(), ForeignKey("users.id"), nullable=False),
    Column("created_at", _TIMESTAMP, nullable=False),
    UniqueConstraint("proposal_id", "version_number"),
    CheckConstraint("version_number >= 1", name="version_number"),
)

# The canonical research record (ADR-010). Approval creates exactly one per proposal,
# from the exact approved revision. The proposal, revision and decision it came from
# never change: a PostgreSQL trigger rejects such updates and every delete.
# ``decision_id`` names the review_supervision decision without a foreign key, so this
# module's schema does not depend on the module that orchestrates it.
research_works = Table(
    "research_works",
    metadata,
    Column("id", Uuid(), primary_key=True),
    # Null only for an imported work, which names its import record instead (ADR-014).
    Column("proposal_id", Uuid(), ForeignKey("research_proposals.id")),
    Column("proposal_version_id", Uuid(), ForeignKey("proposal_versions.id")),
    Column("decision_id", Uuid()),
    Column("origin", String(20), nullable=False, server_default=text("'PROPOSAL'")),
    Column("import_reference", String(200), unique=True),
    Column("owner_user_id", Uuid(), ForeignKey("users.id"), nullable=False),
    Column("department_id", Uuid(), ForeignKey("departments.id"), nullable=False),
    Column("research_type", String(30), nullable=False),
    Column("title", String(300), nullable=False),
    Column("status", String(20), nullable=False),
    Column("created_by", Uuid(), ForeignKey("users.id"), nullable=False),
    Column("created_at", _TIMESTAMP, nullable=False),
    # Counts changes to the team; a team command names the revision it was based on.
    Column("team_revision", Integer(), nullable=False, server_default=text("0")),
    # RM-105: inherited from the proposal at approval; null for imported and older works.
    Column("semester_id", Uuid(), ForeignKey("semesters.id"), index=True),
    UniqueConstraint("proposal_id"),
    UniqueConstraint("decision_id"),
    CheckConstraint(RESEARCH_TYPE_CHECK, name="research_type"),
    CheckConstraint("status IN ('active', 'completed', 'archived')", name="status"),
    CheckConstraint("team_revision >= 0", name="team_revision"),
    CheckConstraint(
        "(origin = 'PROPOSAL' AND proposal_id IS NOT NULL AND proposal_version_id IS NOT NULL"
        " AND decision_id IS NOT NULL AND import_reference IS NULL)"
        " OR (origin = 'IMPORT' AND proposal_id IS NULL AND proposal_version_id IS NULL"
        " AND decision_id IS NULL AND import_reference IS NOT NULL)",
        name="origin",
    ),
)

# Ending a participation or an assignment records when, by whom and why, exactly once.
END_FIELDS = (
    "(ended_at IS NULL AND ended_by IS NULL AND end_reason IS NULL)"
    " OR (ended_at IS NOT NULL AND ended_by IS NOT NULL"
    " AND length(end_reason) BETWEEN 10 AND 2000)"
)

# Who takes part in a ResearchWork. The lead researcher is the owner, recorded by the
# system and never ended; the coordinator adds and ends co-researchers. Rows are never
# deleted and only their end fields are set, once (PostgreSQL trigger).
research_participants = Table(
    "research_participants",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("research_work_id", Uuid(), ForeignKey("research_works.id"), nullable=False),
    Column("user_id", Uuid(), ForeignKey("users.id"), nullable=False),
    Column("contribution_role", String(20), nullable=False),
    Column("started_at", _TIMESTAMP, nullable=False),
    # Null for the system-managed lead researcher.
    Column("added_by", Uuid(), ForeignKey("users.id")),
    Column("ended_at", _TIMESTAMP),
    Column("ended_by", Uuid(), ForeignKey("users.id")),
    Column("end_reason", Text()),
    CheckConstraint("contribution_role IN ('lead', 'co_researcher')", name="contribution_role"),
    CheckConstraint(END_FIELDS, name="end_fields"),
    CheckConstraint(
        "contribution_role <> 'lead' OR (added_by IS NULL AND ended_at IS NULL)", name="lead"
    ),
    Index(
        "uq_research_participants_active",
        "research_work_id",
        "user_id",
        unique=True,
        postgresql_where=text("ended_at IS NULL"),
        sqlite_where=text("ended_at IS NULL"),
    ),
    Index(
        "uq_research_participants_lead",
        "research_work_id",
        unique=True,
        postgresql_where=text("contribution_role = 'lead'"),
        sqlite_where=text("contribution_role = 'lead'"),
    ),
)

# ResearchWork-level supervisors and examiners. Assignments to review a specific
# submission belong to review_supervision (RM-041). One active assignment per role on a
# work; one person may hold both roles (RM-100). Rows are never deleted; only their end
# fields are set, once.
work_assignments = Table(
    "work_assignments",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("research_work_id", Uuid(), ForeignKey("research_works.id"), nullable=False),
    Column("user_id", Uuid(), ForeignKey("users.id"), nullable=False),
    Column("role", String(20), nullable=False),
    Column("started_at", _TIMESTAMP, nullable=False),
    Column("assigned_by", Uuid(), ForeignKey("users.id"), nullable=False),
    # The assignment this one replaced, in the same transaction.
    Column("replaces_id", Uuid(), ForeignKey("work_assignments.id")),
    Column("ended_at", _TIMESTAMP),
    Column("ended_by", Uuid(), ForeignKey("users.id")),
    Column("end_reason", Text()),
    CheckConstraint("role IN ('supervisor', 'examiner')", name="role"),
    CheckConstraint(END_FIELDS, name="end_fields"),
    Index(
        "uq_work_assignments_active_role",
        "research_work_id",
        "role",
        unique=True,
        postgresql_where=text("ended_at IS NULL"),
        sqlite_where=text("ended_at IS NULL"),
    ),
)

# Every team command, once, for idempotent retries. Append-only (PostgreSQL trigger).
team_commands = Table(
    "team_commands",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("research_work_id", Uuid(), ForeignKey("research_works.id"), nullable=False),
    Column("actor_user_id", Uuid(), ForeignKey("users.id"), nullable=False),
    Column("idempotency_key", String(100), nullable=False),
    Column("command", String(40), nullable=False),
    Column("payload", JSON().with_variant(JSONB(), "postgresql"), nullable=False),
    Column("base_revision", Integer(), nullable=False),
    # The participation or assignment the command created or ended.
    Column("result_id", Uuid(), nullable=False),
    # The assignment a replacement ended.
    Column("replaced_id", Uuid()),
    Column("occurred_at", _TIMESTAMP, nullable=False),
    UniqueConstraint("actor_user_id", "idempotency_key"),
    CheckConstraint(
        "command IN ('assign', 'end_assignment', 'add_participant', 'end_participant')",
        name="command",
    ),
)

# Who completes a workflow stage. Supervisors and examiners act only once RM-025 records
# their assignment. The final stage has no responsible role.
WORKFLOW_ROLES = (
    "('owner', 'supervisor', 'examiner', 'department_coordinator', 'faculty_administrator',"
    " 'research_administrator')"
)

# Versioned workflow templates (policy section 1.2). Versions arrive through reviewed data
# migrations, and at most one per research type is active. A PostgreSQL trigger allows
# only retiring a version; stages and transitions never change once a workflow uses them.
workflow_templates = Table(
    "workflow_templates",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("research_type", String(30), nullable=False),
    # STANDARD drives new research; HISTORICAL_IMPORT records imported history (RM-082).
    Column("purpose", String(30), nullable=False, server_default=text("'STANDARD'")),
    Column("version", Integer(), nullable=False),
    Column("name", String(120), nullable=False),
    Column("status", String(20), nullable=False),
    Column("policy_version", String(80), nullable=False),
    Column("activated_at", _TIMESTAMP, nullable=False),
    Column("retired_at", _TIMESTAMP),
    UniqueConstraint("research_type", "purpose", "version"),
    CheckConstraint("purpose IN ('STANDARD', 'HISTORICAL_IMPORT')", name="purpose"),
    CheckConstraint(RESEARCH_TYPE_CHECK, name="research_type"),
    CheckConstraint("version >= 1", name="version"),
    CheckConstraint("status IN ('active', 'retired')", name="status"),
    CheckConstraint("(status = 'retired') = (retired_at IS NOT NULL)", name="retirement"),
    Index(
        "uq_workflow_templates_active",
        "research_type",
        "purpose",
        unique=True,
        postgresql_where=text("status = 'active'"),
        sqlite_where=text("status = 'active'"),
    ),
)

workflow_stages = Table(
    "workflow_stages",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("template_id", Uuid(), ForeignKey("workflow_templates.id"), nullable=False),
    Column("code", String(40), nullable=False),
    Column("name", String(120), nullable=False),
    Column("sequence", Integer(), nullable=False),
    Column("responsible", String(40)),
    # The ResearchWork's status while its workflow is at this stage.
    Column("work_status", String(20), nullable=False),
    UniqueConstraint("template_id", "code"),
    UniqueConstraint("template_id", "sequence"),
    UniqueConstraint("template_id", "id"),
    CheckConstraint(f"responsible IS NULL OR responsible IN {WORKFLOW_ROLES}", name="responsible"),
    CheckConstraint("work_status IN ('active', 'completed', 'archived')", name="work_status"),
    CheckConstraint("sequence >= 1", name="sequence"),
)

# The actions leaving a stage. Whoever is responsible for that stage performs them.
workflow_transitions = Table(
    "workflow_transitions",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("template_id", Uuid(), ForeignKey("workflow_templates.id"), nullable=False),
    Column("code", String(60), nullable=False),
    Column("label", String(120), nullable=False),
    Column("from_stage_id", Uuid(), nullable=False),
    Column("to_stage_id", Uuid(), nullable=False),
    Column("comment_required", Boolean(), nullable=False),
    Column("sequence", Integer(), nullable=False),
    UniqueConstraint("template_id", "code"),
    UniqueConstraint("template_id", "id"),
    ForeignKeyConstraint(
        ["template_id", "from_stage_id"],
        ["workflow_stages.template_id", "workflow_stages.id"],
        name="fk_workflow_transitions_from_stage",
    ),
    ForeignKeyConstraint(
        ["template_id", "to_stage_id"],
        ["workflow_stages.template_id", "workflow_stages.id"],
        name="fk_workflow_transitions_to_stage",
    ),
)

# Transitions that submit a deliverable (RM-031, issue #23). They need a clean submitted
# file, bound by the submission orchestrator in the same transaction; the generic
# transition endpoint refuses them. Kept apart from the immutable transition rows and
# immutable itself.
workflow_transition_evidence = Table(
    "workflow_transition_evidence",
    metadata,
    Column("transition_id", Uuid(), primary_key=True),
    Column("template_id", Uuid(), nullable=False),
    ForeignKeyConstraint(
        ["template_id", "transition_id"],
        ["workflow_transitions.template_id", "workflow_transitions.id"],
        name="fk_workflow_transition_evidence_transition",
    ),
)

# Exactly one per ResearchWork, pinned to the template version it started on.
# ``revision`` counts transitions, so a request based on an earlier view is refused even
# when the workflow has since returned to the same stage.
workflow_instances = Table(
    "workflow_instances",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("research_work_id", Uuid(), ForeignKey("research_works.id"), nullable=False),
    Column("template_id", Uuid(), ForeignKey("workflow_templates.id"), nullable=False),
    Column("current_stage_id", Uuid(), nullable=False),
    Column("revision", Integer(), nullable=False),
    Column("started_at", _TIMESTAMP, nullable=False),
    Column("updated_at", _TIMESTAMP, nullable=False),
    UniqueConstraint("research_work_id"),
    UniqueConstraint("id", "template_id"),
    CheckConstraint("revision >= 0", name="revision"),
    ForeignKeyConstraint(
        ["template_id", "current_stage_id"],
        ["workflow_stages.template_id", "workflow_stages.id"],
        name="fk_workflow_instances_current_stage",
    ),
)

# Append-only (PostgreSQL trigger). Revision 0 records the start and has no action.
workflow_history = Table(
    "workflow_history",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("instance_id", Uuid(), nullable=False),
    Column("template_id", Uuid(), nullable=False),
    Column("revision", Integer(), nullable=False),
    Column("transition_id", Uuid()),
    Column("from_stage_id", Uuid()),
    Column("to_stage_id", Uuid(), nullable=False),
    Column("actor_user_id", Uuid(), ForeignKey("users.id"), nullable=False),
    Column("actor_role", String(50)),
    Column("comment", Text()),
    Column("idempotency_key", String(100)),
    Column("occurred_at", _TIMESTAMP, nullable=False),
    UniqueConstraint("instance_id", "revision"),
    CheckConstraint("revision >= 0", name="revision"),
    CheckConstraint(
        "(revision = 0 AND transition_id IS NULL AND from_stage_id IS NULL"
        " AND idempotency_key IS NULL)"
        " OR (revision > 0 AND transition_id IS NOT NULL AND from_stage_id IS NOT NULL"
        " AND idempotency_key IS NOT NULL)",
        name="entry",
    ),
    CheckConstraint("comment IS NULL OR length(comment) BETWEEN 1 AND 2000", name="comment"),
    ForeignKeyConstraint(
        ["instance_id", "template_id"],
        ["workflow_instances.id", "workflow_instances.template_id"],
        name="fk_workflow_history_instance",
    ),
    ForeignKeyConstraint(
        ["template_id", "transition_id"],
        ["workflow_transitions.template_id", "workflow_transitions.id"],
        name="fk_workflow_history_transition",
    ),
    ForeignKeyConstraint(
        ["template_id", "from_stage_id"],
        ["workflow_stages.template_id", "workflow_stages.id"],
        name="fk_workflow_history_from_stage",
    ),
    ForeignKeyConstraint(
        ["template_id", "to_stage_id"],
        ["workflow_stages.template_id", "workflow_stages.id"],
        name="fk_workflow_history_to_stage",
    ),
    # One request per key and actor: a retry finds its recorded transition here.
    Index(
        "uq_workflow_history_idempotency",
        "actor_user_id",
        "idempotency_key",
        unique=True,
        postgresql_where=text("idempotency_key IS NOT NULL"),
        sqlite_where=text("idempotency_key IS NOT NULL"),
    ),
)

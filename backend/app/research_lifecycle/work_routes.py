from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime
from typing import Annotated, Literal, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Connection, Engine

from app.identity.public import (
    Capability,
    Principal,
    database_engine,
    display_names,
    require_principal,
    utc_now,
)
from app.organization.public import SemesterRef, semesters_by_id
from app.research_lifecycle.access import Audience
from app.research_lifecycle.filters import parse_semester
from app.research_lifecycle.portfolio import (
    Member,
    PortfolioItem,
    ViewKey,
    count_by_research_type,
    count_view,
    list_view,
    views_for,
)
from app.research_lifecycle.proposals import ResearchType, versions_by_id
from app.research_lifecycle.routes import SemesterSummary, semester_summary
from app.research_lifecycle.workflow_service import (
    Workflow,
    WorkflowRuleError,
    perform_transition,
    read_workflow,
)
from app.research_lifecycle.workflows import Stage
from app.system.problems import ApplicationProblem

router = APIRouter()

EngineDependency = Annotated[Engine, Depends(database_engine)]
# Any signed-in principal may call; the service conceals work the caller may not see.
Viewer = Annotated[Principal, Depends(require_principal)]
IdempotencyKey = Annotated[
    str, Header(alias="Idempotency-Key", min_length=8, max_length=100, pattern=r"^[!-~]+$")
]
_RULE_STATUS = {"not_found": 404, "forbidden": 403, "conflict": 409, "invalid": 422}
StageState = Literal["done", "current", "upcoming", "skipped"]


class TransitionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: str = Field(min_length=1, max_length=60)
    # The workflow revision the request was based on.
    workflow_revision: int = Field(ge=0)
    # The 2,000-character rule is checked after trimming, with a field error.
    comment: str | None = Field(default=None, max_length=10000)


class PersonView(BaseModel):
    id: UUID
    display_name: str


class DepartmentView(BaseModel):
    id: UUID
    code: str
    name: str


class ResearchWorkDetail(BaseModel):
    id: UUID
    title: str
    research_type: str
    status: str
    department: DepartmentView
    owner: PersonView
    # PROPOSAL: from an approved proposal. IMPORT: validated historical import (RM-082),
    # which has no proposal, so the proposal fields are null.
    origin: Literal["PROPOSAL", "IMPORT"]
    proposal_id: UUID | None
    proposal_version_id: UUID | None
    proposal_version_number: int | None
    created_at: datetime
    audience: Audience
    # RM-105: inherited from the proposal; None for imported and older works.
    semester: SemesterSummary | None = None


class TemplateView(BaseModel):
    id: UUID
    name: str
    research_type: str
    version: int
    status: str
    policy_version: str


class StageRef(BaseModel):
    code: str
    name: str


class StageView(StageRef):
    sequence: int
    responsible: str | None
    state: StageState
    # When the workflow last entered this stage, for done and current stages.
    entered_at: datetime | None


class WaitingView(BaseModel):
    responsible: str | None
    # True until RM-025 can assign the supervisor or examiner this stage needs.
    awaiting_assignment: bool


class ActionView(BaseModel):
    code: str
    label: str
    to_stage: StageRef
    comment_required: bool
    # It submits a deliverable, so it is performed through the submission's own submit
    # endpoint with a clean file; this endpoint refuses it (RM-031).
    requires_submission: bool


class ActionRef(BaseModel):
    code: str
    label: str


class HistoryView(BaseModel):
    id: UUID
    revision: int
    action: ActionRef | None
    from_stage: StageRef | None
    to_stage: StageRef
    actor: PersonView
    actor_role: str | None
    comment: str | None
    occurred_at: datetime


class WorkflowView(BaseModel):
    research_work_id: UUID
    work_status: str
    template: TemplateView
    revision: int
    current_stage: StageView
    waiting_for: WaitingView
    stages: list[StageView]
    actions: list[ActionView]
    # Newest first.
    history: list[HistoryView]


@contextmanager
def _transaction(engine: Engine, *, write: bool) -> Generator[Connection]:
    try:
        with engine.begin() if write else engine.connect() as connection:
            yield connection
    except WorkflowRuleError as error:
        raise ApplicationProblem(
            _RULE_STATUS[error.kind], error.code, error.message, error.details
        ) from error


def _ref(stage: Stage) -> StageRef:
    return StageRef(code=stage.code, name=stage.name)


def _stages(workflow: Workflow) -> list[StageView]:
    current = workflow.current_stage
    entered: dict[UUID, datetime] = {}
    for entry in workflow.history:
        entered[entry.to_stage_id] = entry.occurred_at
    views: list[StageView] = []
    for stage in workflow.template.stages:
        state: StageState
        if stage.id == current.id:
            state = "current"
        elif stage.sequence < current.sequence:
            state = "done" if stage.id in entered else "skipped"
        else:
            state = "upcoming"
        views.append(
            StageView(
                code=stage.code,
                name=stage.name,
                sequence=stage.sequence,
                responsible=stage.responsible,
                state=state,
                entered_at=entered.get(stage.id) if state in ("done", "current") else None,
            )
        )
    return views


def _workflow_view(connection: Connection, workflow: Workflow) -> WorkflowView:
    template = workflow.template
    names = display_names(connection, {entry.actor_user_id for entry in workflow.history})
    stages = _stages(workflow)
    current = next(stage for stage in stages if stage.state == "current")
    history: list[HistoryView] = []
    for entry in reversed(workflow.history):
        transition = (
            None if entry.transition_id is None else template.transition_by_id(entry.transition_id)
        )
        history.append(
            HistoryView(
                id=entry.id,
                revision=entry.revision,
                action=None
                if transition is None
                else ActionRef(code=transition.code, label=transition.label),
                from_stage=None
                if entry.from_stage_id is None
                else _ref(template.stage(entry.from_stage_id)),
                to_stage=_ref(template.stage(entry.to_stage_id)),
                actor=PersonView(
                    id=entry.actor_user_id, display_name=names.get(entry.actor_user_id, "")
                ),
                actor_role=entry.actor_role,
                comment=entry.comment,
                occurred_at=entry.occurred_at,
            )
        )
    return WorkflowView(
        research_work_id=workflow.work.id,
        work_status=workflow.work.status,
        template=TemplateView(
            id=template.id,
            name=template.name,
            research_type=template.research_type,
            version=template.version,
            status=template.status,
            policy_version=template.policy_version,
        ),
        revision=workflow.instance.revision,
        current_stage=current,
        waiting_for=WaitingView(
            responsible=current.responsible,
            awaiting_assignment=workflow.awaiting_assignment,
        ),
        stages=stages,
        actions=[
            ActionView(
                code=action.code,
                label=action.label,
                to_stage=_ref(template.stage(action.to_stage_id)),
                comment_required=action.comment_required,
                requires_submission=action.requires_submission,
            )
            for action in workflow.actions
        ],
        history=history,
    )


class MemberView(BaseModel):
    id: UUID
    display_name: str
    # Whether the assignee still holds the matching role; shown to coordinators and Deans.
    eligible: bool | None


class PortfolioItemView(BaseModel):
    id: UUID
    title: str
    research_type: str
    status: str
    owner: PersonView
    current_stage: StageRef
    waiting_for: WaitingView
    supervisor: MemberView | None
    examiner: MemberView | None
    updated_at: datetime
    # RM-105: None for imported works and works approved before semesters existed.
    semester: SemesterSummary | None = None


class PortfolioPage(BaseModel):
    view: ViewKey
    items: list[PortfolioItemView]
    page: int
    page_size: int
    total: int


class ViewCount(BaseModel):
    key: ViewKey
    label: str
    count: int
    # RM-105: the same count for each research type, for the staff dashboard.
    by_research_type: dict[str, int] = {}


class PortfolioSummary(BaseModel):
    views: list[ViewCount]


def _member(member: Member | None, governing: bool) -> MemberView | None:
    if member is None:
        return None
    return MemberView(
        id=member.user_id,
        display_name=member.display_name,
        eligible=member.eligible if governing else None,
    )


def _item(
    item: PortfolioItem, governing: bool, semesters: dict[UUID, SemesterRef] | None = None
) -> PortfolioItemView:
    semester = None if item.semester_id is None else (semesters or {}).get(item.semester_id)
    return PortfolioItemView(
        semester=None
        if semester is None
        else SemesterSummary(
            id=semester.id, name=semester.name, academic_period_code=semester.academic_period_code
        ),
        id=item.id,
        title=item.title,
        research_type=item.research_type,
        status=item.status,
        owner=PersonView(id=item.owner_user_id, display_name=item.owner_name),
        current_stage=StageRef(code=item.stage_code, name=item.stage_name),
        waiting_for=WaitingView(
            responsible=item.responsible, awaiting_assignment=item.awaiting_assignment
        ),
        supervisor=_member(item.supervisor, governing),
        examiner=_member(item.examiner, governing),
        updated_at=item.updated_at,
    )


@router.get("/research-works", response_model=PortfolioPage)
def portfolio_route(
    principal: Viewer,
    engine: EngineDependency,
    view: ViewKey | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
    research_type: ResearchType | None = None,
    semester: Annotated[str | None, Query(max_length=36)] = None,
) -> PortfolioPage:
    """One of the caller's views of ResearchWorks, with the total its count reports."""
    views = views_for(principal)
    chosen = view or (views[0].key if views else None)
    if chosen is None or chosen not in {item.key for item in views}:
        raise ApplicationProblem(
            422,
            "view_unavailable",
            "This view is not available to your active role.",
            {"views": [item.key for item in views]},
        )
    governing = principal.can(Capability.WORKSPACE_DEPARTMENT) or principal.can(
        Capability.WORKSPACE_FACULTY
    )
    with _transaction(engine, write=False) as connection:
        items, total = list_view(
            connection,
            principal,
            chosen,
            page=page,
            page_size=page_size,
            now=utc_now(),
            research_type=research_type,
            semester=parse_semester(semester),
        )
        semesters = semesters_by_id(connection, [item.semester_id for item in items])
    return PortfolioPage(
        view=chosen,
        items=[_item(item, governing, semesters) for item in items],
        page=page,
        page_size=page_size,
        total=total,
    )


@router.get("/research-works/summary", response_model=PortfolioSummary)
def summary_route(
    principal: Viewer,
    engine: EngineDependency,
    research_type: ResearchType | None = None,
    semester: Annotated[str | None, Query(max_length=36)] = None,
) -> PortfolioSummary:
    """The caller's views with their counts, computed by the same queries as the lists.

    RM-105: optionally for one research type or semester, and each view also counted by
    research type for the staff dashboard.
    """
    now = utc_now()
    chosen = parse_semester(semester)
    with _transaction(engine, write=False) as connection:
        return PortfolioSummary(
            views=[
                ViewCount(
                    key=view.key,
                    label=view.label,
                    count=count_view(
                        connection,
                        principal,
                        view.key,
                        now=now,
                        research_type=research_type,
                        semester=chosen,
                    ),
                    by_research_type=count_by_research_type(
                        connection, principal, view.key, now=now, semester=chosen
                    ),
                )
                for view in views_for(principal)
            ]
        )


@router.get("/research-works/{research_work_id}", response_model=ResearchWorkDetail)
def research_work_route(
    research_work_id: UUID, principal: Viewer, engine: EngineDependency
) -> ResearchWorkDetail:
    """The ResearchWork, where it came from and how the caller may see it."""
    with _transaction(engine, write=False) as connection:
        workflow = read_workflow(connection, principal, research_work_id, now=utc_now())
        work = workflow.work
        owner_name = display_names(connection, [work.owner_user_id]).get(work.owner_user_id, "")
        version_number = (
            None
            if work.proposal_version_id is None
            else versions_by_id(connection, [work.proposal_version_id])[
                work.proposal_version_id
            ].version_number
        )
        return ResearchWorkDetail(
            id=work.id,
            title=work.title,
            research_type=work.research_type,
            status=work.status,
            department=DepartmentView(
                id=workflow.department.id,
                code=workflow.department.code,
                name=workflow.department.name,
            ),
            owner=PersonView(id=work.owner_user_id, display_name=owner_name),
            origin=cast(Literal["PROPOSAL", "IMPORT"], work.origin),
            proposal_id=work.proposal_id,
            proposal_version_id=work.proposal_version_id,
            proposal_version_number=version_number,
            created_at=work.created_at,
            audience=workflow.audience,
            semester=semester_summary(connection, work.semester_id),
        )


@router.get("/research-works/{research_work_id}/workflow", response_model=WorkflowView)
def workflow_route(
    research_work_id: UUID, principal: Viewer, engine: EngineDependency
) -> WorkflowView:
    """The current stage, the caller's available actions and the full history."""
    with _transaction(engine, write=False) as connection:
        workflow = read_workflow(connection, principal, research_work_id, now=utc_now())
        return _workflow_view(connection, workflow)


@router.post(
    "/research-works/{research_work_id}/transitions",
    response_model=WorkflowView,
    status_code=status.HTTP_201_CREATED,
)
def transition_route(
    research_work_id: UUID,
    body: TransitionRequest,
    principal: Viewer,
    engine: EngineDependency,
    idempotency_key: IdempotencyKey,
    response: Response,
) -> WorkflowView:
    """Perform one workflow action; a retry with the same key returns the recorded result."""
    with _transaction(engine, write=True) as connection:
        workflow, created = perform_transition(
            connection,
            principal,
            research_work_id,
            action=body.action,
            workflow_revision=body.workflow_revision,
            comment=body.comment,
            idempotency_key=idempotency_key,
            now=utc_now(),
        )
        view = _workflow_view(connection, workflow)
    if not created:
        response.status_code = status.HTTP_200_OK
    return view

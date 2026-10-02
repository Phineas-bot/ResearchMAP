"""Bounded collaboration and continuation requests (RM-061).

A researcher asks the lead researcher of another work in their own department to accept
a structured proposal: to contribute to active work, or to continue completed or
archived work. Which works qualify, and the minimal card a requester sees, come from
Research Lifecycle (approved decision D1).

A request is not a chat. Its content is three bounded fields kept as immutable
revisions. The recipient may ask one clarifying question at a time, at most twice, and
the requester answers by revising the request (decision D4). Every state change is an
append-only transition with one audit record and one outbox event, written only when the
change is new: a retried command returns the stored result and records nothing more.
Accepting records a decision only; it never adds anyone to the team.

Only the two parties see a request, and only while acting as researchers in the work's
department. Everyone else gets the answer for a missing request.
"""

import base64
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal, cast
from uuid import UUID, uuid4

from sqlalchemy import (
    ColumnElement,
    Connection,
    RowMapping,
    Subquery,
    and_,
    false,
    func,
    or_,
    select,
    update,
)
from sqlalchemy.exc import IntegrityError

from app.collaboration_recognition.events import collaboration_event
from app.collaboration_recognition.rules import (
    EngagementRuleError,
    actor_role,
    correlation_id,
    field_error,
    idempotency_key_reused,
    not_found,
)
from app.collaboration_recognition.tables import (
    collaboration_request_revisions,
    collaboration_request_transitions,
    collaboration_requests,
)
from app.documents_submissions.public import output_summaries
from app.governance_audit.public import record_audit
from app.identity.public import Capability, Principal, display_names, role_holders
from app.research_lifecycle.public import (
    REQUEST_KIND_FOR_STATUS,
    requestable_work,
    requestable_work_query,
    work_access,
    work_scope,
)
from app.system.work import append_outbox_event

Kind = Literal["CONTINUATION", "CONTRIBUTION"]
Status = Literal["PENDING", "CLARIFICATION_REQUESTED", "ACCEPTED", "DECLINED", "WITHDRAWN"]
Action = Literal[
    "REQUESTED", "REVISED", "CLARIFICATION_REQUESTED", "ACCEPTED", "DECLINED", "WITHDRAWN"
]
Decision = Literal["ACCEPT", "DECLINE", "REQUEST_CLARIFICATION"]
Box = Literal["all", "received", "sent"]
Direction = Literal["SENT", "RECEIVED"]

OPEN_STATUSES: tuple[str, ...] = ("PENDING", "CLARIFICATION_REQUESTED")
MAX_CLARIFICATION_ROUNDS = 2
DECISION_ACTION: dict[str, Action] = {
    "ACCEPT": "ACCEPTED",
    "DECLINE": "DECLINED",
    "REQUEST_CLARIFICATION": "CLARIFICATION_REQUESTED",
}
_STATUS_AFTER: dict[str, Status] = {
    "REQUESTED": "PENDING",
    "REVISED": "PENDING",
    "CLARIFICATION_REQUESTED": "CLARIFICATION_REQUESTED",
    "ACCEPTED": "ACCEPTED",
    "DECLINED": "DECLINED",
    "WITHDRAWN": "WITHDRAWN",
}
# Requests from the requester go to the recipient, and decisions go back.
_NOTIFY_RECIPIENT = frozenset({"REQUESTED", "REVISED", "WITHDRAWN"})
_STATUSES_FOR_KIND: dict[str, tuple[str, ...]] = {
    kind: tuple(status for status, value in REQUEST_KIND_FOR_STATUS.items() if value == kind)
    for kind in ("CONTINUATION", "CONTRIBUTION")
}


@dataclass(frozen=True, slots=True)
class RequestContent:
    summary: str
    plan: str
    asks_for: str


@dataclass(frozen=True, slots=True)
class Person:
    id: UUID
    display_name: str


@dataclass(frozen=True, slots=True)
class OutputReference:
    id: UUID
    output_type: str
    title: str


@dataclass(frozen=True, slots=True)
class EligibleWork:
    research_work_id: UUID
    title: str
    research_type: str
    status: str
    kind: Kind
    registered_year: int
    lead: Person
    outputs: tuple[OutputReference, ...]


@dataclass(frozen=True, slots=True)
class EligibleWorkPage:
    items: tuple[EligibleWork, ...]
    next_cursor: str | None


@dataclass(frozen=True, slots=True)
class Revision:
    number: int
    summary: str
    plan: str
    asks_for: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class Transition:
    sequence: int
    action: Action
    from_status: Status | None
    to_status: Status
    revision_number: int
    note: str | None
    actor: Person
    occurred_at: datetime


@dataclass(frozen=True, slots=True)
class CollaborationRequest:
    id: UUID
    kind: Kind
    status: Status
    direction: Direction
    research_work_id: UUID
    work_title: str
    research_type: str
    output: OutputReference | None
    requester: Person
    recipient: Person
    revision: Revision
    clarification_rounds: int
    created_at: datetime
    updated_at: datetime
    history: tuple[Transition, ...]
    can_decide: bool
    can_request_clarification: bool
    can_withdraw: bool
    can_revise: bool


@dataclass(frozen=True, slots=True)
class InboxCounts:
    all: int
    received: int
    sent: int
    needs_decision: int


@dataclass(frozen=True, slots=True)
class Inbox:
    counts: InboxCounts
    items: tuple[CollaborationRequest, ...]
    next_cursor: str | None


def _researcher_department(principal: Principal) -> UUID | None:
    """The department the principal acts in as a researcher, if they do."""
    role = principal.active_role
    if role is None or not principal.can(Capability.WORKSPACE_RESEARCH):
        return None
    return role.scope.department_id


def _require_researcher(principal: Principal) -> UUID:
    department = _researcher_department(principal)
    if department is None:
        raise EngagementRuleError(
            "forbidden",
            "collaboration_researcher_role_required",
            "Switch to your researcher role to send or answer collaboration requests.",
        )
    return department


def _party_condition(principal: Principal) -> ColumnElement[bool]:
    department = _researcher_department(principal)
    if department is None:
        return false()
    return and_(
        collaboration_requests.c.department_id == department,
        or_(
            collaboration_requests.c.requester_user_id == principal.user_id,
            collaboration_requests.c.recipient_user_id == principal.user_id,
        ),
    )


def _cursor(created_at: datetime, item_id: UUID) -> str:
    data = {"t": created_at.isoformat(), "id": str(item_id)}
    return base64.urlsafe_b64encode(json.dumps(data, separators=(",", ":")).encode()).decode()


def _read_cursor(value: str) -> tuple[datetime, UUID]:
    try:
        decoded = json.loads(base64.urlsafe_b64decode(value.encode()).decode())
        if not isinstance(decoded, dict):
            raise ValueError
        data = cast(dict[str, Any], decoded)
        return datetime.fromisoformat(str(data["t"])), UUID(str(data["id"]))
    except (KeyError, ValueError, UnicodeError, json.JSONDecodeError) as error:
        raise field_error("invalid_cursor", "cursor", "The cursor is invalid.") from error


def _available_recipients(now: datetime) -> Subquery:
    """Active users with an effective researcher grant, by department: who can answer."""
    return role_holders("researcher", now=now).subquery()


def eligible_works(
    connection: Connection,
    principal: Principal,
    *,
    kind: Kind | None,
    query: str | None,
    cursor: str | None,
    limit: int,
    now: datetime,
) -> EligibleWorkPage:
    """Works the principal may send a request about, newest first, as minimal cards."""
    _require_researcher(principal)
    works = requestable_work_query(principal).subquery()
    holders = _available_recipients(now)
    statement = select(works).where(
        works.c.owner_user_id.in_(
            select(holders.c.user_id).where(holders.c.department_id == works.c.department_id)
        )
    )
    if kind is not None:
        statement = statement.where(works.c.status.in_(_STATUSES_FOR_KIND[kind]))
    if query:
        escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        statement = statement.where(works.c.title.ilike(f"%{escaped}%", escape="\\"))
    if cursor is not None:
        after_time, after_id = _read_cursor(cursor)
        statement = statement.where(
            or_(
                works.c.created_at < after_time,
                and_(works.c.created_at == after_time, works.c.research_work_id < after_id),
            )
        )
    rows = list(
        connection.execute(
            statement.order_by(works.c.created_at.desc(), works.c.research_work_id.desc()).limit(
                limit + 1
            )
        ).mappings()
    )
    page = rows[:limit]
    names = display_names(connection, [row["owner_user_id"] for row in page])
    outputs = output_summaries(connection, [row["research_work_id"] for row in page])
    items = tuple(
        EligibleWork(
            research_work_id=row["research_work_id"],
            title=row["title"],
            research_type=row["research_type"],
            status=row["status"],
            kind=cast(Kind, REQUEST_KIND_FOR_STATUS[row["status"]]),
            registered_year=row["created_at"].year,
            lead=Person(row["owner_user_id"], names.get(row["owner_user_id"], "")),
            outputs=tuple(
                OutputReference(item.id, item.output_type, item.title)
                for item in outputs.get(row["research_work_id"], ())
            ),
        )
        for row in page
    )
    next_cursor = None
    if len(rows) > limit:
        last = page[-1]
        next_cursor = _cursor(last["created_at"], last["research_work_id"])
    return EligibleWorkPage(items=items, next_cursor=next_cursor)


def _recipient_available(
    connection: Connection, user_id: UUID, department_id: UUID, *, now: datetime
) -> bool:
    holders = _available_recipients(now)
    return (
        connection.execute(
            select(holders.c.user_id)
            .where(holders.c.user_id == user_id, holders.c.department_id == department_id)
            .limit(1)
        ).first()
        is not None
    )


def _output_of(
    connection: Connection, research_work_id: UUID, output_id: UUID | None
) -> OutputReference | None:
    if output_id is None:
        return None
    for item in output_summaries(connection, [research_work_id]).get(research_work_id, ()):
        if item.id == output_id:
            return OutputReference(item.id, item.output_type, item.title)
    return None


def _replayed(
    connection: Connection, principal: Principal, key: str, request_id: UUID, action: Action
) -> bool:
    """Whether this key already recorded this action; a key used elsewhere is a conflict."""
    row = connection.execute(
        select(
            collaboration_request_transitions.c.request_id,
            collaboration_request_transitions.c.action,
        ).where(
            collaboration_request_transitions.c.actor_user_id == principal.user_id,
            collaboration_request_transitions.c.idempotency_key == key,
        )
    ).first()
    if row is None:
        return False
    if row.request_id == request_id and row.action == action:
        return True
    raise idempotency_key_reused()


def _record_transition(
    connection: Connection,
    principal: Principal,
    request: RowMapping,
    *,
    action: Action,
    revision_number: int,
    note: str | None,
    key: str,
    now: datetime,
) -> None:
    """Append the transition with its audit record and event, in the caller's transaction."""
    transition_id = uuid4()
    sequence = 1 if action == "REQUESTED" else request["version"] + 1
    from_status = None if action == "REQUESTED" else request["status"]
    to_status = _STATUS_AFTER[action]
    connection.execute(
        collaboration_request_transitions.insert().values(
            id=transition_id,
            request_id=request["id"],
            sequence=sequence,
            action=action,
            from_status=from_status,
            to_status=to_status,
            revision_number=revision_number,
            note=note,
            actor_user_id=principal.user_id,
            actor_role=actor_role(principal),
            idempotency_key=key,
            occurred_at=now,
        )
    )
    record_audit(
        connection,
        action=f"collaboration_request.{action.lower()}",
        resource_type="collaboration_request",
        resource_id=request["id"],
        actor_user_id=principal.user_id,
        actor_role=actor_role(principal),
        occurred_at=now,
        details={
            "research_work_id": str(request["research_work_id"]),
            "kind": request["kind"],
            "transition_id": str(transition_id),
            "sequence": sequence,
            "from_status": from_status,
            "to_status": to_status,
            "revision_number": revision_number,
        },
    )
    notify = (
        request["recipient_user_id"]
        if action in _NOTIFY_RECIPIENT
        else request["requester_user_id"]
    )
    append_outbox_event(
        connection,
        collaboration_event(
            request_id=request["id"],
            transition_id=transition_id,
            sequence=sequence,
            action=action,
            status=to_status,
            kind=request["kind"],
            research_work_id=request["research_work_id"],
            research_output_id=request["research_output_id"],
            department_id=request["department_id"],
            requester_user_id=request["requester_user_id"],
            recipient_user_id=request["recipient_user_id"],
            revision_number=revision_number,
            notify_user_ids=[notify],
            actor=actor_role(principal),
            correlation_id=correlation_id(),
            occurred_at=now,
        ),
        now=now,
    )


def create_request(
    connection: Connection,
    principal: Principal,
    research_work_id: UUID,
    *,
    kind: Kind,
    output_id: UUID | None,
    content: RequestContent,
    idempotency_key: str,
    now: datetime,
) -> tuple[CollaborationRequest, bool]:
    """Send a request, or return the one this key already sent."""
    department = _require_researcher(principal)

    def stored() -> CollaborationRequest | None:
        """The request this key already sent; the key sent something else is a conflict."""
        retry = (
            connection.execute(
                select(collaboration_requests).where(
                    collaboration_requests.c.requester_user_id == principal.user_id,
                    collaboration_requests.c.idempotency_key == idempotency_key,
                )
            )
            .mappings()
            .first()
        )
        if retry is None:
            return None
        first = _revisions(connection, [retry["id"]], only_first=True)[retry["id"]]
        if (
            retry["research_work_id"] == research_work_id
            and retry["kind"] == kind
            and retry["research_output_id"] == output_id
            and (first.summary, first.plan, first.asks_for)
            == (content.summary, content.plan, content.asks_for)
        ):
            return get_request(connection, principal, retry["id"])
        raise idempotency_key_reused()

    existing = stored()
    if existing is not None:
        return existing, False
    if (
        connection.execute(
            select(collaboration_request_transitions.c.id).where(
                collaboration_request_transitions.c.actor_user_id == principal.user_id,
                collaboration_request_transitions.c.idempotency_key == idempotency_key,
            )
        ).first()
        is not None
    ):
        raise idempotency_key_reused()

    target = requestable_work(connection, principal, research_work_id)
    if target is None:
        if work_access(connection, principal, research_work_id, now=now) is not None:
            raise EngagementRuleError(
                "conflict",
                "collaboration_target_ineligible",
                "You take part in this work, so you cannot send a request about it.",
            )
        raise not_found()
    if REQUEST_KIND_FOR_STATUS[target.status] != kind:
        raise EngagementRuleError(
            "conflict",
            "collaboration_kind_ineligible",
            "Active work takes contribution requests, and completed or archived work "
            "takes continuation requests.",
            {"eligible_kind": REQUEST_KIND_FOR_STATUS[target.status]},
        )
    if not _recipient_available(connection, target.owner_user_id, department, now=now):
        raise EngagementRuleError(
            "conflict",
            "collaboration_recipient_unavailable",
            "The lead researcher of this work cannot receive requests at the moment.",
        )
    if output_id is not None and _output_of(connection, research_work_id, output_id) is None:
        raise field_error(
            "collaboration_output_invalid",
            "research_output_id",
            "Choose one of this work's recorded outputs.",
        )
    if (
        connection.execute(
            select(collaboration_requests.c.id).where(
                collaboration_requests.c.requester_user_id == principal.user_id,
                collaboration_requests.c.research_work_id == research_work_id,
                collaboration_requests.c.status.in_(OPEN_STATUSES),
            )
        ).first()
        is not None
    ):
        raise _already_open()

    request_id = uuid4()
    try:
        with connection.begin_nested():
            connection.execute(
                collaboration_requests.insert().values(
                    id=request_id,
                    research_work_id=research_work_id,
                    research_output_id=output_id,
                    department_id=department,
                    kind=kind,
                    requester_user_id=principal.user_id,
                    recipient_user_id=target.owner_user_id,
                    status="PENDING",
                    current_revision=1,
                    clarification_rounds=0,
                    version=1,
                    idempotency_key=idempotency_key,
                    created_at=now,
                    updated_at=now,
                )
            )
    except IntegrityError as error:
        # A concurrent send with the same key committed first: answer with its result.
        existing = stored()
        if existing is not None:
            return existing, False
        raise _already_open() from error
    _insert_revision(connection, principal, request_id, 1, content, now=now)
    request = _locked(connection, request_id)
    _record_transition(
        connection,
        principal,
        request,
        action="REQUESTED",
        revision_number=1,
        note=None,
        key=idempotency_key,
        now=now,
    )
    return get_request(connection, principal, request_id), True


def _already_open() -> EngagementRuleError:
    return EngagementRuleError(
        "conflict",
        "collaboration_request_open",
        "You already have an open request about this work.",
    )


def _insert_revision(
    connection: Connection,
    principal: Principal,
    request_id: UUID,
    number: int,
    content: RequestContent,
    *,
    now: datetime,
) -> None:
    connection.execute(
        collaboration_request_revisions.insert().values(
            id=uuid4(),
            request_id=request_id,
            revision_number=number,
            summary=content.summary,
            plan=content.plan,
            asks_for=content.asks_for,
            created_by=principal.user_id,
            created_at=now,
        )
    )


def _locked(connection: Connection, request_id: UUID) -> RowMapping:
    return (
        connection.execute(
            select(collaboration_requests)
            .where(collaboration_requests.c.id == request_id)
            .with_for_update()
        )
        .mappings()
        .one()
    )


def _visible_locked(connection: Connection, principal: Principal, request_id: UUID) -> RowMapping:
    """The request, locked for a state change, when the principal is one of its parties."""
    row = (
        connection.execute(
            select(collaboration_requests)
            .where(collaboration_requests.c.id == request_id, _party_condition(principal))
            .with_for_update()
        )
        .mappings()
        .first()
    )
    if row is None:
        raise not_found()
    return row


def _advance(
    connection: Connection, request: RowMapping, action: Action, *, now: datetime, **values: Any
) -> None:
    connection.execute(
        update(collaboration_requests)
        .where(collaboration_requests.c.id == request["id"])
        .values(
            status=_STATUS_AFTER[action],
            version=request["version"] + 1,
            updated_at=now,
            **values,
        )
    )


def decide(
    connection: Connection,
    principal: Principal,
    request_id: UUID,
    *,
    decision: Decision,
    revision_number: int,
    note: str | None,
    idempotency_key: str,
    now: datetime,
) -> CollaborationRequest:
    """Accept, decline or ask about the exact revision the recipient read."""
    request = _visible_locked(connection, principal, request_id)
    action = DECISION_ACTION[decision]
    if _replayed(connection, principal, idempotency_key, request_id, action):
        return get_request(connection, principal, request_id)
    if request["recipient_user_id"] != principal.user_id:
        raise EngagementRuleError(
            "forbidden",
            "collaboration_decision_not_permitted",
            "Only the lead researcher who received this request can decide it.",
        )
    if request["status"] == "CLARIFICATION_REQUESTED":
        raise EngagementRuleError(
            "conflict",
            "collaboration_awaiting_clarification",
            "The requester has not answered your question yet.",
        )
    if request["status"] != "PENDING":
        raise _closed()
    if revision_number != request["current_revision"]:
        raise EngagementRuleError(
            "conflict",
            "collaboration_request_changed",
            "The request has changed since you opened it. Read the latest revision first.",
            {"current_revision": request["current_revision"]},
        )
    rounds = request["clarification_rounds"]
    if action == "CLARIFICATION_REQUESTED":
        if note is None:
            raise field_error(
                "collaboration_question_required", "note", "Write the question to ask."
            )
        if rounds >= MAX_CLARIFICATION_ROUNDS:
            raise EngagementRuleError(
                "conflict",
                "collaboration_clarification_limit",
                "You have asked for clarification twice. Accept or decline this request.",
            )
        rounds += 1
    _record_transition(
        connection,
        principal,
        request,
        action=action,
        revision_number=revision_number,
        note=note,
        key=idempotency_key,
        now=now,
    )
    _advance(connection, request, action, now=now, clarification_rounds=rounds)
    return get_request(connection, principal, request_id)


def _closed() -> EngagementRuleError:
    return EngagementRuleError(
        "conflict", "collaboration_request_closed", "This request has already been closed."
    )


def withdraw(
    connection: Connection,
    principal: Principal,
    request_id: UUID,
    *,
    idempotency_key: str,
    now: datetime,
) -> CollaborationRequest:
    """The requester withdraws an open request."""
    request = _visible_locked(connection, principal, request_id)
    if _replayed(connection, principal, idempotency_key, request_id, "WITHDRAWN"):
        return get_request(connection, principal, request_id)
    if request["requester_user_id"] != principal.user_id:
        raise EngagementRuleError(
            "forbidden",
            "collaboration_withdraw_not_permitted",
            "Only the person who sent this request can withdraw it.",
        )
    if request["status"] not in OPEN_STATUSES:
        raise _closed()
    _record_transition(
        connection,
        principal,
        request,
        action="WITHDRAWN",
        revision_number=request["current_revision"],
        note=None,
        key=idempotency_key,
        now=now,
    )
    _advance(connection, request, "WITHDRAWN", now=now)
    return get_request(connection, principal, request_id)


def revise(
    connection: Connection,
    principal: Principal,
    request_id: UUID,
    *,
    content: RequestContent,
    idempotency_key: str,
    now: datetime,
) -> CollaborationRequest:
    """The requester answers a clarification question with a new revision."""
    request = _visible_locked(connection, principal, request_id)
    if _replayed(connection, principal, idempotency_key, request_id, "REVISED"):
        return get_request(connection, principal, request_id)
    if request["requester_user_id"] != principal.user_id:
        raise EngagementRuleError(
            "forbidden",
            "collaboration_revision_not_permitted",
            "Only the person who sent this request can revise it.",
        )
    if request["status"] != "CLARIFICATION_REQUESTED":
        raise EngagementRuleError(
            "conflict",
            "collaboration_revision_not_requested",
            "A request is revised only to answer a clarification question.",
        )
    number = request["current_revision"] + 1
    _insert_revision(connection, principal, request_id, number, content, now=now)
    _record_transition(
        connection,
        principal,
        request,
        action="REVISED",
        revision_number=number,
        note=None,
        key=idempotency_key,
        now=now,
    )
    _advance(connection, request, "REVISED", now=now, current_revision=number)
    return get_request(connection, principal, request_id)


def _revisions(
    connection: Connection, request_ids: Sequence[UUID], *, only_first: bool = False
) -> dict[UUID, Revision]:
    """The current revision of each request, or its first one."""
    if not request_ids:
        return {}
    revisions = collaboration_request_revisions
    if only_first:
        number = revisions.c.revision_number == 1
    else:
        number = revisions.c.revision_number == (
            select(collaboration_requests.c.current_revision)
            .where(collaboration_requests.c.id == revisions.c.request_id)
            .scalar_subquery()
        )
    rows = connection.execute(
        select(revisions).where(revisions.c.request_id.in_(set(request_ids)), number)
    ).mappings()
    return {
        row["request_id"]: Revision(
            number=row["revision_number"],
            summary=row["summary"],
            plan=row["plan"],
            asks_for=row["asks_for"],
            created_at=row["created_at"],
        )
        for row in rows
    }


def _history(connection: Connection, request_id: UUID) -> list[RowMapping]:
    return list(
        connection.execute(
            select(collaboration_request_transitions)
            .where(collaboration_request_transitions.c.request_id == request_id)
            .order_by(collaboration_request_transitions.c.sequence)
        ).mappings()
    )


def _assemble(
    connection: Connection,
    principal: Principal,
    rows: Sequence[RowMapping],
    *,
    with_history: bool,
) -> tuple[CollaborationRequest, ...]:
    ids = [row["id"] for row in rows]
    revisions = _revisions(connection, ids)
    histories = {row["id"]: _history(connection, row["id"]) for row in rows} if with_history else {}
    people = {row["requester_user_id"] for row in rows} | {row["recipient_user_id"] for row in rows}
    people |= {item["actor_user_id"] for history in histories.values() for item in history}
    names = display_names(connection, people)
    outputs = output_summaries(connection, list({row["research_work_id"] for row in rows}))
    assembled: list[CollaborationRequest] = []
    for row in rows:
        work = work_scope(connection, row["research_work_id"])
        assert work is not None
        output = next(
            (
                OutputReference(item.id, item.output_type, item.title)
                for item in outputs.get(row["research_work_id"], ())
                if item.id == row["research_output_id"]
            ),
            None,
        )
        received = row["recipient_user_id"] == principal.user_id
        status = cast(Status, row["status"])
        deciding = received and status == "PENDING"
        sending = not received
        assembled.append(
            CollaborationRequest(
                id=row["id"],
                kind=cast(Kind, row["kind"]),
                status=status,
                direction="RECEIVED" if received else "SENT",
                research_work_id=row["research_work_id"],
                work_title=work.title,
                research_type=work.research_type,
                output=output,
                requester=Person(row["requester_user_id"], names.get(row["requester_user_id"], "")),
                recipient=Person(row["recipient_user_id"], names.get(row["recipient_user_id"], "")),
                revision=revisions[row["id"]],
                clarification_rounds=row["clarification_rounds"],
                created_at=row["created_at"],
                updated_at=row["updated_at"],
                history=tuple(
                    Transition(
                        sequence=item["sequence"],
                        action=cast(Action, item["action"]),
                        from_status=cast(Status | None, item["from_status"]),
                        to_status=cast(Status, item["to_status"]),
                        revision_number=item["revision_number"],
                        note=item["note"],
                        actor=Person(item["actor_user_id"], names.get(item["actor_user_id"], "")),
                        occurred_at=item["occurred_at"],
                    )
                    for item in histories.get(row["id"], [])
                ),
                can_decide=deciding,
                can_request_clarification=deciding
                and row["clarification_rounds"] < MAX_CLARIFICATION_ROUNDS,
                can_withdraw=sending and status in OPEN_STATUSES,
                can_revise=sending and status == "CLARIFICATION_REQUESTED",
            )
        )
    return tuple(assembled)


def get_request(
    connection: Connection, principal: Principal, request_id: UUID
) -> CollaborationRequest:
    """One request with its full history, for one of its two parties."""
    row = (
        connection.execute(
            select(collaboration_requests).where(
                collaboration_requests.c.id == request_id, _party_condition(principal)
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        raise not_found()
    return _assemble(connection, principal, [row], with_history=True)[0]


def _count(connection: Connection, *conditions: ColumnElement[bool]) -> int:
    return connection.execute(
        select(func.count()).select_from(collaboration_requests).where(*conditions)
    ).scalar_one()


def inbox(
    connection: Connection,
    principal: Principal,
    *,
    box: Box,
    research_work_id: UUID | None = None,
    cursor: str | None,
    limit: int,
    now: datetime,
) -> Inbox:
    """The requests the principal sent or received, newest first."""
    _require_researcher(principal)
    base = [_party_condition(principal)]
    if research_work_id is not None:
        base.append(collaboration_requests.c.research_work_id == research_work_id)
    received = collaboration_requests.c.recipient_user_id == principal.user_id
    sent = collaboration_requests.c.requester_user_id == principal.user_id
    counts = InboxCounts(
        all=_count(connection, *base),
        received=_count(connection, *base, received),
        sent=_count(connection, *base, sent),
        needs_decision=_count(
            connection, *base, received, collaboration_requests.c.status == "PENDING"
        ),
    )
    if (
        research_work_id is not None
        and counts.all == 0
        and work_access(connection, principal, research_work_id, now=now) is None
        and requestable_work(connection, principal, research_work_id) is None
    ):
        raise not_found()
    conditions = list(base)
    if box == "received":
        conditions.append(received)
    elif box == "sent":
        conditions.append(sent)
    if cursor is not None:
        after_time, after_id = _read_cursor(cursor)
        conditions.append(
            or_(
                collaboration_requests.c.created_at < after_time,
                and_(
                    collaboration_requests.c.created_at == after_time,
                    collaboration_requests.c.id < after_id,
                ),
            )
        )
    rows = list(
        connection.execute(
            select(collaboration_requests)
            .where(*conditions)
            .order_by(
                collaboration_requests.c.created_at.desc(), collaboration_requests.c.id.desc()
            )
            .limit(limit + 1)
        ).mappings()
    )
    page = rows[:limit]
    next_cursor = None
    if len(rows) > limit:
        next_cursor = _cursor(page[-1]["created_at"], page[-1]["id"])
    return Inbox(
        counts=counts,
        items=_assemble(connection, principal, page, with_history=False),
        next_cursor=next_cursor,
    )

"""Faculty-scoped, immutable-after-validation StandardProfile versions."""

from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, cast
from uuid import UUID, uuid4

from sqlalchemy import Connection, func, select, update
from sqlalchemy.exc import IntegrityError

from app.governance_audit.public import record_audit
from app.identity.public import Capability, Principal
from app.organization.public import get_department
from app.quality_integrity.tables import (
    standard_activations,
    standard_profiles,
    standard_versions,
)

# Range rules (RM-107): an optional minimum and maximum. Their severity follows from
# which limit is crossed (below the minimum is an error, above the maximum a warning), so
# they take no severity of their own.
RANGE_TYPES = frozenset(
    {"PDF_PAGE_COUNT", "ABSTRACT_WORD_COUNT", "KEYWORD_COUNT", "MAIN_TEXT_WORD_COUNT"}
)
RULE_TYPES = (
    frozenset({"REQUIRED_SECTION", "MIN_REFERENCE_COUNT", "MAX_PDF_PAGE_COUNT"}) | RANGE_TYPES
)
SEVERITIES = frozenset({"INFO", "WARNING", "ERROR"})
RANGE_MAXIMUM = 1_000_000
ALTERNATIVES_MAXIMUM = 10


class StandardRuleError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


@dataclass(frozen=True, slots=True)
class Activation:
    id: UUID
    effective_at: datetime
    rationale: str
    activated_at: datetime


@dataclass(frozen=True, slots=True)
class StandardVersion:
    id: UUID
    profile_id: UUID
    faculty_id: UUID
    research_type: str
    submission_requirement_code: str
    version_number: int
    status: str
    rules_schema_version: int
    rules: tuple[dict[str, Any], ...]
    created_by: UUID
    created_at: datetime
    updated_at: datetime
    validated_by: UUID | None
    validated_at: datetime | None
    activation: Activation | None = None


def _require_manager(principal: Principal, faculty_id: UUID) -> None:
    role = principal.active_role
    if (
        role is None
        or not principal.can(Capability.WORKSPACE_FACULTY)
        or role.scope.faculty_id != faculty_id
    ):
        raise StandardRuleError(403, "forbidden", "Your active role cannot manage these standards.")


def _validate_rules(rules: list[dict[str, Any]], schema_version: int) -> None:
    if schema_version != 1:
        raise StandardRuleError(422, "unsupported_rules_schema", "Use rules schema version 1.")
    if not 1 <= len(rules) <= 100:
        raise StandardRuleError(422, "invalid_rules", "Provide between 1 and 100 rules.")
    identifiers: set[str] = set()
    for rule in rules:
        identifier = rule.get("id")
        kind = rule.get("type")
        if not isinstance(identifier, str) or not 1 <= len(identifier) <= 100:
            raise StandardRuleError(422, "invalid_rules", "Every rule needs a stable identifier.")
        if identifier in identifiers:
            raise StandardRuleError(422, "invalid_rules", "Rule identifiers must be unique.")
        identifiers.add(identifier)
        if kind in RANGE_TYPES:
            if not isinstance(rule.get("title"), str) or not 1 <= len(rule["title"]) <= 200:
                raise StandardRuleError(422, "invalid_rules", "Every rule needs a title.")
            _validate_range(rule)
            continue
        if kind not in RULE_TYPES or rule.get("severity") not in SEVERITIES:
            raise StandardRuleError(
                422, "invalid_rules", "Every rule must use an allowlisted type and severity."
            )
        if not isinstance(rule.get("title"), str) or not 1 <= len(rule["title"]) <= 200:
            raise StandardRuleError(422, "invalid_rules", "Every rule needs a title.")
        keys = set(rule)
        common = {"id", "type", "severity", "title"}
        if kind == "REQUIRED_SECTION":
            keys.discard("alternatives")
            _validate_alternatives(rule.get("alternatives", []))
        expected = {
            "REQUIRED_SECTION": common | {"section_title"},
            "MIN_REFERENCE_COUNT": common | {"minimum"},
            "MAX_PDF_PAGE_COUNT": common | {"maximum"},
        }[kind]
        if keys != expected:
            raise StandardRuleError(
                422, "invalid_rules", "Rule fields must match the versioned schema."
            )
        parameter = rule.get(
            "section_title"
            if kind == "REQUIRED_SECTION"
            else "minimum"
            if kind == "MIN_REFERENCE_COUNT"
            else "maximum"
        )
        if kind == "REQUIRED_SECTION":
            if not isinstance(parameter, str) or not 1 <= len(parameter) <= 200:
                raise StandardRuleError(422, "invalid_rules", "A required section needs a title.")
        elif (
            not isinstance(parameter, int)
            or isinstance(parameter, bool)
            or not 0 <= parameter <= 10000
        ):
            raise StandardRuleError(
                422, "invalid_rules", "Numeric rule limits must be between 0 and 10000."
            )


def _validate_alternatives(alternatives: object) -> None:
    """Other titles a required section may have, such as "Related Work" (RM-107)."""
    items: list[object] = (
        list(cast(list[object], alternatives)) if isinstance(alternatives, list) else []
    )
    if (
        not isinstance(alternatives, list)
        or len(items) > ALTERNATIVES_MAXIMUM
        or any(not isinstance(item, str) or not 1 <= len(item) <= 200 for item in items)
    ):
        raise StandardRuleError(
            422,
            "invalid_rules",
            f"A required section may list up to {ALTERNATIVES_MAXIMUM} other titles.",
        )


def _validate_range(rule: dict[str, Any]) -> None:
    limits = set(rule) - {"id", "type", "title"}
    if not limits or not limits <= {"minimum", "maximum"}:
        raise StandardRuleError(
            422,
            "invalid_rules",
            "A range rule needs a minimum, a maximum or both, and no other fields.",
        )
    for name in limits:
        value = rule[name]
        if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= RANGE_MAXIMUM:
            raise StandardRuleError(
                422,
                "invalid_rules",
                f"Range limits must be whole numbers between 0 and {RANGE_MAXIMUM:,}.",
            )
    if limits == {"minimum", "maximum"} and rule["minimum"] > rule["maximum"]:
        raise StandardRuleError(
            422, "invalid_rules", "A range's minimum can't be above its maximum."
        )


def _version_statement():
    return select(
        standard_versions,
        standard_profiles.c.faculty_id,
        standard_profiles.c.research_type,
        standard_profiles.c.submission_requirement_code,
    ).join(standard_profiles, standard_profiles.c.id == standard_versions.c.profile_id)


def _to_version(row: Any) -> StandardVersion:
    return StandardVersion(
        id=row["id"],
        profile_id=row["profile_id"],
        faculty_id=row["faculty_id"],
        research_type=row["research_type"],
        submission_requirement_code=row["submission_requirement_code"],
        version_number=row["version_number"],
        status=row["status"],
        rules_schema_version=row["rules_schema_version"],
        rules=tuple(dict(rule) for rule in row["rules"]),
        created_by=row["created_by"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        validated_by=row["validated_by"],
        validated_at=row["validated_at"],
    )


def get_version(
    connection: Connection, version_id: UUID, *, lock: bool = False
) -> StandardVersion | None:
    statement = _version_statement().where(standard_versions.c.id == version_id)
    if lock:
        statement = statement.with_for_update()
    row = connection.execute(statement).mappings().first()
    return None if row is None else _to_version(row)


def create_profile(
    connection: Connection,
    principal: Principal,
    *,
    faculty_id: UUID,
    research_type: str,
    requirement_code: str,
    rules_schema_version: int,
    rules: list[dict[str, Any]],
    now: datetime,
) -> StandardVersion:
    _require_manager(principal, faculty_id)
    _validate_rules(rules, rules_schema_version)
    profile_id, version_id = uuid4(), uuid4()
    try:
        with connection.begin_nested():
            connection.execute(
                standard_profiles.insert().values(
                    id=profile_id,
                    faculty_id=faculty_id,
                    research_type=research_type,
                    submission_requirement_code=requirement_code,
                    created_by=principal.user_id,
                    created_at=now,
                )
            )
            connection.execute(
                standard_versions.insert().values(
                    id=version_id,
                    profile_id=profile_id,
                    version_number=1,
                    status="DRAFT",
                    rules_schema_version=rules_schema_version,
                    rules=rules,
                    created_by=principal.user_id,
                    created_at=now,
                    updated_at=now,
                    validated_by=None,
                    validated_at=None,
                )
            )
    except IntegrityError as error:
        raise StandardRuleError(
            409, "standard_scope_exists", "A standard already exists for this exact scope."
        ) from error
    record_audit(
        connection,
        action="standard_version.drafted",
        resource_type="standard_version",
        resource_id=version_id,
        actor_user_id=principal.user_id,
        actor_role=principal.active_role.role_code if principal.active_role else None,
        occurred_at=now,
        details={"profile_id": str(profile_id), "version": 1},
    )
    created = get_version(connection, version_id)
    assert created is not None
    return created


def list_versions(
    connection: Connection, principal: Principal, faculty_id: UUID
) -> list[StandardVersion]:
    role = principal.active_role
    department = (
        get_department(connection, role.scope.department_id)
        if role is not None and role.scope.department_id is not None
        else None
    )
    in_faculty = role is not None and (
        role.scope.faculty_id == faculty_id
        or (department is not None and department.faculty_id == faculty_id)
    )
    if not in_faculty:
        raise StandardRuleError(404, "not_found", "The standards were not found.")
    assert role is not None
    manager = principal.can(Capability.WORKSPACE_FACULTY) and role.scope.faculty_id == faculty_id
    statement = _version_statement().where(standard_profiles.c.faculty_id == faculty_id)
    if not manager:
        statement = statement.where(
            standard_versions.c.status == "VALIDATED",
            standard_versions.c.id.in_(select(standard_activations.c.standard_version_id)),
        )
    versions = [
        _to_version(row)
        for row in connection.execute(
            statement.order_by(
                standard_profiles.c.research_type,
                standard_profiles.c.submission_requirement_code,
                standard_versions.c.version_number.desc(),
            )
        ).mappings()
    ]
    activations = {
        row["standard_version_id"]: Activation(
            id=row["id"],
            effective_at=row["effective_at"],
            rationale=row["rationale"],
            activated_at=row["activated_at"],
        )
        for row in connection.execute(
            select(standard_activations).where(
                standard_activations.c.standard_version_id.in_([item.id for item in versions])
            )
        ).mappings()
    }
    return [replace(item, activation=activations.get(item.id)) for item in versions]


def revise_draft(
    connection: Connection,
    principal: Principal,
    version_id: UUID,
    *,
    rules_schema_version: int,
    rules: list[dict[str, Any]],
    now: datetime,
) -> StandardVersion:
    current = get_version(connection, version_id, lock=True)
    if current is None:
        raise StandardRuleError(404, "not_found", "The standard version was not found.")
    _require_manager(principal, current.faculty_id)
    if current.status != "DRAFT":
        raise StandardRuleError(
            409, "standard_version_frozen", "Validated standard versions are immutable."
        )
    _validate_rules(rules, rules_schema_version)
    connection.execute(
        update(standard_versions)
        .where(standard_versions.c.id == version_id)
        .values(rules_schema_version=rules_schema_version, rules=rules, updated_at=now)
    )
    record_audit(
        connection,
        action="standard_version.draft_updated",
        resource_type="standard_version",
        resource_id=version_id,
        actor_user_id=principal.user_id,
        actor_role=principal.active_role.role_code if principal.active_role else None,
        occurred_at=now,
        details={"profile_id": str(current.profile_id), "version": current.version_number},
    )
    result = get_version(connection, version_id)
    assert result is not None
    return result


def validate_version(
    connection: Connection, principal: Principal, version_id: UUID, *, now: datetime
) -> StandardVersion:
    current = get_version(connection, version_id, lock=True)
    if current is None:
        raise StandardRuleError(404, "not_found", "The standard version was not found.")
    _require_manager(principal, current.faculty_id)
    if current.status != "DRAFT":
        raise StandardRuleError(
            409, "standard_version_frozen", "This standard version is already frozen."
        )
    _validate_rules(list(current.rules), current.rules_schema_version)
    connection.execute(
        update(standard_versions)
        .where(standard_versions.c.id == version_id)
        .values(
            status="VALIDATED", validated_by=principal.user_id, validated_at=now, updated_at=now
        )
    )
    record_audit(
        connection,
        action="standard_version.validated",
        resource_type="standard_version",
        resource_id=version_id,
        actor_user_id=principal.user_id,
        actor_role=principal.active_role.role_code if principal.active_role else None,
        occurred_at=now,
        details={"profile_id": str(current.profile_id), "version": current.version_number},
    )
    result = get_version(connection, version_id)
    assert result is not None
    return result


def activate_version(
    connection: Connection,
    principal: Principal,
    version_id: UUID,
    *,
    effective_at: datetime,
    rationale: str,
    now: datetime,
) -> UUID:
    current = get_version(connection, version_id, lock=True)
    if current is None:
        raise StandardRuleError(404, "not_found", "The standard version was not found.")
    _require_manager(principal, current.faculty_id)
    if current.status != "VALIDATED":
        raise StandardRuleError(
            409, "standard_not_validated", "Validate this version before activation."
        )
    if effective_at < now:
        raise StandardRuleError(
            422, "backdated_activation", "The effective time cannot be in the past."
        )
    latest = connection.execute(
        select(func.max(standard_activations.c.effective_at)).where(
            standard_activations.c.profile_id == current.profile_id
        )
    ).scalar_one()
    if latest is not None and effective_at <= latest:
        raise StandardRuleError(
            409,
            "activation_not_monotonic",
            "The effective time must follow every earlier activation in this scope.",
        )
    activation_id = uuid4()
    try:
        connection.execute(
            standard_activations.insert().values(
                id=activation_id,
                profile_id=current.profile_id,
                standard_version_id=current.id,
                effective_at=effective_at,
                rationale=rationale,
                activated_by=principal.user_id,
                activated_at=now,
            )
        )
    except IntegrityError as error:
        raise StandardRuleError(
            409, "standard_already_activated", "This standard version is already activated."
        ) from error
    record_audit(
        connection,
        action="standard_version.activated",
        resource_type="standard_version",
        resource_id=version_id,
        actor_user_id=principal.user_id,
        actor_role=principal.active_role.role_code if principal.active_role else None,
        occurred_at=now,
        details={
            "activation_id": str(activation_id),
            "effective_at": effective_at.isoformat(),
            "rationale": rationale,
        },
    )
    return activation_id


def create_next_version(
    connection: Connection, principal: Principal, profile_id: UUID, *, now: datetime
) -> StandardVersion:
    profile = (
        connection.execute(
            select(standard_profiles).where(standard_profiles.c.id == profile_id).with_for_update()
        )
        .mappings()
        .first()
    )
    if profile is None:
        raise StandardRuleError(404, "not_found", "The standard profile was not found.")
    _require_manager(principal, profile["faculty_id"])
    latest = (
        connection.execute(
            _version_statement()
            .where(standard_versions.c.profile_id == profile_id)
            .order_by(standard_versions.c.version_number.desc())
            .limit(1)
        )
        .mappings()
        .one()
    )
    if latest["status"] == "DRAFT":
        raise StandardRuleError(
            409, "draft_exists", "Finish the current draft before creating another version."
        )
    version_id = uuid4()
    connection.execute(
        standard_versions.insert().values(
            id=version_id,
            profile_id=profile_id,
            version_number=latest["version_number"] + 1,
            status="DRAFT",
            rules_schema_version=latest["rules_schema_version"],
            rules=latest["rules"],
            created_by=principal.user_id,
            created_at=now,
            updated_at=now,
            validated_by=None,
            validated_at=None,
        )
    )
    record_audit(
        connection,
        action="standard_version.drafted",
        resource_type="standard_version",
        resource_id=version_id,
        actor_user_id=principal.user_id,
        actor_role=principal.active_role.role_code if principal.active_role else None,
        occurred_at=now,
        details={"profile_id": str(profile_id), "version": latest["version_number"] + 1},
    )
    result = get_version(connection, version_id)
    assert result is not None
    return result


__all__ = [
    "Activation",
    "StandardRuleError",
    "StandardVersion",
    "activate_version",
    "create_next_version",
    "create_profile",
    "get_version",
    "list_versions",
    "revise_draft",
    "validate_version",
]

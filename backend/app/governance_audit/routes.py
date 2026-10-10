from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Engine

from app.governance_audit.schemas import AuditRecordPage
from app.governance_audit.search import search_audit_records
from app.identity.public import Principal, database_engine, require_principal

router = APIRouter()


@router.get("/audit-records", response_model=AuditRecordPage)
def audit_search(
    principal: Annotated[Principal, Depends(require_principal)],
    engine: Annotated[Engine, Depends(database_engine)],
    action: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
    target_type: Annotated[str | None, Query(min_length=1, max_length=50)] = None,
    target_id: UUID | None = None,
    actor_user_id: UUID | None = None,
    actor_role: Annotated[str | None, Query(min_length=1, max_length=50)] = None,
    actor_name: Annotated[str | None, Query(min_length=1, max_length=200)] = None,
    correlation_id: Annotated[str | None, Query(min_length=1, max_length=64)] = None,
    occurred_from: datetime | None = None,
    occurred_to: datetime | None = None,
    result: Annotated[str | None, Query(min_length=1, max_length=50)] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 50,
) -> AuditRecordPage:
    with engine.connect() as connection:
        items, total = search_audit_records(
            connection,
            principal,
            action=action,
            target_type=target_type,
            target_id=target_id,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            actor_name=actor_name,
            correlation_id=correlation_id,
            occurred_from=occurred_from,
            occurred_to=occurred_to,
            result=result,
            page=page,
            page_size=page_size,
        )
    return AuditRecordPage(items=items, page=page, page_size=page_size, total=total)

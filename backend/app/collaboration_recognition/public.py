"""Public visibility contracts for collaboration-owned records."""

from uuid import UUID

from sqlalchemy import Connection, or_, select

from app.collaboration_recognition.tables import collaboration_requests
from app.identity.public import Capability, Principal


def collaboration_request_visible(
    connection: Connection, principal: Principal, request_id: UUID
) -> bool:
    """Whether the active researcher role is a party to this request in its department."""
    role = principal.active_role
    if (
        role is None
        or role.scope.department_id is None
        or not principal.can(Capability.WORKSPACE_RESEARCH)
    ):
        return False
    return (
        connection.execute(
            select(collaboration_requests.c.id).where(
                collaboration_requests.c.id == request_id,
                collaboration_requests.c.department_id == role.scope.department_id,
                or_(
                    collaboration_requests.c.requester_user_id == principal.user_id,
                    collaboration_requests.c.recipient_user_id == principal.user_id,
                ),
            )
        ).scalar_one_or_none()
        is not None
    )

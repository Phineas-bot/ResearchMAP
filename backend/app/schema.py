"""The complete authoritative schema: every module's tables on the shared metadata.

Alembic and schema-drift tests import this module so no table is left unregistered.
"""

from app.collaboration_recognition import tables as collaboration_recognition_tables
from app.documents_submissions import tables as documents_submissions_tables
from app.governance_audit import tables as governance_audit_tables
from app.identity import tables as identity_tables
from app.imports import tables as imports_tables
from app.notifications import tables as notification_tables
from app.organization import tables as organization_tables
from app.publication import tables as publication_tables
from app.quality_integrity import tables as quality_integrity_tables
from app.research_knowledge import tables as research_knowledge_tables
from app.research_lifecycle import tables as research_lifecycle_tables
from app.review_supervision import tables as review_supervision_tables
from app.system import work as system_work
from app.system.database import metadata

REGISTERED_TABLE_MODULES = (
    collaboration_recognition_tables,
    documents_submissions_tables,
    governance_audit_tables,
    notification_tables,
    identity_tables,
    imports_tables,
    organization_tables,
    publication_tables,
    quality_integrity_tables,
    research_knowledge_tables,
    research_lifecycle_tables,
    review_supervision_tables,
    system_work,
)

__all__ = ["REGISTERED_TABLE_MODULES", "metadata"]

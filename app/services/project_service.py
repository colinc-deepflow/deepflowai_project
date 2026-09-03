from sqlalchemy.orm import selectinload

from app.db import SessionLocal
from app.models import Project


def list_projects():
    """
    Every enquiry, newest first, ready to render.

    The conversations are loaded up front on purpose. This function closes its
    session before returning, so the Project objects the template receives are
    detached: reaching for a relationship at render time would raise
    DetachedInstanceError rather than quietly fetching it. Eager-loading here is
    also what stops the enquiry page firing one extra query per row.
    """
    session = SessionLocal()
    try:
        return (
            session.query(Project)
            .options(selectinload(Project.ai_conversations))
            .order_by(Project.created_at.desc())
            .all()
        )
    finally:
        session.close()

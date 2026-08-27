from app.db import SessionLocal
from app.models import Project

def list_projects():
    session = SessionLocal()
    try:
        return session.query(Project).order_by(Project.created_at.desc()).all()
    finally:
        session.close()

def create_project(name, client=None, description=None, status="new"):
    session = SessionLocal()
    try:
        project = Project(
            name=name,
            client=client,
            description=description,
            status=status,
        )
        session.add(project)
        session.commit()
        session.refresh(project)
        return project
    finally:
        session.close()

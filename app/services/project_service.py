from app.db import SessionLocal
from app.models import Project

def list_projects():
    session = SessionLocal()
    try:
        return session.query(Project).order_by(Project.created_at.desc()).all()
    finally:
        session.close()


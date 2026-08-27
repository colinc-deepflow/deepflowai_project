from app.db import engine, Base
from app.models import Client, Contact, Project, ProjectDocument, ProjectActivity

print("Creating tables...")
Base.metadata.create_all(bind=engine)
print("Done.")

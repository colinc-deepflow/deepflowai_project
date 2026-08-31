from app.db import engine, Base
from app.models import (
    User, UserPasskey, WebAuthnChallenge, AccountRecoveryRequest,
    Contact, Project, ProjectNote, Reminder, Document, Task,
    Workflow, Integration, ActivityLog, AIConversation, ContentItem, AgentRun,
)

print("Creating tables...")
Base.metadata.create_all(bind=engine)
print("Done.")

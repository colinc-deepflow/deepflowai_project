# app/models.py

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
)
from sqlalchemy.dialects.mysql import JSON, MEDIUMTEXT
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func

from app.db import Base

# =====================================================
# USERS & AUTHENTICATION
# =====================================================

# Used to keep failed sign-ins for unknown addresses the same cost as real
# ones. Never matches any password a person could type.
_DUMMY_PASSWORD_HASH = generate_password_hash("not-a-real-password-" + "x" * 24)


class User(UserMixin, Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)

    role: Mapped[str | None] = mapped_column(String(50), default="user")

    avatar_url: Mapped[str | None] = mapped_column(String(500), nullable=True)

    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    email_verified: Mapped[bool] = mapped_column(Boolean, default=False)

    # Passkey-first authentication
    passkeys_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    passkeys_required: Mapped[bool] = mapped_column(Boolean, default=False)
    passkey_enrolled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    last_login_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.current_timestamp(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
    )

    __table_args__ = (
        CheckConstraint(
            "role IN ('admin', 'manager', 'user')",
            name="ck_users_role",
        ),
    )

    projects: Mapped[list[Project]] = relationship(
        "Project",
        back_populates="user",
        passive_deletes=True,
    )

    passkeys: Mapped[list[UserPasskey]] = relationship(
        "UserPasskey",
        back_populates="user",
        cascade="all, delete-orphan",
    )

    webauthn_challenges: Mapped[list[WebAuthnChallenge]] = relationship(
        "WebAuthnChallenge",
        back_populates="user",
        cascade="all, delete-orphan",
    )

    recovery_requests: Mapped[list[AccountRecoveryRequest]] = relationship(
        "AccountRecoveryRequest",
        foreign_keys="AccountRecoveryRequest.user_id",
        back_populates="user",
    )

    reviewed_recovery_requests: Mapped[list[AccountRecoveryRequest]] = relationship(
        "AccountRecoveryRequest",
        foreign_keys="AccountRecoveryRequest.reviewed_by_user_id",
        back_populates="reviewer",
    )

    agent_runs: Mapped[list[AgentRun]] = relationship(
        "AgentRun",
        back_populates="user",
        passive_deletes=True,
    )

    # ---- passwords -------------------------------------------------------

    def set_password(self, password: str) -> None:
        """Store a salted hash. The plain password is never persisted."""
        if not password or len(password) < 12:
            raise ValueError("Password must be at least 12 characters.")

        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        if not self.password_hash:
            return False

        return check_password_hash(self.password_hash, password or "")

    @staticmethod
    def verify_password_for(user: "User | None", password: str) -> bool:
        """
        Check a password whether or not the user exists.

        When the address is unknown this still runs one hash comparison against
        a dummy value, so a sign-in attempt takes the same time either way and
        cannot be used to discover which email addresses are registered.
        """
        if user is None:
            check_password_hash(_DUMMY_PASSWORD_HASH, password or "")
            return False

        return user.check_password(password)

    def __repr__(self) -> str:
        return f"<User id={self.id} email={self.email!r} role={self.role!r}>"


class UserPasskey(Base):
    __tablename__ = "user_passkeys"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )

    credential_id: Mapped[bytes] = mapped_column(
        LargeBinary(512),
        unique=True,
        nullable=False,
    )
    credential_public_key: Mapped[bytes] = mapped_column(
        LargeBinary,
        nullable=False,
    )

    sign_count: Mapped[int] = mapped_column(BigInteger, default=0)

    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    transports: Mapped[dict[str, Any] | list[str] | None] = mapped_column(JSON, nullable=True)

    aaguid: Mapped[str | None] = mapped_column(String(36), nullable=True)

    backed_up: Mapped[bool] = mapped_column(Boolean, default=False)
    backup_eligible: Mapped[bool] = mapped_column(Boolean, default=False)

    last_used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.current_timestamp(),
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    user: Mapped[User] = relationship(
        "User",
        back_populates="passkeys",
    )

    def __repr__(self) -> str:
        return f"<UserPasskey id={self.id} user_id={self.user_id} name={self.name!r}>"


class WebAuthnChallenge(Base):
    __tablename__ = "webauthn_challenges"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
    )

    challenge: Mapped[bytes] = mapped_column(LargeBinary(255), nullable=False)
    challenge_type: Mapped[str] = mapped_column(String(50), nullable=False)

    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.current_timestamp(),
    )

    __table_args__ = (
        CheckConstraint(
            "challenge_type IN ('registration', 'authentication')",
            name="ck_webauthn_challenge_type",
        ),
    )

    user: Mapped[User | None] = relationship(
        "User",
        back_populates="webauthn_challenges",
    )

    def __repr__(self) -> str:
        return (
            f"<WebAuthnChallenge id={self.id} "
            f"user_id={self.user_id} type={self.challenge_type!r}>"
        )


class AccountRecoveryRequest(Base):
    __tablename__ = "account_recovery_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    email: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str | None] = mapped_column(String(50), default="pending")

    reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    reviewed_by_user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.current_timestamp(),
    )

    user: Mapped[User | None] = relationship(
        "User",
        foreign_keys=[user_id],
        back_populates="recovery_requests",
    )

    reviewer: Mapped[User | None] = relationship(
        "User",
        foreign_keys=[reviewed_by_user_id],
        back_populates="reviewed_recovery_requests",
    )

    def __repr__(self) -> str:
        return f"<AccountRecoveryRequest id={self.id} email={self.email!r} status={self.status!r}>"


# =====================================================
# CORE BUSINESS ENTITIES
# =====================================================

class Project(Base):
    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    contact_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("contacts.id", ondelete="SET NULL"),
        nullable=True,
    )

    project_name: Mapped[str] = mapped_column(String(255), nullable=False)

    client_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    client_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    client_phone: Mapped[str | None] = mapped_column(String(50), nullable=True)

    business_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    team_size: Mapped[str | None] = mapped_column(String(50), nullable=True)
    industry: Mapped[str | None] = mapped_column(String(255), nullable=True)
    call_consent: Mapped[bool] = mapped_column(Boolean, default=False)

    # What the business already runs, and whether they want to keep it.
    #
    # A client on Xero and ServiceM8 who wants AI added needs a completely
    # different answer from one who wants replacing. Without these two the
    # triage agent has to guess, and it guesses "new build" every time.
    # none_as_null so an unanswered question is a real SQL NULL rather than the
    # JSON text "null". Without it "WHERE current_software IS NULL" silently
    # matches nothing, which is a nasty thing to discover from a report.
    current_software: Mapped[dict[str, Any] | list[Any] | None] = mapped_column(
        JSON(none_as_null=True), nullable=True
    )
    system_intent: Mapped[str | None] = mapped_column(String(50), nullable=True)

    # The numbers that turn an enquiry into something you can actually price.
    #
    # Everything else the chat produces is prose: a summary, a list of pain
    # points, a next action. None of it answers "how many a week?" or "how many
    # hours does that cost you?", which are the first two questions anyone asks
    # before quoting a build. This holds those answers under named keys so they
    # can be shown, emailed and forwarded rather than buried in a transcript.
    #
    # One JSON column rather than six String columns on purpose: it is one
    # migration to run against the live database instead of six, and the
    # allowed keys are pinned down in code (see normalise_discovery) so it
    # behaves like a fixed set of fields rather than a junk drawer. The values
    # stay free text - a client says "about 20, more in summer", and rounding
    # that to an integer throws away the useful half of the sentence.
    discovery: Mapped[dict[str, Any] | None] = mapped_column(
        JSON(none_as_null=True), nullable=True
    )

    challenges: Mapped[dict[str, Any] | list[Any] | None] = mapped_column(JSON, nullable=True)
    enquiry_sources: Mapped[dict[str, Any] | list[Any] | None] = mapped_column(JSON, nullable=True)

    admin_method: Mapped[str | None] = mapped_column(String(255), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    status: Mapped[str | None] = mapped_column(String(50), default="new")
    priority: Mapped[str | None] = mapped_column(String(50), default="medium")

    ai_status: Mapped[str | None] = mapped_column(String(255), nullable=True)
    ai_priority_score: Mapped[int | None] = mapped_column(Integer, default=0)
    ai_next_action: Mapped[str | None] = mapped_column(Text, nullable=True)

    revenue_value: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), default=0)
    lead_score: Mapped[int | None] = mapped_column(Integer, default=0)

    folder_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    documents_generated: Mapped[int | None] = mapped_column(Integer, default=0)

    last_contact_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    conversion_status: Mapped[str | None] = mapped_column(String(100), nullable=True)

    archived: Mapped[bool] = mapped_column(Boolean, default=False)

    project_plan: Mapped[dict[str, Any] | list[Any] | None] = mapped_column(JSON, nullable=True)

    submitted_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.current_timestamp(),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.current_timestamp(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('new', 'in_progress', 'completed')",
            name="ck_projects_status",
        ),
        CheckConstraint(
            "priority IN ('low', 'medium', 'high')",
            name="ck_projects_priority",
        ),
        CheckConstraint(
            "ai_priority_score >= 0 AND ai_priority_score <= 100",
            name="ck_projects_ai_priority_score",
        ),
    )

    user: Mapped[User | None] = relationship(
        "User",
        back_populates="projects",
    )

    project_notes: Mapped[list[ProjectNote]] = relationship(
        "ProjectNote",
        back_populates="project",
        cascade="all, delete-orphan",
    )

    reminders: Mapped[list[Reminder]] = relationship(
        "Reminder",
        back_populates="project",
        cascade="all, delete-orphan",
    )

    documents: Mapped[list[Document]] = relationship(
        "Document",
        back_populates="project",
        cascade="all, delete-orphan",
    )

    tasks: Mapped[list[Task]] = relationship(
        "Task",
        back_populates="project",
        cascade="all, delete-orphan",
    )

    workflows: Mapped[list[Workflow]] = relationship(
        "Workflow",
        back_populates="project",
        cascade="all, delete-orphan",
    )

    integrations: Mapped[list[Integration]] = relationship(
        "Integration",
        back_populates="project",
        cascade="all, delete-orphan",
    )

    activity_logs: Mapped[list[ActivityLog]] = relationship(
        "ActivityLog",
        back_populates="project",
        passive_deletes=True,
    )

    ai_conversations: Mapped[list[AIConversation]] = relationship(
        "AIConversation",
        back_populates="project",
        cascade="all, delete-orphan",
    )

    content_items: Mapped[list[ContentItem]] = relationship(
        "ContentItem",
        back_populates="project",
        cascade="all, delete-orphan",
    )

    contact: Mapped[Contact | None] = relationship(
        "Contact",
        back_populates="projects",
    )

    def __repr__(self) -> str:
        return f"<Project id={self.id} project_name={self.project_name!r}>"


class ProjectNote(Base):
    __tablename__ = "project_notes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    project_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )

    user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    content: Mapped[str] = mapped_column(Text, nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.current_timestamp(),
    )

    project: Mapped[Project] = relationship(
        "Project",
        back_populates="project_notes",
    )

    user: Mapped[User | None] = relationship("User")

    def __repr__(self) -> str:
        return f"<ProjectNote id={self.id} project_id={self.project_id}>"


class Reminder(Base):
    __tablename__ = "reminders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    project_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )

    user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    due_date: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    completed: Mapped[bool] = mapped_column(Boolean, default=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.current_timestamp(),
    )

    project: Mapped[Project] = relationship(
        "Project",
        back_populates="reminders",
    )

    user: Mapped[User | None] = relationship("User")

    def __repr__(self) -> str:
        return f"<Reminder id={self.id} title={self.title!r} completed={self.completed}>"


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    project_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    type: Mapped[str | None] = mapped_column(String(100), nullable=True)

    content: Mapped[str | None] = mapped_column(Text, nullable=True)

    file_size: Mapped[int | None] = mapped_column(Integer, nullable=True)
    mime_type: Mapped[str | None] = mapped_column(String(100), nullable=True)

    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.current_timestamp(),
    )

    project: Mapped[Project] = relationship(
        "Project",
        back_populates="documents",
    )

    def __repr__(self) -> str:
        return f"<Document id={self.id} name={self.name!r} project_id={self.project_id}>"


class Task(Base):
    __tablename__ = "tasks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    project_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )

    user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    task_name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    status: Mapped[str | None] = mapped_column(String(50), default="pending")
    priority: Mapped[str | None] = mapped_column(String(50), default="medium")

    due_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    estimated_hours: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)
    hours_logged: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), default=0)

    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.current_timestamp(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'in_progress', 'completed', 'cancelled')",
            name="ck_tasks_status",
        ),
        CheckConstraint(
            "priority IN ('low', 'medium', 'high')",
            name="ck_tasks_priority",
        ),
    )

    project: Mapped[Project] = relationship(
        "Project",
        back_populates="tasks",
    )

    user: Mapped[User | None] = relationship("User")

    def __repr__(self) -> str:
        return f"<Task id={self.id} task_name={self.task_name!r} status={self.status!r}>"


class Workflow(Base):
    __tablename__ = "workflows"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    project_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )

    workflow_name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    status: Mapped[str | None] = mapped_column(String(50), default="pending")
    completion_percentage: Mapped[int | None] = mapped_column(Integer, default=0)

    config: Mapped[dict[str, Any] | list[Any] | None] = mapped_column(JSON, nullable=True)

    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.current_timestamp(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'running', 'completed', 'failed', 'paused')",
            name="ck_workflows_status",
        ),
        CheckConstraint(
            "completion_percentage >= 0 AND completion_percentage <= 100",
            name="ck_workflows_completion_percentage",
        ),
    )

    project: Mapped[Project] = relationship(
        "Project",
        back_populates="workflows",
    )

    def __repr__(self) -> str:
        return f"<Workflow id={self.id} workflow_name={self.workflow_name!r} status={self.status!r}>"


class Integration(Base):
    __tablename__ = "integrations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    project_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )

    integration_name: Mapped[str] = mapped_column(String(255), nullable=False)
    integration_type: Mapped[str | None] = mapped_column(String(100), nullable=True)

    status: Mapped[str | None] = mapped_column(String(50), default="disconnected")

    config: Mapped[dict[str, Any] | list[Any] | None] = mapped_column(JSON, nullable=True)

    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.current_timestamp(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('connected', 'disconnected', 'error', 'pending')",
            name="ck_integrations_status",
        ),
    )

    project: Mapped[Project] = relationship(
        "Project",
        back_populates="integrations",
    )

    def __repr__(self) -> str:
        return f"<Integration id={self.id} name={self.integration_name!r} status={self.status!r}>"


class ActivityLog(Base):
    __tablename__ = "activity_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    project_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=True,
    )

    user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    action: Mapped[str] = mapped_column(String(100), nullable=False)

    entity_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    entity_id: Mapped[int | None] = mapped_column(Integer, nullable=True)

    details: Mapped[dict[str, Any] | list[Any] | None] = mapped_column(JSON, nullable=True)

    ip_address: Mapped[str | None] = mapped_column(String(45), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.current_timestamp(),
    )

    project: Mapped[Project | None] = relationship(
        "Project",
        back_populates="activity_logs",
    )

    user: Mapped[User | None] = relationship("User")

    def __repr__(self) -> str:
        return f"<ActivityLog id={self.id} action={self.action!r}>"

class Contact(Base):
    __tablename__ = "contacts"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=True,
    )

    user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    email: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    phone: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
    )

    company_name: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    job_title: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    source: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )

    status: Mapped[str | None] = mapped_column(
        String(50),
        server_default="new",
    )

    notes: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.current_timestamp(),
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('new', 'active', 'inactive', 'archived')",
            name="ck_contacts_status",
        ),
    )

    user: Mapped[User | None] = relationship("User")

    projects: Mapped[list[Project]] = relationship(
        "Project",
        back_populates="contact",
        passive_deletes=True,
    )

    def __repr__(self) -> str:
        return f"<Contact id={self.id} name={self.name!r} email={self.email!r}>"

# =====================================================
# AI & CONTENT
# =====================================================

class AIConversation(Base):
    __tablename__ = "ai_conversations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    project_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )

    user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    messages: Mapped[dict[str, Any] | list[Any]] = mapped_column(JSON, nullable=False)

    model: Mapped[str | None] = mapped_column(String(255), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.current_timestamp(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
    )

    project: Mapped[Project] = relationship(
        "Project",
        back_populates="ai_conversations",
    )

    user: Mapped[User | None] = relationship("User")

    def __repr__(self) -> str:
        return f"<AIConversation id={self.id} project_id={self.project_id}>"


class ContentItem(Base):
    __tablename__ = "content_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    project_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )

    user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    content_type: Mapped[str] = mapped_column(String(50), nullable=False)
    platform: Mapped[str | None] = mapped_column(String(50), nullable=True)

    title: Mapped[str | None] = mapped_column(String(255), nullable=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)

    status: Mapped[str | None] = mapped_column(String(50), default="draft")

    scheduled_for: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    item_metadata: Mapped[dict[str, Any] | list[Any] | None] = mapped_column("metadata",JSON, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.current_timestamp(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('draft', 'pending_review', 'approved', 'published', 'rejected')",
            name="ck_content_items_status",
        ),
    )

    project: Mapped[Project] = relationship(
        "Project",
        back_populates="content_items",
    )

    user: Mapped[User | None] = relationship("User")

    def __repr__(self) -> str:
        return f"<ContentItem id={self.id} type={self.content_type!r} status={self.status!r}>"


class AgentRun(Base):
    __tablename__ = "agent_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    agent_name: Mapped[str] = mapped_column(String(64), nullable=False)

    input_text: Mapped[str] = mapped_column(Text, nullable=False)
    output_text: Mapped[str | None] = mapped_column(MEDIUMTEXT, nullable=True)

    routing_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    routing_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)

    status: Mapped[str] = mapped_column(String(32), nullable=False, default="completed")
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.current_timestamp(),
    )

    user: Mapped[User | None] = relationship(
        "User",
        back_populates="agent_runs",
    )

    def __repr__(self) -> str:
        return f"<AgentRun id={self.id} agent={self.agent_name!r} status={self.status!r}>"

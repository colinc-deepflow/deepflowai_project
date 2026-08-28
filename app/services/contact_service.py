# app/services/contact_service.py

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.models import AgentRun, Contact, Project
from app.services.ai import AIServiceError
from app.services.command_centre import forward_enquiry, is_configured, reference_footer
from app.services.contact_triage_service import run_contact_triage, run_client_summary
from app.services.email_service import EmailNotificationError, send_email_notification


class ContactValidationError(ValueError):
    pass


class ContactSubmissionError(RuntimeError):
    pass


@dataclass
class ContactSubmissionResult:
    contact: Contact
    project: Project
    triage_run: AgentRun
    client_summary_run: AgentRun
    admin_notification_sent: bool
    client_notification_sent: bool


def _value(data: dict[str, Any], *keys: str, default: Any = None) -> Any:
    for key in keys:
        value = data.get(key)
        if value not in (None, ""):
            return value

    return default


def _json_list(value: Any) -> list[Any] | None:
    if value in (None, ""):
        return None

    if isinstance(value, list):
        return value

    if isinstance(value, tuple):
        return list(value)

    return [str(value)]


def validate_contact_submission(data: dict[str, Any]) -> None:
    name = _value(data, "name", "client_name")
    email = _value(data, "email", "client_email")
    message = _value(data, "message", "notes", "challenges", "project_name", "projectName")

    missing = []

    if not name:
        missing.append("name")

    if not email:
        missing.append("email")

    if not message:
        missing.append("message")

    if missing:
        raise ContactValidationError(
            f"Missing required contact submission fields: {', '.join(missing)}"
        )


def get_or_create_contact(session: Session, data: dict[str, Any]) -> Contact:
    business_name = _value(
        data,
        "company_name",
        "business_name",
        "businessName",
        "company",
    )

    name = _value(data, "name", "client_name", default="Unknown")
    email = _value(data, "email", "client_email")
    phone = _value(data, "phone", "client_phone")
    notes = _value(data, "notes", "message", default=None)

    contact = None

    if email:
        contact = (
            session.query(Contact)
            .filter(Contact.email == email)
            .order_by(Contact.id.desc())
            .first()
        )

    if contact is None:
        contact = Contact(
            name=name,
            email=email,
            phone=phone,
            company_name=business_name,
            job_title=_value(data, "job_title", "jobTitle"),
            source=_value(data, "source", default="DeepFlowAI Flask Contact Form"),
            status=_value(data, "contact_status", "status", default="new"),
            notes=notes,
        )

        session.add(contact)
        session.flush()
        return contact

    if name and name != "Unknown":
        contact.name = name

    if phone:
        contact.phone = phone

    if business_name:
        contact.company_name = business_name

    job_title = _value(data, "job_title", "jobTitle")
    if job_title:
        contact.job_title = job_title

    if notes:
        if contact.notes:
            contact.notes = f"{contact.notes}\n\n---\n{notes}"
        else:
            contact.notes = notes

    session.flush()
    return contact


# The three answers the "where do you want to end up" question can give.
# Anything else is discarded rather than stored, so the triage prompt and the
# command centre only ever see one of these.
ALLOWED_SYSTEM_INTENT = {"keep", "replace", "unsure"}

MAX_SOFTWARE_ITEMS = 30
MAX_SOFTWARE_ITEM_LENGTH = 80


def normalise_system_intent(value: Any) -> str | None:
    text = str(value or "").strip().lower()
    return text if text in ALLOWED_SYSTEM_INTENT else None


def normalise_current_software(ticked: Any, other: Any) -> list[str]:
    """
    Combine the ticked boxes with whatever was typed in the free box.

    The free box is split on commas, so "Fergus, Housecall Pro" becomes two
    entries rather than one run-on string - the triage agent reads a list far
    better than it reads prose.

    Case-insensitive de-duplication keeps "xero" and "Xero" from both landing,
    while preserving whichever spelling arrived first.
    """
    items: list[str] = []

    if isinstance(ticked, (list, tuple)):
        raw = list(ticked)
    elif ticked in (None, ""):
        raw = []
    else:
        raw = [ticked]

    for chunk in list(raw) + str(other or "").split(","):
        name = str(chunk).strip()

        if not name:
            continue

        if len(name) > MAX_SOFTWARE_ITEM_LENGTH:
            name = name[:MAX_SOFTWARE_ITEM_LENGTH].rstrip()

        if name.lower() in {existing.lower() for existing in items}:
            continue

        items.append(name)

        if len(items) >= MAX_SOFTWARE_ITEMS:
            break

    return items


def create_project_for_contact(
    session: Session,
    contact: Contact,
    data: dict[str, Any],
) -> Project:
    project_name = _value(data, "project_name", "projectName")

    if not project_name:
        if contact.company_name:
            project_name = f"{contact.company_name} enquiry"
        elif contact.name and contact.name != "Unknown":
            project_name = f"{contact.name} enquiry"
        else:
            project_name = "Website enquiry"

    notes = _value(data, "project_notes", "notes", "message", default=None)

    project = Project(
        contact_id=contact.id,
        project_name=project_name,
        client_name=contact.name,
        client_email=contact.email,
        client_phone=contact.phone,
        business_name=contact.company_name,
        team_size=_value(data, "team_size", "teamSize"),
        current_software=normalise_current_software(
            data.get("current_software"),
            _value(data, "current_software_other", "currentSoftwareOther", default=""),
        )
        or None,
        system_intent=normalise_system_intent(
            _value(data, "system_intent", "systemIntent", default=None)
        ),
        challenges=_json_list(_value(data, "challenges", "message", "notes")),
        enquiry_sources=_json_list(_value(data, "enquiry_sources", "enquirySources")),
        admin_method=_value(data, "admin_method", "adminMethod"),
        notes=notes,
        status=_value(data, "project_status", default="new"),
        priority=_value(data, "priority", default="medium"),
        ai_status="pending_triage",
    )

    session.add(project)
    session.flush()
    return project


def build_admin_notification_body(
    *,
    contact: Contact,
    project: Project,
    triage_run: AgentRun,
    client_summary_run: AgentRun,
) -> str:
    return f"""
New DeepFlowAI contact request

Contact
-------
Contact ID: {contact.id}
Name: {contact.name}
Email: {contact.email}
Phone: {contact.phone}
Business: {contact.company_name}
Source: {contact.source}
Status: {contact.status}

Project
-------
Project ID: {project.id}
Project name: {project.project_name}
Business name: {project.business_name}
Team size: {project.team_size}
Challenges: {project.challenges}
Enquiry sources: {project.enquiry_sources}
Admin method: {project.admin_method}
Status: {project.status}
Priority: {project.priority}
AI status: {project.ai_status}
AI priority score: {project.ai_priority_score}
AI next action: {project.ai_next_action}

Client summary
--------------
Client summary agent run ID: {client_summary_run.id}

{client_summary_run.output_text}

Full AI triage
--------------
Triage agent run ID: {triage_run.id}
Triage agent status: {triage_run.status}

{triage_run.output_text}
""".strip()


def handle_contact_submission(data: dict[str, Any]) -> ContactSubmissionResult:
    """
    Mandatory DeepFlowAI contact workflow.

    Completion requires:
    - Contact created/reused
    - Project created
    - Full AI triage run and persisted
    - Client-facing summary generated and persisted
    - Client summary email sent
    - Admin full-triage email sent
    """

    validate_contact_submission(data)

    session = SessionLocal()

    try:
        contact = get_or_create_contact(session, data)
        project = create_project_for_contact(session, contact, data)

        triage_run = run_contact_triage(
            session,
            contact=contact,
            project=project,
            data=data,
        )

        client_summary_run = run_client_summary(
            session,
            contact=contact,
            project=project,
            triage_run=triage_run,
        )

        session.commit()

        session.refresh(contact)
        session.refresh(project)
        session.refresh(triage_run)
        session.refresh(client_summary_run)

        send_email_notification(
            to_email=contact.email,
            subject=f"Thank you for contacting DeepFlowAI: {project.project_name}",
            body=build_client_notification_body(
                contact=contact,
                project=project,
                client_summary_run=client_summary_run,
            ),
        )

        # Send the finished enquiry straight to the command centre. This is
        # best-effort by design: the visitor has already been told their
        # enquiry was received, the row is committed, and the admin email
        # below still goes out either way.
        forward_enquiry(contact=contact, project=project, triage_run=triage_run)

        admin_body = build_admin_notification_body(
            contact=contact,
            project=project,
            triage_run=triage_run,
            client_summary_run=client_summary_run,
        )

        # Stamp the reference on the email so the command centre's poller can
        # tell this is a copy of something it already has. Added whenever
        # forwarding is switched on, success or not - the poller checks its own
        # database, so a failed send correctly falls back to the email.
        if is_configured():
            admin_body += reference_footer(project.id)

        send_email_notification(
            subject=f"New DeepFlowAI enquiry: {project.project_name}",
            body=admin_body,
        )

        return ContactSubmissionResult(
            contact=contact,
            project=project,
            triage_run=triage_run,
            client_summary_run=client_summary_run,
            admin_notification_sent=True,
            client_notification_sent=True,
        )

    except ContactValidationError:
        session.rollback()
        raise

    except AIServiceError as exc:
        session.commit()
        raise ContactSubmissionError(
            f"Contact and project were captured, but mandatory AI processing failed: {exc}"
        ) from exc

    except EmailNotificationError as exc:
        session.commit()
        raise ContactSubmissionError(
            f"Contact, project, and AI processing were captured, but mandatory email notification failed: {exc}"
        ) from exc

    except Exception:
        session.rollback()
        raise

    finally:
        session.close()

def build_client_notification_body(
    *,
    contact: Contact,
    project: Project,
    client_summary_run: AgentRun,
) -> str:
    return f"""
Hello {contact.name},

Thank you for contacting DeepFlowAI.

We have received your enquiry about:

{project.project_name}

Here is a short summary of what we have understood so far:

{client_summary_run.output_text}

A member of the DeepFlowAI team will review your enquiry and get back to you.

Kind regards,

DeepFlowAI
""".strip()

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
from app.services.intake_options import resolve_industry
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


# The scoping answers we care about, in the order a human would ask them, with
# the label used everywhere they are shown. This tuple is the whole contract:
# the intake agent is told to chase these, the extraction agent is told to
# return these keys, and anything else it invents is dropped on the floor.
#
# Keeping the order here means the email, the dashboard and the command centre
# all read in the same sequence without three separate orderings to keep in
# step.
DISCOVERY_FIELDS: tuple[tuple[str, str], ...] = (
    ("main_task", "The job that costs them most"),
    ("volume", "How many, how often"),
    ("time_spent", "Time it takes"),
    ("who_does_it", "Who does it now"),
    ("cost_of_delay", "What it costs when it slips"),
    ("timescale", "When they want it sorted"),
)

DISCOVERY_KEYS = frozenset(key for key, _label in DISCOVERY_FIELDS)

MAX_DISCOVERY_VALUE_LENGTH = 300


def normalise_discovery(value: Any) -> dict[str, str] | None:
    """
    Keep only the scoping answers we asked for, as short strings.

    The extraction agent is a language model, so it will occasionally return a
    key we never asked for, a null for one it could not find, or a paragraph
    where a phrase would do. All three are handled here rather than at the
    display end, so that everything downstream - email, dashboard, command
    centre - can trust the shape without re-checking it.

    Returns None rather than {} when nothing survives, so an enquiry where the
    conversation revealed no numbers stores a real SQL NULL and reads as
    "we never found out" instead of "we asked and they said nothing".
    """
    if not isinstance(value, dict):
        return None

    cleaned: dict[str, str] = {}

    for key, _label in DISCOVERY_FIELDS:
        raw = value.get(key)

        # A model that cannot find an answer tends to say so in words rather
        # than omit the key. Treat those as "not found" - a dashboard row
        # reading "Time it takes: unknown" is worse than no row at all.
        text = str(raw or "").strip()

        if not text or text.lower() in {"unknown", "not stated", "none", "n/a", "na", "null"}:
            continue

        if len(text) > MAX_DISCOVERY_VALUE_LENGTH:
            text = text[:MAX_DISCOVERY_VALUE_LENGTH].rstrip()

        cleaned[key] = text

    return cleaned or None


def format_discovery(value: Any) -> list[tuple[str, str]]:
    """Label/value pairs in asking order, for an email or a template."""
    cleaned = normalise_discovery(value) or {}
    return [(label, cleaned[key]) for key, label in DISCOVERY_FIELDS if key in cleaned]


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
        # The form now sends a chosen sector in `industry` plus free text in
        # `industry_other`. resolve_industry turns that pair into the readable
        # label we store, and still passes free text straight through, so a
        # cached copy of the old form - or the plain non-chat form - keeps
        # working exactly as before.
        industry=resolve_industry(
            _value(data, "industry", "sector", default=None),
            _value(data, "industry_other", "industryOther", default=""),
        ),
        call_consent=bool(data.get("call_consent")),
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


SYSTEM_INTENT_WORDS = {
    "keep": "Keep what they have and add to it",
    "replace": "Open to replacing what they have",
    "unsure": "Not sure yet",
}


def _format_list(value: Any, empty: str = "Not given") -> str:
    """Render a stored JSON list the way a person would write it."""
    if isinstance(value, (list, tuple)):
        items = [str(item).strip() for item in value if str(item).strip()]
        return ", ".join(items) if items else empty

    text = str(value or "").strip()
    return text or empty


def _format_transcript_for_email(transcript: Any) -> str:
    """
    The conversation, verbatim, so the enquiry can be judged from the inbox.

    Without this the email carries only the AI's own summary of the chat, which
    means trusting the summary to decide whether the enquiry is worth a call.
    Ten lines of transcript settle that in a glance, and they cost nothing.
    """
    if not isinstance(transcript, (list, tuple)) or not transcript:
        return "(no chat - this enquiry came in through the plain form)"

    lines = []

    for entry in transcript:
        if not isinstance(entry, dict):
            continue

        content = str(entry.get("content") or "").strip()

        if not content:
            continue

        speaker = "Them" if entry.get("role") == "user" else "DeepFlowAI"
        lines.append(f"{speaker}: {content}")

    return "\n\n".join(lines) if lines else "(no messages recorded)"


def build_admin_notification_body(
    *,
    contact: Contact,
    project: Project,
    triage_run: AgentRun,
    client_summary_run: AgentRun,
    transcript: Any = None,
) -> str:
    """
    The email that lands in Colin's inbox.

    The earlier version of this quietly omitted industry, current software,
    keep-or-replace and call consent - all four were being collected, stored
    and shown on the dashboard, but never made it into the one place he
    actually reads. `transcript` is optional because the plain form has no
    conversation to include; the chat path passes the messages through.
    """
    discovery_lines = format_discovery(project.discovery)

    scoping = (
        "\n".join(f"{label}: {value}" for label, value in discovery_lines)
        if discovery_lines
        else "(the conversation did not get to the numbers)"
    )

    return f"""
New DeepFlowAI contact request

Contact
-------
Contact ID: {contact.id}
Name: {contact.name}
Email: {contact.email}
Phone: {contact.phone}
Business: {contact.company_name}
OK to call: {"yes" if project.call_consent else "no - email only"}
Source: {contact.source}
Status: {contact.status}

Their setup
-----------
Industry: {project.industry or "Not given"}
Team size: {project.team_size or "Not given"}
Already using: {_format_list(project.current_software, "Nothing ticked")}
Wants to: {SYSTEM_INTENT_WORDS.get(project.system_intent or "", "Not answered")}

Scoping answers
---------------
{scoping}

Project
-------
Project ID: {project.id}
Project name: {project.project_name}
Business name: {project.business_name}
Challenges: {_format_list(project.challenges)}
Enquiry sources: {_format_list(project.enquiry_sources)}
Admin method: {project.admin_method or "Not given"}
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

What they actually said
-----------------------
{_format_transcript_for_email(transcript)}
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

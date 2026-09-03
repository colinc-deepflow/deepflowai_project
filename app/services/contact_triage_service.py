# app/services/contact_triage_service.py

from __future__ import annotations

import json
import re
from typing import Any

from sqlalchemy.orm import Session

from app.models import AgentRun, Contact, Project
from app.services.ai import AIServiceError, ask_ai


CONTACT_TRIAGE_SYSTEM_PROMPT = """
You are the DeepFlowAI contact intake triage agent.

You assess new business enquiries and identify:
- whether this is an integration with software the business already runs, or a
  build from scratch
- the likely business problem
- the best DeepFlowAI service route
- automation opportunities
- urgency and commercial priority
- useful follow-up questions
- the recommended next action

Be practical, commercial, and implementation-focused.

Return a concise structured report.
"""


def build_contact_triage_input(
    *,
    contact: Contact,
    project: Project,
    data: dict[str, Any],
) -> str:
    context = {
        "contact": {
            "id": contact.id,
            "name": contact.name,
            "email": contact.email,
            "phone": contact.phone,
            "company_name": contact.company_name,
            "source": contact.source,
        },
        "project": {
            "id": project.id,
            "project_name": project.project_name,
            "business_name": project.business_name,
            "team_size": project.team_size,
            # industry was being collected and stored but never handed to the
            # triage agent, which is why its reports read as generic - it was
            # guessing the sector from the pain points.
            "industry": project.industry,
            "current_software": project.current_software,
            "system_intent": project.system_intent,
            "discovery": project.discovery,
            "challenges": project.challenges,
            "enquiry_sources": project.enquiry_sources,
            "admin_method": project.admin_method,
            "notes": project.notes,
            "status": project.status,
            "priority": project.priority,
        },
        "raw_submission": data,
    }

    return f"""
Analyse this DeepFlowAI contact request.

Return the response using this structure:

Summary:
Recommended service:
Priority: low|medium|high
Priority score: 0-100
Existing systems: what they already run, and whether the work sits alongside it or replaces it. Say "none stated" if they told us nothing.
Scale and cost: what the discovery block tells us about volume, time spent and what the problem costs them. Quote their own figures. Say "not established" for anything the conversation did not cover - never estimate a number they did not give.
Automation opportunities:
- ...
Suggested follow-up questions:
- ... (ask for whatever is still missing from scale and cost first - those are what a proposal needs)
Recommended next action: one concise sentence only.

Contact/project context:
{json.dumps(context, indent=2, default=str)}
""".strip()


def run_contact_triage(
    session: Session,
    *,
    contact: Contact,
    project: Project,
    data: dict[str, Any],
) -> AgentRun:
    input_text = build_contact_triage_input(
        contact=contact,
        project=project,
        data=data,
    )

    try:
        output_text = ask_ai(
            prompt=input_text,
            system_prompt=CONTACT_TRIAGE_SYSTEM_PROMPT,
            context={
                "workflow": "contact_submission",
                "contact_id": contact.id,
                "project_id": project.id,
            },
            temperature=0.2,
            max_tokens=900,
        )

        priority = _extract_priority(output_text)
        priority_score = _extract_priority_score(output_text)
        next_action = _extract_next_action(output_text)

        project.ai_status = "triaged"
        project.ai_priority_score = priority_score
        project.ai_next_action = next_action

        if priority in {"low", "medium", "high"}:
            project.priority = priority

        run = AgentRun(
            agent_name="contact_triage",
            input_text=input_text,
            output_text=output_text,
            routing_reason="Mandatory triage for contact submission.",
            routing_confidence=1.0,
            status="completed",
            error_message=None,
        )

        session.add(run)
        session.flush()

        return run

    except AIServiceError as exc:
        project.ai_status = "triage_failed"

        run = AgentRun(
            agent_name="contact_triage",
            input_text=input_text,
            output_text=None,
            routing_reason="Mandatory triage for contact submission.",
            routing_confidence=1.0,
            status="failed",
            error_message=str(exc),
        )

        session.add(run)
        session.flush()

        raise


def _extract_priority(output_text: str) -> str | None:
    match = re.search(r"Priority:\s*(low|medium|high)", output_text or "", re.I)

    if not match:
        return None

    return match.group(1).lower()


def _extract_priority_score(output_text: str) -> int:
    match = re.search(r"Priority score:\s*(\d{1,3})", output_text or "", re.I)

    if not match:
        return 0

    score = int(match.group(1))

    if score < 0:
        return 0

    if score > 100:
        return 100

    return score


def _extract_next_action(output_text: str) -> str | None:
    text = output_text or ""

    match = re.search(
        r"Recommended next action:\s*(.+?)(?:\n[A-Z][A-Za-z /-]+:|\Z)",
        text,
        re.I | re.S,
    )

    if not match:
        return None

    value = match.group(1).strip()
    value = re.sub(r"^-+\s*", "", value).strip()

    # ai_next_action is a summary field.
    # The full triage remains available in agent_runs.output_text.
    return value if value else None


CLIENT_SUMMARY_SYSTEM_PROMPT = """
You are DeepFlowAI's client communication assistant.

Your job is to turn an internal triage report into a concise, professional client-facing summary.

Rules:
- Do not mention internal scoring, routing, agent names, implementation assumptions, or hidden operational notes.
- Do not imply that work has started.
- Do not make promises about pricing, delivery, or guaranteed outcomes.
- Keep the tone helpful, practical, and human.
- Use UK English.
- Keep it concise.
"""


def build_client_summary_input(
    *,
    contact: Contact,
    project: Project,
    triage_output: str,
) -> str:
    return f"""
Create a client-facing summary for this DeepFlowAI enquiry.

Client:
- Name: {contact.name}
- Business: {contact.company_name}

Project:
- Project name: {project.project_name}
- Team size: {project.team_size}
- Challenges: {project.challenges}
- Admin method: {project.admin_method}

Internal AI triage report:
{triage_output}

Return the response using this structure:

Thank you message:
Brief understanding of their need:
What DeepFlowAI will review:
Likely next step:
""".strip()


def run_client_summary(
    session: Session,
    *,
    contact: Contact,
    project: Project,
    triage_run: AgentRun,
) -> AgentRun:
    """
    Generate and persist a client-facing summary derived from the full triage.

    This is deliberately separate from the internal contact_triage run because:
    - the admin receives the full triage
    - the client receives a safer, concise summary
    - both outputs remain auditable
    """
    triage_output = triage_run.output_text or ""

    input_text = build_client_summary_input(
        contact=contact,
        project=project,
        triage_output=triage_output,
    )

    try:
        output_text = ask_ai(
            prompt=input_text,
            system_prompt=CLIENT_SUMMARY_SYSTEM_PROMPT,
            context={
                "workflow": "contact_submission_client_summary",
                "contact_id": contact.id,
                "project_id": project.id,
                "triage_agent_run_id": triage_run.id,
            },
            temperature=0.2,
            max_tokens=500,
        )

        run = AgentRun(
            agent_name="contact_client_summary",
            input_text=input_text,
            output_text=output_text,
            routing_reason="Mandatory client-facing summary for contact submission.",
            routing_confidence=1.0,
            status="completed",
            error_message=None,
        )

        session.add(run)
        session.flush()

        return run

    except AIServiceError as exc:
        run = AgentRun(
            agent_name="contact_client_summary",
            input_text=input_text,
            output_text=None,
            routing_reason="Mandatory client-facing summary for contact submission.",
            routing_confidence=1.0,
            status="failed",
            error_message=str(exc),
        )

        session.add(run)
        session.flush()

        raise

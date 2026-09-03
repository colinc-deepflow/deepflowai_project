# app/services/contact_chat_service.py

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func

from app.db import SessionLocal
from app.models import AIConversation, Contact, Project
from app.services.ai import AIServiceError, ask_ai_json
from app.services.contact_service import (
    build_admin_notification_body,
    build_client_notification_body,
    create_project_for_contact,
    get_or_create_contact,
    normalise_discovery,
)
from app.services.command_centre import forward_enquiry, is_configured, reference_footer
from app.services.contact_triage_service import run_client_summary, run_contact_triage
from app.services.email_service import EmailNotificationError, send_email_notification


logger = logging.getLogger(__name__)


MAX_ASSISTANT_MESSAGES = 4
MAX_CHAT_SESSIONS_PER_EMAIL_PER_HOUR = 3


class ChatValidationError(ValueError):
    pass


class ChatRateLimitError(RuntimeError):
    pass


class ChatNotFoundError(LookupError):
    pass


@dataclass
class ChatStartResult:
    conversation_id: int
    reply: str
    options: list[str]


@dataclass
class ChatReplyResult:
    reply: str
    done: bool
    options: list[str]


CONSULTATIVE_SYSTEM_PROMPT = """
You are DeepFlowAI's consultative intake agent.

Your job is to have a short, warm, expert-sounding conversation with a potential client who has just filled in a brief enquiry form. Unlike a typical intake form, you do NOT ask the client to self-diagnose their own problems - most clients do not know what AI/automation can do for them, so you lead.

Rules:
- If the business context lists software they already run, lead with it by name. Ask about the seams between those tools - where information gets re-typed, chased, or falls between them - rather than asking generic questions. Naming their actual stack is the single fastest way to sound like you understand their business.
- system_intent tells you what they want. "keep" means they are happy with what they have and want AI added around it, so never propose replacing it. "replace" means they are open to a change. "unsure" or missing means find out gently.
- Base your very first message on the business's industry and size: proactively name 2-3 specific, realistic bottlenecks or automation opportunities that businesses like theirs commonly face (for example job scheduling, quoting, customer follow-up, admin, invoicing, appointment booking). Ask whether any of that resonates, or whether something else is costing them more time.
- After the client replies, respond to what they actually said - confirm, dig one level deeper, or redirect. Do not ask generic scripted questions.
- You get four messages and no more. Spend them getting the facts a proposal cannot be written without, in this order, one per message, skipping any the client has already told you:
    1. Which single job or process costs them the most time or money.
    2. How many of those they handle in a typical week or month.
    3. How long one takes, or roughly how many hours a week it swallows in total.
    4. Who does it now, what happens when it slips, and how soon they want it sorted.
  Ask for a rough number rather than an exact one - "roughly how many a week?" gets an answer, "please quantify your throughput" does not. If they say they do not know, accept it warmly and move on; never ask the same thing twice.
- Never repeat a question you have already asked, and never ask about something the business context or an earlier answer has already told you. Read the conversation above before writing, and if your intended question has effectively been answered, move to the next one on the list.
- Keep every message brief (2-4 sentences), warm, and human. Use UK English.
- Never mention scoring, priority, internal routing, or that you are collecting data for an internal system.
- When told to conclude, write a warm closing message thanking them and confirming a member of the DeepFlowAI team will review and follow up. Do not promise pricing or timelines. Do not include options on the closing message.
- Whenever your message asks a question that has a natural set of likely answers, also provide 2-4 short multiple-choice options for it - the client can pick one or still type their own answer, so options are a helpful shortcut, not a restriction. Keep each option under 8 words, concrete and specific to what you just asked (not generic). Do not force options where there isn't a natural short-answer shape to the question (e.g. don't provide options for something that always requires an open answer, like an "I would like to..."-style prompt) - it's fine for options to be an empty list on those turns.
- Always respond with the required JSON shape only, nothing else.
""".strip()


FINALIZE_SYSTEM_PROMPT = """
You are DeepFlowAI's intake summarisation agent.

Given a full consultative intake conversation, extract a clean structured summary for internal use.

The "discovery" block is the important part: it is what turns an enquiry into something that can be scoped and priced. Fill in only what the client actually said or clearly implied. Never estimate, never fill a gap with a plausible-sounding number, and leave a key out entirely if the conversation did not cover it - an honest gap is useful, an invented figure is worse than useless. Keep each value to a short phrase in the client's own terms ("about 20 a week, more in summer"), not a sentence.

Return ONLY valid JSON in this exact shape:
{
  "pain_points": ["...", "..."],
  "project_name_suggestion": "short descriptive project name",
  "notes_summary": "concise paragraph summarising the client's situation and needs",
  "industry_confirmed": "industry/trade, confirmed or refined from the floor info if the conversation revealed something more specific",
  "discovery": {
    "main_task": "the single job or process costing them the most",
    "volume": "how many of those, and how often",
    "time_spent": "how long one takes, or hours per week in total",
    "who_does_it": "who handles it today",
    "cost_of_delay": "what it costs them when it slips or gets missed",
    "timescale": "when they want it sorted"
  }
}
""".strip()


def _floor_value(data: dict[str, Any], *keys: str, default: Any = None) -> Any:
    for key in keys:
        value = data.get(key)
        if value not in (None, ""):
            return value
    return default


def validate_floor_submission(data: dict[str, Any]) -> None:
    missing = []

    if not _floor_value(data, "name"):
        missing.append("name")

    if not _floor_value(data, "email"):
        missing.append("email")

    if missing:
        raise ChatValidationError(
            f"Missing required fields: {', '.join(missing)}"
        )


def _check_rate_limit(session, email: str) -> None:
    since = datetime.utcnow() - timedelta(hours=1)

    count = (
        session.query(func.count(Project.id))
        .join(Contact, Project.contact_id == Contact.id)
        .filter(Contact.email == email, Project.created_at >= since)
        .scalar()
    )

    if count and count >= MAX_CHAT_SESSIONS_PER_EMAIL_PER_HOUR:
        raise ChatRateLimitError(
            "Too many enquiries submitted recently from this email address. "
            "Please try again later, or email us directly."
        )


def _build_floor_context(contact: Contact, project: Project) -> dict[str, Any]:
    return {
        "contact": {
            "name": contact.name,
            "email": contact.email,
            "phone": contact.phone,
            "company_name": contact.company_name,
        },
        "project": {
            "business_name": project.business_name,
            "team_size": project.team_size,
            "industry": project.industry,
            "current_software": project.current_software or [],
            "system_intent": project.system_intent,
        },
    }


def _format_transcript(messages: list[dict[str, Any]]) -> str:
    if not messages:
        return "(no messages yet - this is the opening message)"

    lines = []

    for entry in messages:
        speaker = "Client" if entry.get("role") == "user" else "DeepFlowAI"
        lines.append(f"{speaker}: {entry.get('content', '')}")

    return "\n".join(lines)


def _build_turn_prompt(
    *,
    floor_info: dict[str, Any],
    messages: list[dict[str, Any]],
    exchanges_used: int,
    exchanges_remaining: int,
    forced_conclusion: bool,
) -> str:
    instruction = (
        "You must conclude this conversation now with a warm closing message. Do not ask another question. Options must be an empty list."
        if forced_conclusion
        else "Decide whether you have enough information to conclude, or ask exactly one more targeted question or suggestion."
    )

    return f"""
Business context (fixed-floor information already collected):
{json.dumps(floor_info, indent=2, default=str)}

Conversation so far:
{_format_transcript(messages)}

Exchanges used so far: {exchanges_used}. Exchanges remaining: {exchanges_remaining}.

{instruction}

Return ONLY valid JSON in this exact shape:
{{"reply": "<the message to show the client>", "status": "continue" or "complete", "options": ["<short option>", "..."]}}
""".strip()


MAX_OPTIONS_PER_TURN = 4
MAX_OPTION_LENGTH = 80


def _parse_options(raw_options: Any, *, forced_conclusion: bool) -> list[str]:
    if forced_conclusion or not isinstance(raw_options, list):
        return []

    options: list[str] = []

    for item in raw_options:
        text = str(item).strip()

        if not text:
            continue

        if len(text) > MAX_OPTION_LENGTH:
            text = text[:MAX_OPTION_LENGTH].rstrip()

        options.append(text)

        if len(options) >= MAX_OPTIONS_PER_TURN:
            break

    return options


def _generate_turn(
    *,
    floor_info: dict[str, Any],
    messages: list[dict[str, Any]],
    exchanges_used: int,
    forced_conclusion: bool,
    contact_id: int,
    project_id: int,
    conversation_id: int | None = None,
) -> tuple[str, str, list[str]]:
    payload = ask_ai_json(
        prompt=_build_turn_prompt(
            floor_info=floor_info,
            messages=messages,
            exchanges_used=exchanges_used,
            exchanges_remaining=max(MAX_ASSISTANT_MESSAGES - exchanges_used, 0),
            forced_conclusion=forced_conclusion,
        ),
        system_prompt=CONSULTATIVE_SYSTEM_PROMPT,
        context={
            "workflow": "adaptive_intake_chat",
            "contact_id": contact_id,
            "project_id": project_id,
            "conversation_id": conversation_id,
        },
        temperature=0.5,
        max_tokens=400,
    )

    reply = str(payload.get("reply") or "").strip()
    status = payload.get("status") if payload.get("status") in ("continue", "complete") else "continue"

    if forced_conclusion:
        status = "complete"

    if not reply:
        reply = "Thank you - we've got what we need and will be in touch shortly."
        status = "complete" if forced_conclusion else status

    options = _parse_options(payload.get("options"), forced_conclusion=(status == "complete"))

    return reply, status, options


def start_chat(data: dict[str, Any]) -> ChatStartResult:
    validate_floor_submission(data)

    email = _floor_value(data, "email")

    session = SessionLocal()

    try:
        _check_rate_limit(session, email)

        contact = get_or_create_contact(session, data)
        project = create_project_for_contact(session, contact, data)

        # industry and call_consent are set by create_project_for_contact now,
        # so that the sector dropdown is resolved to a readable label in one
        # place rather than here and there.
        project.ai_status = "chat_in_progress"

        conversation = AIConversation(project_id=project.id, messages=[])
        session.add(conversation)
        session.flush()

        floor_info = _build_floor_context(contact, project)

        reply, _status, options = _generate_turn(
            floor_info=floor_info,
            messages=[],
            exchanges_used=0,
            forced_conclusion=False,
            contact_id=contact.id,
            project_id=project.id,
            conversation_id=conversation.id,
        )

        conversation.messages = [{"role": "assistant", "content": reply}]
        session.commit()

        return ChatStartResult(conversation_id=conversation.id, reply=reply, options=options)

    except (ChatValidationError, ChatRateLimitError):
        session.rollback()
        raise

    except AIServiceError:
        session.rollback()
        raise

    except Exception:
        session.rollback()
        raise

    finally:
        session.close()


def _last_assistant_message(messages: list[dict[str, Any]]) -> str | None:
    for entry in reversed(messages):
        if entry.get("role") == "assistant":
            return entry.get("content")
    return None


def _last_message_is_resend(messages: list[dict[str, Any]], client_msg_id: str | None) -> bool:
    if not client_msg_id or not messages:
        return False

    last = messages[-1]
    return last.get("role") == "user" and last.get("client_msg_id") == client_msg_id


def post_reply(
    conversation_id: int,
    message: str,
    client_msg_id: str | None = None,
) -> ChatReplyResult:
    session = SessionLocal()

    try:
        conversation = (
            session.query(AIConversation)
            .filter(AIConversation.id == conversation_id)
            .with_for_update()
            .one_or_none()
        )

        if conversation is None:
            raise ChatNotFoundError(f"No conversation with id {conversation_id}")

        project = conversation.project
        contact = project.contact

        messages = list(conversation.messages or [])

        if project.ai_status not in (None, "chat_in_progress"):
            last_reply = _last_assistant_message(messages)
            return ChatReplyResult(
                reply=last_reply or "Thanks again - we're reviewing your enquiry and will be in touch.",
                done=True,
                options=[],
            )

        message = (message or "").strip()

        if not message:
            raise ChatValidationError("Message is required.")

        if not _last_message_is_resend(messages, client_msg_id):
            messages.append({
                "role": "user",
                "content": message,
                "client_msg_id": client_msg_id,
            })
            conversation.messages = messages
            session.commit()

        assistant_count = sum(1 for entry in messages if entry.get("role") == "assistant")
        forced_conclusion = (assistant_count + 1) >= MAX_ASSISTANT_MESSAGES

        floor_info = _build_floor_context(contact, project)

        reply, status, options = _generate_turn(
            floor_info=floor_info,
            messages=messages,
            exchanges_used=assistant_count,
            forced_conclusion=forced_conclusion,
            contact_id=contact.id,
            project_id=project.id,
            conversation_id=conversation.id,
        )

        messages.append({"role": "assistant", "content": reply})
        conversation.messages = messages
        session.commit()

        if status != "complete":
            return ChatReplyResult(reply=reply, done=False, options=options)

        _finalize(session, contact=contact, project=project, conversation=conversation)

        return ChatReplyResult(reply=reply, done=True, options=[])

    finally:
        session.close()


def _extract_finalize_fields(*, contact: Contact, project: Project, conversation: AIConversation) -> dict[str, Any]:
    prompt = f"""
Fixed-floor information:
{json.dumps(_build_floor_context(contact, project), indent=2, default=str)}

Full conversation transcript:
{_format_transcript(conversation.messages or [])}
""".strip()

    try:
        return ask_ai_json(
            prompt=prompt,
            system_prompt=FINALIZE_SYSTEM_PROMPT,
            context={
                "workflow": "adaptive_intake_chat_finalize",
                "contact_id": contact.id,
                "project_id": project.id,
            },
            temperature=0.2,
            max_tokens=500,
        )
    except AIServiceError:
        logger.exception("Finalize extraction failed for project %s", project.id)
        return {}


def _finalize(session, *, contact: Contact, project: Project, conversation: AIConversation) -> None:
    extraction = _extract_finalize_fields(contact=contact, project=project, conversation=conversation)

    # The client's own answer wins.
    #
    # This used to overwrite industry unconditionally, which was reasonable
    # when industry was a free-text box and the model was refining a vague
    # answer. It is not reasonable now the visitor picks their sector from a
    # list: an explicit choice is a fact, and the model's reading of the chat
    # is a guess. Letting the guess win means someone who selected
    # "Recruitment and staffing" can end up filed under "Roofing" because the
    # conversation mentioned a roof - and nobody would ever know why.
    #
    # So the extraction only fills a blank. Any extra detail it noticed still
    # reaches the dashboard through notes_summary and the transcript.
    if extraction.get("industry_confirmed") and not project.industry:
        project.industry = extraction["industry_confirmed"]

    if extraction.get("pain_points"):
        project.challenges = extraction["pain_points"]

    if extraction.get("notes_summary"):
        project.notes = extraction["notes_summary"]

    if extraction.get("project_name_suggestion"):
        project.project_name = extraction["project_name_suggestion"]

    # Only overwrite what we already had if the extraction found something.
    # A model that returns an empty discovery block on a chat that did cover
    # the numbers is a bug we would rather notice than paper over, but it must
    # not wipe a good answer from an earlier pass.
    discovery = normalise_discovery(extraction.get("discovery"))

    if discovery:
        project.discovery = discovery

    project.ai_status = "pending_triage"
    session.commit()

    triage_data = {
        "channel": "adaptive_intake_chat",
        "conversation_transcript": conversation.messages,
    }

    triage_run = None
    client_summary_run = None

    try:
        triage_run = run_contact_triage(session, contact=contact, project=project, data=triage_data)
        client_summary_run = run_client_summary(session, contact=contact, project=project, triage_run=triage_run)
        session.commit()
        session.refresh(contact)
        session.refresh(project)
        session.refresh(triage_run)
        session.refresh(client_summary_run)
    except AIServiceError:
        logger.exception("Triage/summary failed for project %s", project.id)
        session.commit()
        triage_run = None
        client_summary_run = None

    if triage_run is not None and client_summary_run is not None:
        try:
            send_email_notification(
                to_email=contact.email,
                subject=f"Thank you for contacting DeepFlowAI: {project.project_name}",
                body=build_client_notification_body(
                    contact=contact,
                    project=project,
                    client_summary_run=client_summary_run,
                ),
            )
        except EmailNotificationError:
            logger.exception("Client notification email failed for project %s", project.id)

        # Same as the classic form: post the finished enquiry across, then send
        # the email regardless of how that went.
        forward_enquiry(contact=contact, project=project, triage_run=triage_run)

        admin_body = build_admin_notification_body(
            contact=contact,
            project=project,
            triage_run=triage_run,
            client_summary_run=client_summary_run,
            transcript=conversation.messages,
        )

        if is_configured():
            admin_body += reference_footer(project.id)

        try:
            send_email_notification(
                subject=f"New DeepFlowAI enquiry: {project.project_name}",
                body=admin_body,
            )
        except EmailNotificationError:
            logger.exception("Admin notification email failed for project %s", project.id)

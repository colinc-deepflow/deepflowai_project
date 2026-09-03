"""
Send finished enquiries to the DeepFlowAI command centre.

Until now an enquiry reached the command centre as email: this site sent a
notification, and a poller on the other side read the message minutes later and
picked the details back out of the body. This module posts the enquiry directly
instead, already triaged, so it appears on the board straight away and with the
fields intact.

Three rules govern everything here:

1. This never breaks an enquiry. The visitor's submission, the database record
   and both emails happen regardless. A command centre that is down, slow,
   misconfigured or unreachable produces a log line, not a failed form.

2. Every send carries a reference the command centre stores. A retry sends the
   same reference and is ignored on arrival, so a timeout cannot create the
   same enquiry twice.

3. It does nothing at all unless it is configured. Without COMMAND_CENTRE_URL
   and COMMAND_CENTRE_ENQUIRY_KEY the function returns immediately, so a
   developer's local copy behaves exactly as it did before.
"""

from __future__ import annotations

import logging
import os
import time
from typing import Any

import requests

logger = logging.getLogger(__name__)

ENDPOINT_PATH = "/api/site-enquiry"

DEFAULT_TIMEOUT = 10
DEFAULT_ATTEMPTS = 3
BACKOFF_SECONDS = 2

# The command centre refuses a key shorter than this, so there is no point
# sending one - and a short key in the environment is worth complaining about.
MIN_KEY_LENGTH = 32

# Stamped into the admin notification email. The command centre's email poller
# looks for this line and, if the enquiry is already on the board, skips the
# email instead of creating a second copy of it.
EXTERNAL_REF_HEADER = "X-DeepFlowAI-External-Ref"


class CommandCentreError(RuntimeError):
    """Raised only inside this module. Callers get a boolean."""


def external_ref_for(project_id: int) -> str:
    """A reference that is unique to this site and stable across retries."""
    return f"deepflowai-site:project:{project_id}"


def is_configured() -> bool:
    return bool(_base_url() and _api_key())


def _base_url() -> str:
    return os.getenv("COMMAND_CENTRE_URL", "").strip().rstrip("/")


def _api_key() -> str:
    return os.getenv("COMMAND_CENTRE_ENQUIRY_KEY", "").strip()


def _timeout() -> int:
    try:
        return max(1, int(os.getenv("COMMAND_CENTRE_TIMEOUT", DEFAULT_TIMEOUT)))
    except (TypeError, ValueError):
        return DEFAULT_TIMEOUT


def _attempts() -> int:
    try:
        return max(1, min(5, int(os.getenv("COMMAND_CENTRE_ATTEMPTS", DEFAULT_ATTEMPTS))))
    except (TypeError, ValueError):
        return DEFAULT_ATTEMPTS


def _as_list(value: Any) -> list[str]:
    if value is None or value == "":
        return []

    if isinstance(value, (list, tuple)):
        return [str(item).strip() for item in value if str(item).strip()]

    return [str(value).strip()]


def build_payload(*, contact, project, triage_run=None) -> dict[str, Any]:
    """Shape an enquiry the way the command centre expects it."""
    triage_text = getattr(triage_run, "output_text", None) if triage_run else None

    return {
        "external_ref": external_ref_for(project.id),
        "project_name": project.project_name or "New Enquiry",
        "client_name": contact.name or "",
        "client_email": contact.email or "",
        "client_phone": contact.phone,
        "business_name": project.business_name or contact.company_name,
        "team_size": project.team_size,
        "challenges": _as_list(project.challenges),
        "enquiry_sources": _as_list(project.enquiry_sources),
        "admin_method": project.admin_method,
        "current_software": _as_list(project.current_software),
        "system_intent": project.system_intent,
        # The scoping answers (volume, time, cost). The command centre ignores
        # fields it does not know about, so sending this is safe before the
        # board learns to store it - and means no second change here once it
        # does.
        "discovery": project.discovery if isinstance(project.discovery, dict) else None,
        "priority": project.priority or "medium",
        "source": contact.source or "deepflowai.co.uk",
        "ai_priority_score": project.ai_priority_score or 0,
        "ai_summary": project.notes,
        "ai_next_action": project.ai_next_action,
        "recommended_service": getattr(project, "industry", None),
        "triage_summary": triage_text,
        "description": project.notes,
    }


def forward_enquiry(*, contact, project, triage_run=None) -> bool:
    """
    Post one finished enquiry to the command centre.

    Returns True if it was accepted (or was already there), False otherwise.
    Never raises: the caller has a real person waiting on a form response.
    """
    if not is_configured():
        logger.debug("Command centre forwarding is not configured - skipping.")
        return False

    key = _api_key()

    if len(key) < MIN_KEY_LENGTH:
        logger.error(
            "COMMAND_CENTRE_ENQUIRY_KEY is shorter than %s characters. The command "
            "centre will refuse it, so nothing was sent.",
            MIN_KEY_LENGTH,
        )
        return False

    url = f"{_base_url()}{ENDPOINT_PATH}"
    payload = build_payload(contact=contact, project=project, triage_run=triage_run)
    ref = payload["external_ref"]
    attempts = _attempts()

    for attempt in range(1, attempts + 1):
        try:
            response = requests.post(
                url,
                json=payload,
                headers={
                    "X-Enquiry-Key": key,
                    "Content-Type": "application/json",
                },
                timeout=_timeout(),
            )

            if response.status_code in (200, 201):
                logger.info(
                    "Enquiry %s sent to the command centre (%s).", ref, response.status_code
                )
                return True

            # 4xx means this request is wrong and will stay wrong. Sending it
            # again just repeats the mistake, so stop and say so loudly.
            if 400 <= response.status_code < 500 and response.status_code != 429:
                logger.error(
                    "Command centre rejected enquiry %s with %s: %s",
                    ref,
                    response.status_code,
                    response.text[:300],
                )
                return False

            logger.warning(
                "Command centre returned %s for enquiry %s (attempt %s of %s).",
                response.status_code,
                ref,
                attempt,
                attempts,
            )

        except requests.RequestException as exc:
            logger.warning(
                "Could not reach the command centre for enquiry %s (attempt %s of %s): %s",
                ref,
                attempt,
                attempts,
                exc,
            )

        if attempt < attempts:
            time.sleep(BACKOFF_SECONDS * attempt)

    logger.error(
        "Gave up sending enquiry %s to the command centre after %s attempts. "
        "The notification email is still the backstop.",
        ref,
        attempts,
    )
    return False


def reference_footer(project_id: int) -> str:
    """
    The line added to the admin notification email.

    It lets the command centre's email poller recognise an enquiry it already
    has. Without it the same enquiry would be created twice - once directly,
    once from this email.
    """
    return f"\n\n{EXTERNAL_REF_HEADER}: {external_ref_for(project_id)}\n"

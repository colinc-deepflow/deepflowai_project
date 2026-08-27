import os
import smtplib
from email.message import EmailMessage


class EmailNotificationError(RuntimeError):
    """Raised when DeepFlowAI cannot send an email notification."""


def _env_bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)

    if value is None:
        return default

    return value.strip().lower() in {"1", "true", "yes", "on"}



def get_admin_alert_recipient() -> str | None:
    return (
        os.getenv("SMTP_ADMIN_ALERT_EMAIL")
        or os.getenv("CONTACT_NOTIFICATION_TO")
        or os.getenv("DEEPFLOWAI_ADMIN_ALERT_EMAIL")
        or os.getenv("CANARY_ADMIN_ALERT_EMAIL")
    )


def send_admin_alert(subject: str, body: str) -> None:
    """
    Send an operational/admin notification.
    """
    send_email(
        subject=subject,
        body=body,
        to_email=get_admin_alert_recipient(),
    )


def send_email(
    subject: str,
    body: str,
    to_email: str | None = None,
    from_email: str | None = None,
) -> None:
    """
    Send a plain-text email using the configured SMTP relay.
    """

    smtp_host = os.getenv("SMTP_HOST", "localhost")
    smtp_port = int(os.getenv("SMTP_PORT", "25"))
    smtp_use_tls = _env_bool("SMTP_USE_TLS", default=False)

    sender = from_email or os.getenv("SMTP_FROM")
    recipient = to_email or get_admin_alert_recipient()

    if not sender:
        raise EmailNotificationError("SMTP_FROM is not configured")

    if not recipient:
        raise EmailNotificationError(
            "No email recipient configured. Set SMTP_ADMIN_ALERT_EMAIL or CONTACT_NOTIFICATION_TO."
        )

    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = sender
    message["To"] = recipient
    message.set_content(body)

    try:
        with smtplib.SMTP(smtp_host, smtp_port, timeout=15) as smtp:
            smtp.ehlo()

            if smtp_use_tls:
                smtp.starttls()
                smtp.ehlo()

            smtp.send_message(message)

    except Exception as exc:
        raise EmailNotificationError(str(exc)) from exc

def send_email_notification(
    *,
    subject: str,
    body: str,
    to_email: str | None = None,
) -> None:
    """
    Backwards-compatible helper used by contact workflows.

    If to_email is supplied, send to that recipient.
    If to_email is omitted, send to the configured admin alert recipient.
    """
    send_email(
        subject=subject,
        body=body,
        to_email=to_email or os.getenv("SMTP_ADMIN_ALERT_EMAIL"),
    )

import os
from dotenv import load_dotenv

load_dotenv()

from app.services.email_service import send_admin_alert

print("SMTP_HOST:", os.getenv("SMTP_HOST"))
print("SMTP_PORT:", os.getenv("SMTP_PORT"))
print("SMTP_USE_TLS:", os.getenv("SMTP_USE_TLS"))
print("SMTP_FROM:", os.getenv("SMTP_FROM"))
print("SMTP_ADMIN_ALERT_EMAIL:", os.getenv("SMTP_ADMIN_ALERT_EMAIL"))

send_admin_alert(
    subject="DeepFlowAI SMTP relay test",
    body="This is a DeepFlowAI SMTP relay test.",
)

print("DeepFlowAI SMTP test email sent OK")

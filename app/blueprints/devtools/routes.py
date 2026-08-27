from flask import Blueprint, jsonify

from app.services.email_service import send_admin_alert
from app.security import require_admin


devtools_bp = Blueprint("devtools", __name__, url_prefix="/devtools")


@devtools_bp.route("/send-test-email", methods=["GET"])
@require_admin
def send_test_email():
    send_admin_alert(
        subject="DeepFlowAI SMTP relay test",
        body=(
            "This is a DeepFlowAI SMTP relay test using the internal SMTP relay.\n\n"
            "If you received this, DeepFlowAI can send mail through the configured relay."
        ),
    )

    return jsonify(
        {
            "ok": True,
            "message": "Test email sent using configured SMTP relay.",
        }
    )

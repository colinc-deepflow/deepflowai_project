from flask import Blueprint, jsonify, redirect, render_template, request, url_for

from app.services.ai import AIServiceError
from app.services.contact_chat_service import (
    ChatNotFoundError,
    ChatRateLimitError,
    ChatValidationError,
    post_reply,
    start_chat,
)
from app.services.contact_service import (
    ContactSubmissionError,
    ContactValidationError,
    handle_contact_submission,
)
from app.services.intake_options import SECTORS

contact_bp = Blueprint("contact", __name__)

HONEYPOT_FIELD_NAME = "website"


@contact_bp.route("/contact", methods=["GET"])
def contact_form():
    return render_template("marketing/contact.html", sectors=SECTORS)


@contact_bp.route("/contact", methods=["POST"])
def submit_contact():
    data = request.get_json(silent=True) or request.form.to_dict()
    data.setdefault("source", "DeepFlowAI Flask Contact Form")

    try:
        result = handle_contact_submission(data)

    except ContactValidationError as exc:
        if request.is_json:
            return jsonify({
                "status": "error",
                "message": str(exc),
            }), 400

        return render_template(
            "marketing/contact.html",
            error=str(exc),
            form_data=data,
            sectors=SECTORS,
        ), 400

    except ContactSubmissionError as exc:
        if request.is_json:
            return jsonify({
                "status": "error",
                "message": str(exc),
            }), 502

        return render_template(
            "marketing/contact.html",
            error="Your enquiry was received, but one of the mandatory processing steps failed. Please contact us directly if you do not hear from us.",
            form_data=data,
            sectors=SECTORS,
        ), 502

    if request.is_json:
        return jsonify({
            "status": "success",
            "message": "Contact submission captured, triaged, summarised, and notifications sent",
            "contact_id": result.contact.id,
            "project_id": result.project.id,
            "triage_agent_run_id": result.triage_run.id,
            "client_summary_agent_run_id": result.client_summary_run.id,
            "admin_notification_sent": result.admin_notification_sent,
            "client_notification_sent": result.client_notification_sent,
        }), 201

    return redirect(url_for("contact.contact_success"))


@contact_bp.route("/contact/success", methods=["GET"])
def contact_success():
    return render_template("marketing/contact_success.html")


@contact_bp.route("/contact/start", methods=["POST"])
def start_contact_chat():
    data = request.get_json(silent=True) or request.form.to_dict()

    # Label the channel. Without this the chat inherits the classic form's
    # default label, and every enquiry on the command centre board looks like it
    # came through the old form.
    data.setdefault("source", "DeepFlowAI Website Chat")

    if (data.get(HONEYPOT_FIELD_NAME) or "").strip():
        # Bot filled the hidden field - accept silently, do nothing.
        return jsonify({"status": "success", "conversation_id": None, "reply": ""}), 200

    try:
        result = start_chat(data)

    except ChatValidationError as exc:
        return jsonify({"status": "error", "message": str(exc)}), 400

    except ChatRateLimitError as exc:
        return jsonify({"status": "error", "message": str(exc)}), 429

    except AIServiceError as exc:
        return jsonify({"status": "error", "message": str(exc)}), 502

    return jsonify({
        "status": "success",
        "conversation_id": result.conversation_id,
        "reply": result.reply,
        "options": result.options,
    }), 201


@contact_bp.route("/contact/chat/<int:conversation_id>/reply", methods=["POST"])
def reply_to_contact_chat(conversation_id):
    data = request.get_json(silent=True) or {}

    message = (data.get("message") or "").strip()
    client_msg_id = data.get("client_msg_id")

    try:
        result = post_reply(conversation_id, message, client_msg_id)

    except ChatNotFoundError:
        return jsonify({"status": "error", "message": "Conversation not found."}), 404

    except ChatValidationError as exc:
        return jsonify({"status": "error", "message": str(exc)}), 400

    except AIServiceError as exc:
        return jsonify({"status": "error", "message": str(exc)}), 502

    return jsonify({
        "status": "success",
        "reply": result.reply,
        "done": result.done,
        "options": result.options,
    }), 200

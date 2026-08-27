from flask import Blueprint, jsonify, redirect, render_template, request, url_for

from app.services.contact_service import (
    ContactSubmissionError,
    ContactValidationError,
    handle_contact_submission,
)

contact_bp = Blueprint("contact", __name__)


@contact_bp.route("/contact", methods=["GET"])
def contact_form():
    return render_template("marketing/contact.html")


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

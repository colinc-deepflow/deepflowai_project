from flask import Blueprint, jsonify, request

from app.services.contact_service import create_contact

webhook_bp = Blueprint("webhook", __name__, url_prefix="/webhook")

@webhook_bp.route("/contact", methods=["POST"])
def contact_webhook():
    data = request.get_json(silent=True) or request.form.to_dict()
    contact = create_contact(data)

    return jsonify({
        "status": "success",
        "message": "Contact captured",
        "contact_id": contact.id
    })

@webhook_bp.route("/health", methods=["GET"])
def webhook_health():
    return jsonify({"status": "ok", "service": "webhook"})

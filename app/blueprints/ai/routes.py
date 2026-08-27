from flask import Blueprint, jsonify, request

from app.services.agent_service import AgentService
from app.services.ai import AIServiceError, ai_health_check, ask_ai
from app.security import require_admin


ai_bp = Blueprint("ai", __name__, url_prefix="/ai")


@ai_bp.route("/health", methods=["GET"])
@require_admin
def health():
    return jsonify(ai_health_check())


@ai_bp.route("/ask", methods=["POST"])
@require_admin
def ask():
    payload = request.get_json(silent=True) or {}

    prompt = payload.get("prompt", "").strip()
    system_prompt = payload.get("system_prompt")
    context = payload.get("context", {})

    if not prompt:
        return jsonify({
            "ok": False,
            "error": "Prompt is required.",
        }), 400

    try:
        answer = ask_ai(
            prompt=prompt,
            system_prompt=system_prompt,
            context=context,
        )

        return jsonify({
            "ok": True,
            "answer": answer,
        })

    except AIServiceError as exc:
        return jsonify({
            "ok": False,
            "error": str(exc),
        }), 502


@ai_bp.route("/run", methods=["POST"])
@require_admin
def run_agent():
    payload = request.get_json(silent=True) or {}

    message = payload.get("message", "").strip()
    context = payload.get("context", {})

    if not message:
        return jsonify({
            "ok": False,
            "error": "Message is required.",
        }), 400

    try:
        result = AgentService().run(
            message=message,
            context=context,
        )

        return jsonify({
            "ok": True,
            "result": result,
        })

    except Exception as exc:
        return jsonify({
            "ok": False,
            "error": str(exc),
        }), 500

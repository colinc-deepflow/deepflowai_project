# app/__init__.py

from __future__ import annotations

import logging
import os
import secrets

from dotenv import load_dotenv
from flask import Flask

# Load .env before anything reads os.environ. app/db.py also calls this, but it
# is imported later - without this line SECRET_KEY and the session settings
# below would be read before .env had been applied.
load_dotenv()


logger = logging.getLogger(__name__)

# The value that used to be hard-coded as the fallback. Anyone who has read the
# repository knows it, so it can never be allowed to sign real session cookies.
KNOWN_INSECURE_SECRET = "deepflow-dev-secret"


def _is_development() -> bool:
    return os.environ.get("FLASK_ENV", "").strip().lower() in {"development", "testing"}


def _resolve_secret_key() -> str:
    """
    Return the key used to sign session cookies.

    A predictable key lets anyone forge a signed-in session, so a missing or
    placeholder value is replaced with a random one. That keeps the app running
    but signs everyone out on restart - noticeable, and far better than a key an
    attacker already knows.
    """
    key = os.environ.get("SECRET_KEY", "").strip()

    if key and key != KNOWN_INSECURE_SECRET:
        return key

    reason = "is not set" if not key else "is still the placeholder value"
    logger.error(
        "SECRET_KEY %s. Using a random key for this process: sessions will not "
        "survive a restart and will not work across multiple workers. Set "
        "SECRET_KEY in the environment.",
        reason,
    )

    return secrets.token_urlsafe(48)


def create_app() -> Flask:
    """
    Application factory for DeepFlowAI.
    """

    app = Flask(__name__)

    app.config["SECRET_KEY"] = _resolve_secret_key()

    # Session cookie hardening.
    #   HTTPONLY - JavaScript cannot read the cookie, so an XSS bug cannot steal it
    #   SAMESITE - the cookie is not sent on cross-site POSTs
    #   SECURE   - the cookie is only sent over HTTPS (relaxed for local http dev)
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["SESSION_COOKIE_SECURE"] = not _is_development()

    # -------------------------
    # Security / login
    # -------------------------
    from app.security import init_security

    init_security(app)

    # -------------------------
    # Register Blueprints
    # -------------------------
    from app.blueprints.marketing.routes import marketing_bp
    from app.blueprints.dashboard.routes import dashboard_bp
    from app.blueprints.contact.routes import contact_bp
    from app.blueprints.ai.routes import ai_bp
    from app.blueprints.devtools.routes import devtools_bp
    from app.blueprints.auth.routes import auth_bp

    app.register_blueprint(marketing_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(contact_bp)
    app.register_blueprint(ai_bp)
    app.register_blueprint(devtools_bp)
    app.register_blueprint(auth_bp)

    # The dashboard shows the scoping answers in the same order, under the same
    # labels, as the notification email. Both read that ordering from
    # DISCOVERY_FIELDS via this one helper, so there is no second list in a
    # template quietly drifting out of step with the first.
    from app.services.contact_service import format_discovery

    app.jinja_env.globals["format_discovery"] = format_discovery

    return app

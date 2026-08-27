# app/__init__.py

from __future__ import annotations

import os

from flask import Flask


def create_app() -> Flask:
    """
    Application factory for DeepFlowAI.
    """

    app = Flask(__name__)

    app.config["SECRET_KEY"] = os.environ.get(
        "SECRET_KEY",
        "deepflow-dev-secret",
    )

    # -------------------------
    # Register Blueprints
    # -------------------------
    from app.blueprints.marketing.routes import marketing_bp
    from app.blueprints.dashboard.routes import dashboard_bp
    from app.blueprints.contact.routes import contact_bp
    from app.blueprints.ai.routes import ai_bp
    from app.blueprints.devtools.routes import devtools_bp

    app.register_blueprint(marketing_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(contact_bp)
    app.register_blueprint(ai_bp)
    app.register_blueprint(devtools_bp)


    return app

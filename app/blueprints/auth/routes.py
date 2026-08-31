"""
Sign-in and sign-out for the DeepFlowAI internal pages.
"""

from __future__ import annotations

import logging
from datetime import datetime

from flask import (
    Blueprint,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_login import current_user, login_required, login_user, logout_user

from app.db import SessionLocal
from app.models import User
from app.security import (
    ADMIN_ROLES,
    clear_failed_logins,
    csrf_token_valid,
    issue_csrf_token,
    login_attempts_exceeded,
    record_failed_login,
    safe_redirect_target,
)

logger = logging.getLogger(__name__)

auth_bp = Blueprint("auth", __name__)

# One message for every failure. Telling the visitor which part was wrong tells
# an attacker which email addresses exist.
GENERIC_FAILURE = "Those details were not recognised."


@auth_bp.route("/login", methods=["GET"])
def login():
    if current_user.is_authenticated:
        return redirect(safe_redirect_target(
            request.args.get("next"), "dashboard.dashboard_home"
        ))

    return render_template("auth/login.html", csrf_token=issue_csrf_token())


@auth_bp.route("/login", methods=["POST"])
def do_login():
    if not csrf_token_valid(request.form.get("csrf_token")):
        flash("Your session expired. Please try again.", "error")
        return redirect(url_for("auth.login", next=request.args.get("next")))

    if login_attempts_exceeded():
        logger.warning("Login throttled for %s", request.remote_addr)
        flash("Too many attempts. Please wait a few minutes and try again.", "error")
        return render_template("auth/login.html", csrf_token=issue_csrf_token()), 429

    email = (request.form.get("email") or "").strip().lower()
    password = request.form.get("password") or ""

    if not email or not password:
        record_failed_login()
        flash(GENERIC_FAILURE, "error")
        return render_template("auth/login.html", csrf_token=issue_csrf_token()), 401

    db_session = SessionLocal()

    try:
        user = db_session.query(User).filter(User.email == email).first()

        # check_password on a missing user still costs a hash comparison, so the
        # response time does not reveal whether the address exists.
        password_ok = User.verify_password_for(user, password)

        if not user or not password_ok or not user.is_active:
            record_failed_login()
            logger.warning("Failed sign-in for %r from %s", email, request.remote_addr)
            flash(GENERIC_FAILURE, "error")
            return render_template("auth/login.html", csrf_token=issue_csrf_token()), 401

        if (user.role or "") not in ADMIN_ROLES:
            record_failed_login()
            logger.warning("Non-admin sign-in refused for %r", email)
            flash(GENERIC_FAILURE, "error")
            return render_template("auth/login.html", csrf_token=issue_csrf_token()), 403

        user.last_login_at = datetime.utcnow()
        db_session.commit()
        db_session.refresh(user)

        clear_failed_logins()

        # A new session id on sign-in, so a cookie captured beforehand is useless.
        session.clear()
        login_user(user, remember=False)
        issue_csrf_token()

        logger.info("Signed in: %s", email)

        return redirect(safe_redirect_target(
            request.args.get("next") or request.form.get("next"),
            "dashboard.dashboard_home",
        ))

    finally:
        db_session.close()


@auth_bp.route("/logout", methods=["GET", "POST"])
@login_required
def logout():
    logout_user()
    session.clear()
    flash("You have been signed out.", "success")
    return redirect(url_for("auth.login"))

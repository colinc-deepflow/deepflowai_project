"""
Access control for DeepFlowAI.

Internal pages - the project dashboard, the developer tools and the raw AI
endpoints - must never be reachable by the public. Everything in this module
exists to make that true.

Two ways in, both checked by the same decorator:

1. A signed-in session. A person visits /login, enters their email and
   password, and gets a session cookie. This is the normal route.

2. HTTP Basic Auth, using ADMIN_USER and ADMIN_PASSWORD from the environment.
   This is the fallback for scripts, monitoring and curl, and it is also what
   keeps the dashboard closed on a deployment where no user account exists yet.

If neither is configured the protected routes return 503. Failing closed is
deliberate: a half-configured deployment should break loudly rather than
quietly publish client data.
"""

from __future__ import annotations

import hmac
import logging
import os
import secrets
import time
from functools import wraps
from urllib.parse import urlparse

from flask import (
    Response,
    current_app,
    flash,
    redirect,
    request,
    session,
    url_for,
)
from flask_login import LoginManager, current_user

logger = logging.getLogger(__name__)

login_manager = LoginManager()
login_manager.login_view = "auth.login"
login_manager.login_message = "Please sign in to continue."
login_manager.session_protection = "strong"

AUTH_REALM = 'Basic realm="DeepFlowAI internal", charset="UTF-8"'

ADMIN_ROLES = {"admin"}

# Brute-force throttle for the login form. Held in memory, so each worker
# process keeps its own tally - it slows an attacker down rather than stopping
# one outright. Put a rate limit in front of the app (Caddy, nginx, Cloudflare)
# if you want a hard guarantee.
MAX_LOGIN_ATTEMPTS = 10
LOGIN_LOCKOUT_SECONDS = 15 * 60
_login_attempts: dict[str, list[float]] = {}


# ---------------------------------------------------------------------------
# Flask-Login wiring
# ---------------------------------------------------------------------------

@login_manager.user_loader
def load_user(user_id: str):
    from app.db import SessionLocal
    from app.models import User

    try:
        numeric_id = int(user_id)
    except (TypeError, ValueError):
        return None

    db_session = SessionLocal()
    try:
        return db_session.get(User, numeric_id)
    finally:
        db_session.close()


def init_security(app) -> None:
    """Attach login handling to the application."""
    login_manager.init_app(app)


# ---------------------------------------------------------------------------
# Login throttling
# ---------------------------------------------------------------------------

def _client_key() -> str:
    return request.remote_addr or "unknown"


def login_attempts_exceeded() -> bool:
    now = time.time()
    key = _client_key()
    recent = [t for t in _login_attempts.get(key, []) if now - t < LOGIN_LOCKOUT_SECONDS]
    _login_attempts[key] = recent
    return len(recent) >= MAX_LOGIN_ATTEMPTS


def record_failed_login() -> None:
    _login_attempts.setdefault(_client_key(), []).append(time.time())


def clear_failed_logins() -> None:
    _login_attempts.pop(_client_key(), None)


# ---------------------------------------------------------------------------
# CSRF for the login form
# ---------------------------------------------------------------------------

def issue_csrf_token() -> str:
    """Return the session's CSRF token, creating one if needed."""
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


def csrf_token_valid(submitted: str | None) -> bool:
    expected = session.get("_csrf_token")
    if not expected or not submitted:
        return False
    return hmac.compare_digest(str(submitted), str(expected))


# ---------------------------------------------------------------------------
# Safe redirects
# ---------------------------------------------------------------------------

def safe_redirect_target(target: str | None, fallback_endpoint: str) -> str:
    """
    Only follow a ?next= value that points back at this site.

    An unchecked next parameter is an open redirect: an attacker sends a login
    link that bounces the victim to a look-alike site straight after sign-in.
    """
    default = url_for(fallback_endpoint)

    if not target:
        return default

    parsed = urlparse(target)

    if parsed.scheme or parsed.netloc:
        return default

    if not target.startswith("/") or target.startswith("//"):
        return default

    return target


# ---------------------------------------------------------------------------
# The guard
# ---------------------------------------------------------------------------

def _configured_credentials() -> tuple[str, str]:
    return (
        os.environ.get("ADMIN_USER", "").strip(),
        os.environ.get("ADMIN_PASSWORD", ""),
    )


def _matches(supplied: str | None, expected: str) -> bool:
    # compare_digest needs bytes so a non-ASCII password cannot raise.
    return hmac.compare_digest(
        (supplied or "").encode("utf-8"),
        expected.encode("utf-8"),
    )


def _session_is_admin() -> bool:
    if not getattr(current_user, "is_authenticated", False):
        return False

    if not getattr(current_user, "is_active", True):
        return False

    return (getattr(current_user, "role", None) or "") in ADMIN_ROLES


def _basic_auth_ok() -> bool | None:
    """
    True  - valid Basic Auth credentials were supplied
    False - credentials were supplied but wrong, or absent
    None  - no ADMIN_USER/ADMIN_PASSWORD is configured at all
    """
    expected_user, expected_password = _configured_credentials()

    if not expected_user or not expected_password:
        return None

    auth = request.authorization

    if auth is None or (auth.type or "").lower() != "basic":
        return False

    # Both comparisons always run, so response time does not reveal which half
    # was wrong.
    user_ok = _matches(auth.username, expected_user)
    password_ok = _matches(auth.password, expected_password)

    return user_ok and password_ok


def _wants_html() -> bool:
    """
    Decide whether to send this caller to the login page or answer with 401.

    The obvious version of this - "accepts HTML and not JSON" - is wrong, and
    wrong in the worst direction. Every browser sends a trailing */*;q=0.8 in
    its Accept header, which makes accept_json true, so a person visiting
    /dashboard in Chrome was handed a 401 with a WWW-Authenticate header and
    got the browser's own grey password box instead of the sign-in page.

    So: the caller must name HTML explicitly, the way browsers do and command
    line tools do not, and must not rank JSON above it.
    """
    raw = request.headers.get("Accept", "")

    names_html = "text/html" in raw or "application/xhtml+xml" in raw

    if not names_html:
        return False

    accept = request.accept_mimetypes
    return accept["text/html"] >= accept["application/json"]


def _challenge() -> Response:
    """Ask for credentials in whichever way suits the caller."""
    if _wants_html():
        flash("Please sign in to continue.", "error")
        return redirect(url_for("auth.login", next=request.full_path.rstrip("?")))

    return Response(
        "Authentication required.",
        401,
        {"WWW-Authenticate": AUTH_REALM},
    )


def require_admin(view):
    """Restrict a view to a signed-in admin, or to valid Basic Auth."""

    @wraps(view)
    def wrapped(*args, **kwargs):
        if _session_is_admin():
            return view(*args, **kwargs)

        basic = _basic_auth_ok()

        if basic is True:
            return view(*args, **kwargs)

        if basic is None and not _any_admin_user_exists():
            current_app.logger.error(
                "No admin account exists and ADMIN_USER/ADMIN_PASSWORD are unset - "
                "internal routes are disabled. Run create_admin.py or set both "
                "environment variables."
            )
            return Response("This area is unavailable.", 503)

        return _challenge()

    return wrapped


def _any_admin_user_exists() -> bool:
    """
    Used only to decide between 'log in' and 'nothing is configured'.

    A database problem must not open the door, so any failure is treated as
    'no admin exists', which leads to a 503 rather than access.
    """
    from app.db import SessionLocal
    from app.models import User

    db_session = SessionLocal()
    try:
        return (
            db_session.query(User.id)
            .filter(User.role.in_(tuple(ADMIN_ROLES)), User.is_active.is_(True))
            .first()
            is not None
        )
    except Exception as exc:
        logger.error("Could not check for an admin account: %s", exc)
        return False
    finally:
        db_session.close()

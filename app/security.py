"""
Access control helpers for DeepFlowAI.

Internal pages (the project dashboard, developer tools and the raw AI
endpoints) must never be reachable by the public. They are protected with
HTTP Basic Auth using credentials supplied through the environment:

    ADMIN_USER=colin
    ADMIN_PASSWORD=<a long random password>

If either value is missing the protected routes return 503 rather than
falling open. Failing closed is deliberate: a misconfigured deployment
should break loudly, not quietly publish client data.
"""

from __future__ import annotations

import hmac
import os
from functools import wraps

from flask import Response, current_app, request


AUTH_REALM = 'Basic realm="DeepFlowAI internal", charset="UTF-8"'


def _configured_credentials() -> tuple[str, str]:
    return (
        os.environ.get("ADMIN_USER", "").strip(),
        os.environ.get("ADMIN_PASSWORD", ""),
    )


def _unauthorised() -> Response:
    return Response(
        "Authentication required.",
        401,
        {"WWW-Authenticate": AUTH_REALM},
    )


def _not_configured() -> Response:
    current_app.logger.error(
        "ADMIN_USER / ADMIN_PASSWORD are not set - internal routes are disabled."
    )
    return Response("This area is unavailable.", 503)


def _matches(supplied: str | None, expected: str) -> bool:
    # compare_digest needs bytes so that non-ASCII passwords do not raise.
    return hmac.compare_digest(
        (supplied or "").encode("utf-8"),
        expected.encode("utf-8"),
    )


def require_admin(view):
    """Restrict a view to the single admin account."""

    @wraps(view)
    def wrapped(*args, **kwargs):
        expected_user, expected_password = _configured_credentials()

        if not expected_user or not expected_password:
            return _not_configured()

        auth = request.authorization

        if auth is None or (auth.type or "").lower() != "basic":
            return _unauthorised()

        # Both comparisons always run, so the response time does not reveal
        # whether it was the username or the password that was wrong.
        user_ok = _matches(auth.username, expected_user)
        password_ok = _matches(auth.password, expected_password)

        if not (user_ok and password_ok):
            return _unauthorised()

        return view(*args, **kwargs)

    return wrapped

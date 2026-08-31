"""
Create or update the admin account used to sign in to the DeepFlowAI dashboard.

Usage:

    python create_admin.py you@example.com "Your Name"

The password is typed at the prompt, never passed on the command line (command
lines end up in shell history and in the process list). It is stored as a
salted hash - the plain password is not written anywhere.

Running it again for the same email updates the password rather than creating a
second account.
"""

from __future__ import annotations

import getpass
import sys

from app.db import SessionLocal
from app.models import User

MIN_PASSWORD_LENGTH = 12


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2

    email = sys.argv[1].strip().lower()
    name = sys.argv[2].strip() if len(sys.argv) > 2 else email

    if "@" not in email:
        print("That does not look like an email address.")
        return 2

    password = getpass.getpass("New password (minimum 12 characters): ")
    confirm = getpass.getpass("Type it again: ")

    if password != confirm:
        print("The two passwords did not match. Nothing was changed.")
        return 1

    if len(password) < MIN_PASSWORD_LENGTH:
        print(f"Password must be at least {MIN_PASSWORD_LENGTH} characters. Nothing was changed.")
        return 1

    session = SessionLocal()

    try:
        user = session.query(User).filter(User.email == email).first()

        if user:
            user.set_password(password)
            user.role = "admin"
            user.is_active = True
            action = "updated"
        else:
            user = User(email=email, name=name, role="admin", is_active=True)
            user.set_password(password)
            session.add(user)
            action = "created"

        session.commit()
        print(f"Admin account {action}: {email}")
        print("You can now sign in at /login")
        return 0

    except Exception as exc:
        session.rollback()
        print(f"Failed: {exc}")
        return 1

    finally:
        session.close()


if __name__ == "__main__":
    raise SystemExit(main())

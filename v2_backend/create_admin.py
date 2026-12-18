"""Create or promote the initial administrator from a private CLI invocation.

Run once on a trusted machine after database migrations:
ALGO_ADMIN_EMAIL=owner@example.com ALGO_ADMIN_PASSWORD='a-long-random-password' python -m v2_backend.create_admin

Never expose these variables through a public HTTP endpoint or commit them.
Unset the variables immediately after the command has completed.
"""
import os
import sys

from sqlalchemy import select

from .database import SessionLocal
from .models import User
from .security import hash_password


def main():
    email = os.environ.get("ALGO_ADMIN_EMAIL", "").strip().lower()
    password = os.environ.get("ALGO_ADMIN_PASSWORD", "")
    if not email or len(password) < 16:
        print("Définis ALGO_ADMIN_EMAIL et un ALGO_ADMIN_PASSWORD d'au moins 16 caractères.", file=sys.stderr)
        return 2

    db = SessionLocal()
    try:
        user = db.scalar(select(User).where(User.email == email))
        if user is None:
            user = User(email=email, role="admin", is_active=True,
                        email_verified_at=__import__("datetime").datetime.now(__import__("datetime").timezone.utc))
            db.add(user)
        else:
            user.role = "admin"
            user.is_active = True
            user.email_verified_at = user.email_verified_at or __import__("datetime").datetime.now(__import__("datetime").timezone.utc)
        user.password_hash = hash_password(password)
        db.commit()
        print("Administrateur initial créé ou mis à jour.")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())

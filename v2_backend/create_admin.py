"""Link an already-created Firebase account to the first SQL administrator.

Create and verify the administrator account in Firebase Authentication first.
Then run this private CLI command after applying database migrations:

ALGO_ADMIN_EMAIL=owner@example.com python -m v2_backend.create_admin

This script never accepts a password or role from a public HTTP request.
"""
import os
import sys

from firebase_admin import auth as firebase_auth
from sqlalchemy import select

from .database import SessionLocal
from .firebase_service import get_firebase_app
from .models import User


def main():
    email = os.environ.get("ALGO_ADMIN_EMAIL", "").strip().lower()
    if not email:
        print("Définis ALGO_ADMIN_EMAIL.", file=sys.stderr)
        return 2

    try:
        firebase_user = firebase_auth.get_user_by_email(email, app=get_firebase_app())
    except firebase_auth.UserNotFoundError:
        print("Ce compte n'existe pas dans Firebase Authentication.", file=sys.stderr)
        return 2

    if firebase_user.disabled or not firebase_user.email_verified:
        print("Le compte Firebase doit être actif et son adresse vérifiée.", file=sys.stderr)
        return 2

    db = SessionLocal()
    try:
        user = db.scalar(select(User).where(User.firebase_uid == firebase_user.uid))
        if user is None:
            user = db.scalar(select(User).where(User.email == email))
        if user is None:
            user = User(
                firebase_uid=firebase_user.uid,
                email=email,
                display_name=firebase_user.display_name,
                role="admin",
                is_active=True,
            )
            db.add(user)
        else:
            if user.firebase_uid and user.firebase_uid != firebase_user.uid:
                print("Cette adresse est liée à un autre UID Firebase.", file=sys.stderr)
                return 2
            user.firebase_uid = firebase_user.uid
            user.email = email
            user.display_name = firebase_user.display_name or user.display_name
            user.role = "admin"
            user.is_active = True
        user.email_verified_at = user.email_verified_at or __import__("datetime").datetime.now(__import__("datetime").timezone.utc)
        db.commit()
        print("Administrateur Firebase lié au profil SQL et rôle admin attribué.")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())

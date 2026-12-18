"""Lazy Firebase Admin integration for AlgoConvertisseur V2.

Credentials are read only from environment-backed settings. Never commit a
service-account JSON file or place its contents in frontend code.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from threading import Lock
from typing import Any

import firebase_admin
from firebase_admin import auth, credentials, firestore

from .config import get_settings

_init_lock = Lock()


def get_firebase_app():
    """Return the Firebase Admin app, initializing it only when configured."""
    try:
        return firebase_admin.get_app()
    except ValueError:
        pass

    settings = get_settings()
    project_id = settings.firebase_project_id
    raw_json = (
        settings.firebase_service_account_json.get_secret_value()
        if settings.firebase_service_account_json
        else None
    )
    credential_path = settings.firebase_service_account_path

    if not project_id:
        raise RuntimeError("ALGO_FIREBASE_PROJECT_ID n'est pas configuré.")

    if not raw_json and not credential_path:
        raise RuntimeError(
            "Configure ALGO_FIREBASE_SERVICE_ACCOUNT_JSON ou "
            "ALGO_FIREBASE_SERVICE_ACCOUNT_PATH."
        )

    with _init_lock:
        try:
            return firebase_admin.get_app()
        except ValueError:
            pass

        if raw_json:
            try:
                service_account_info = json.loads(raw_json)
            except json.JSONDecodeError as exc:
                raise RuntimeError(
                    "ALGO_FIREBASE_SERVICE_ACCOUNT_JSON n'est pas un JSON valide."
                ) from exc
            if not isinstance(service_account_info, dict):
                raise RuntimeError("Le compte de service Firebase doit être un objet JSON.")
            credential = credentials.Certificate(service_account_info)
        else:
            path = Path(credential_path).expanduser()
            if not path.is_file():
                raise RuntimeError("Le fichier du compte de service Firebase est introuvable.")
            credential = credentials.Certificate(str(path))

        return firebase_admin.initialize_app(
            credential,
            {"projectId": project_id},
        )


def verify_firebase_id_token(id_token: str) -> dict[str, Any]:
    """Verify a client Firebase ID token, including revoked-token checks."""
    if not id_token or not isinstance(id_token, str):
        raise ValueError("Un jeton Firebase est requis.")
    return auth.verify_id_token(id_token, app=get_firebase_app(), check_revoked=True)


def get_firestore_client():
    """Return the Firestore client using the configured Firebase Admin app."""
    return firestore.client(app=get_firebase_app())


def create_email_verification_link(email: str, continue_url: str) -> str:
    """Create a Firebase-hosted email verification action link."""
    action_settings = auth.ActionCodeSettings(url=continue_url, handle_code_in_app=False)
    return auth.generate_email_verification_link(
        email,
        action_code_settings=action_settings,
        app=get_firebase_app(),
    )


def create_password_reset_link(email: str, continue_url: str) -> str:
    """Create a Firebase-hosted password reset action link."""
    action_settings = auth.ActionCodeSettings(url=continue_url, handle_code_in_app=False)
    return auth.generate_password_reset_link(
        email,
        action_code_settings=action_settings,
        app=get_firebase_app(),
    )

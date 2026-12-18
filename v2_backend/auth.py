"""Firebase-backed authentication for AlgoConvertisseur V2.

The browser authenticates with Firebase and sends its ID token as a Bearer
token. SQL stores application roles and quotas; the client never chooses them.
"""
from datetime import datetime, timezone
import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from firebase_admin import auth as firebase_auth

from .config import get_settings
from .database import get_db
from .email_service import send_auth_email
from .firebase_service import (
    create_email_verification_link,
    create_password_reset_link,
    get_firebase_app,
    verify_firebase_id_token,
)
from .limits import limiter
from .models import User

router = APIRouter(prefix="/api/auth", tags=["auth"])
logger = logging.getLogger(__name__)
settings = get_settings()


class EmailRequest(BaseModel):
    email: EmailStr


class ProfileUpdate(BaseModel):
    display_name: str = Field(min_length=2, max_length=60)


def _claims_from_request(request: Request, *, require_verified: bool = True) -> dict:
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise HTTPException(status_code=401, detail="Authentification requise.")
    try:
        claims = verify_firebase_id_token(token.strip())
    except Exception:
        raise HTTPException(status_code=401, detail="Session invalide ou expirée.")
    uid = claims.get("uid")
    email = claims.get("email")
    if not uid or not email:
        raise HTTPException(status_code=401, detail="Le compte Firebase est incomplet.")
    if require_verified and claims.get("email_verified") is not True:
        raise HTTPException(status_code=403, detail="Vérifie ton adresse e-mail avant de continuer.")
    return claims


def _sync_user(db: Session, claims: dict) -> User:
    uid = str(claims["uid"])
    email = str(claims["email"]).strip().lower()
    user = db.scalar(select(User).where(User.firebase_uid == uid))
    if user is not None and user.email != email:
        # A changed Firebase email must be verified again before app access.
        user.email_verified_at = None
    if user is None:
        # Link an existing SQL account only when Firebase proves control of the
        # same email address. Never accept a UID or role supplied by the client.
        user = db.scalar(select(User).where(User.email == email))
        if user is not None:
            if claims.get("email_verified") is not True:
                raise HTTPException(status_code=409, detail="Vérifie ton adresse e-mail avant de lier ce compte.")
            if user.firebase_uid and user.firebase_uid != uid:
                raise HTTPException(status_code=409, detail="Cette adresse est déjà associée à un autre compte.")
            user.firebase_uid = uid
        else:
            user = User(
                firebase_uid=uid,
                email=email,
                display_name=(claims.get("name") or None),
                role="user",
                is_active=True,
            )
            db.add(user)

    if not user.is_active:
        raise HTTPException(status_code=403, detail="Ce compte est indisponible.")

    # Firebase is authoritative for identity fields; SQL remains authoritative
    # for role, account status, quotas, and application data.
    user.email = email
    if claims.get("name"):
        user.display_name = str(claims["name"])[:100]
    if claims.get("email_verified") is True and user.email_verified_at is None:
        user.email_verified_at = datetime.now(timezone.utc)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Ce compte est déjà associé à un autre utilisateur.")
    db.refresh(user)
    return user


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    claims = _claims_from_request(request, require_verified=True)
    return _sync_user(db, claims)


@router.post("/sync")
@limiter.limit("10/minute")
def sync_account(request: Request, db: Session = Depends(get_db)):
    """Create/link the SQL profile after Firebase sign-in, including before email verification."""
    claims = _claims_from_request(request, require_verified=False)
    user = _sync_user(db, claims)
    return {
        "id": user.id,
        "email": user.email,
        "display_name": user.display_name,
        "role": user.role,
        "email_verified": claims.get("email_verified") is True,
    }


@router.get("/me")
def me(user: User = Depends(get_current_user)):
    return {
        "id": user.id,
        "email": user.email,
        "display_name": user.display_name,
        "role": user.role,
        "email_verified": user.email_verified_at is not None,
    }


@router.put("/profile")
@limiter.limit("10/minute")
def update_profile(
    request: Request,
    data: ProfileUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    display_name = data.display_name.strip()
    if len(display_name) < 2:
        raise HTTPException(status_code=422, detail="Le nom doit contenir au moins 2 caractères.")
    user.display_name = display_name
    db.commit()
    db.refresh(user)
    return {
        "id": user.id,
        "email": user.email,
        "display_name": user.display_name,
        "role": user.role,
        "email_verified": user.email_verified_at is not None,
    }


def _send_verification_for_claims(claims: dict):
    if claims.get("email_verified") is True:
        return {"message": "Ton adresse e-mail est déjà vérifiée."}
    try:
        link = create_email_verification_link(
            str(claims["email"]),
            settings.public_base_url.rstrip("/") + "/connexion",
        )
        send_auth_email(
            str(claims["email"]),
            "Vérifie ton adresse — AlgoConvertisseur",
            "Bienvenue sur AlgoConvertisseur !\n\n"
            "Pour confirmer ton adresse e-mail, ouvre ce lien :\n" + link
            + "\n\nSi tu n'as pas créé ce compte, ignore ce message.",
        )
    except Exception as exc:
        provider_status = getattr(getattr(exc, "response", None), "status_code", None)
        logger.exception("Verification email delivery failed (exception=%s, provider_status=%s)", type(exc).__name__, provider_status)
        raise HTTPException(status_code=503, detail="Impossible d'envoyer le lien pour le moment. Ton compte est bien créé ; réessaie l'envoi dans un instant.")
    return {"message": "Un lien de vérification vient d'être envoyé à ton adresse e-mail."}


@router.post("/send-verification")
@limiter.limit("3/hour")
def send_verification(request: Request):
    claims = _claims_from_request(request, require_verified=False)
    return _send_verification_for_claims(claims)


@router.post("/resend-verification")
@limiter.limit("3/hour")
def resend_verification(request: Request):
    claims = _claims_from_request(request, require_verified=False)
    return _send_verification_for_claims(claims)


@router.post("/request-password-reset")
@limiter.limit("3/hour")
def request_password_reset(request: Request, data: EmailRequest):
    # Same response whether or not the account exists (anti-enumeration).
    email = str(data.email).strip().lower()
    try:
        try:
            account = firebase_auth.get_user_by_email(email, app=get_firebase_app())
        except firebase_auth.UserNotFoundError:
            account = None
        if account and not account.disabled and account.email_verified:
            link = create_password_reset_link(
                email, settings.public_base_url.rstrip("/") + "/connexion"
            )
            send_auth_email(
                email,
                "Réinitialise ton mot de passe — AlgoConvertisseur",
                "Pour choisir un nouveau mot de passe, ouvre ce lien :\n" + link
                + "\n\nSi tu n'as pas demandé cette opération, ignore ce message.",
            )
    except Exception:
        # Do not reveal account existence or mail-provider status.
        pass
    return {"message": "Si un compte existe pour cette adresse, un lien de réinitialisation a été envoyé."}


@router.post("/logout")
@limiter.limit("10/minute")
def logout(request: Request):
    claims = _claims_from_request(request, require_verified=False)
    try:
        firebase_auth.revoke_refresh_tokens(str(claims["uid"]), app=get_firebase_app())
    except Exception:
        raise HTTPException(status_code=503, detail="La déconnexion sécurisée a échoué. Réessaie.")
    return {"ok": True, "message": "Session fermée."}

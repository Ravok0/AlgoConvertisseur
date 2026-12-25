"""Firebase-backed authentication for AlgoConvertisseur V2.

The browser authenticates with Firebase and sends its ID token as a Bearer
token. SQL stores application roles and quotas; the client never chooses them.
"""
from datetime import datetime, timedelta, timezone
import hashlib
import html
import logging
import secrets
import hmac
import json
from urllib.parse import parse_qs, urlencode, urlparse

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
from .models import AppSetting, EmailToken, User, UserExample

router = APIRouter(prefix="/api/auth", tags=["auth"])
logger = logging.getLogger(__name__)
settings = get_settings()


class EmailRequest(BaseModel):
    email: EmailStr


class ProfileUpdate(BaseModel):
    display_name: str = Field(min_length=2, max_length=60)


class ExampleCreate(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    algorithm: str = Field(min_length=1, max_length=12000)




def _claims_from_request(request: Request, *, require_verified: bool = True) -> dict:
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise HTTPException(status_code=401, detail="Authentification requise.")
    try:
        claims = verify_firebase_id_token(token.strip())
    except Exception as exc:
        # Diagnostic minimal : ne jamais journaliser le jeton ni les en-têtes.
        logger.warning("Firebase ID token verification failed (exception=%s)", type(exc).__name__)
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
        registration_setting = db.get(AppSetting, "registrations_enabled")
        if registration_setting is not None and registration_setting.value.lower() == "false":
            raise HTTPException(status_code=403, detail="Les inscriptions sont temporairement fermées.")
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
            user = User(firebase_uid=uid, email=email, display_name=(claims.get("name") or None),
                        role="user", is_active=True, verification_required=True)
            db.add(user)

    now = datetime.now(timezone.utc)
    if user.banned_until is not None:
        banned_until = user.banned_until
        if banned_until.tzinfo is None:
            banned_until = banned_until.replace(tzinfo=timezone.utc)
        if banned_until <= now:
            user.is_active = True
            user.banned_until = None
            user.ban_reason = None
    if not user.is_active:
        reason = f" Motif : {user.ban_reason}" if user.ban_reason else ""
        until = " Jusqu'au " + user.banned_until.isoformat() + "." if user.banned_until else ""
        raise HTTPException(status_code=403, detail="Ce compte est suspendu." + reason + until)

    allowed_admins = set()
    admin_setting = db.get(AppSetting, "admin_emails")
    if admin_setting is not None:
        try:
            allowed_admins = {str(item).strip().lower() for item in json.loads(admin_setting.value) if item}
        except (TypeError, ValueError):
            allowed_admins = set()
    configured_admin_email = (settings.admin_email or "").strip().lower()
    protected_owner_email = "ravokmp@gmail.com"
    if claims.get("email_verified") is True and (
        email == protected_owner_email or email == configured_admin_email or email in allowed_admins
    ):
        user.role = "admin"
    elif user.role == "admin" and email not in {protected_owner_email, configured_admin_email} and email not in allowed_admins:
        user.role = "user"
    user.last_seen_at = now

    # Firebase is authoritative for identity fields; SQL remains authoritative
    # for role, account status, quotas, and application data.
    user.email = email
    if claims.get("name"):
        user.display_name = str(claims["name"])[:100]
    if claims.get("email_verified") is True and not user.verification_required and user.email_verified_at is None:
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
    user = _sync_user(db, claims)
    if user.verification_required:
        raise HTTPException(status_code=403, detail="Vérifie ton adresse e-mail avec le code à 6 chiffres avant de continuer.")
    return user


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
        "verification_required": user.verification_required,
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


@router.get("/examples")
def list_examples(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    examples = db.scalars(
        select(UserExample)
        .where(UserExample.user_id == user.id)
        .order_by(UserExample.updated_at.desc(), UserExample.id.desc())
    ).all()
    return {
        "examples": [
            {
                "id": item.id,
                "title": item.title,
                "algorithm": item.algorithm,
                "created_at": item.created_at.isoformat(),
                "updated_at": item.updated_at.isoformat(),
            }
            for item in examples
        ]
    }


@router.post("/examples")
@limiter.limit("20/minute")
def create_example(
    request: Request,
    data: ExampleCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    title = data.title.strip()
    algorithm = data.algorithm.strip()
    if not title or not algorithm:
        raise HTTPException(status_code=422, detail="Le titre et l'algorithme sont obligatoires.")
    example = UserExample(user_id=user.id, title=title, algorithm=algorithm)
    db.add(example)
    db.commit()
    db.refresh(example)
    return {
        "id": example.id,
        "title": example.title,
        "algorithm": example.algorithm,
        "created_at": example.created_at.isoformat(),
        "updated_at": example.updated_at.isoformat(),
    }


@router.delete("/examples/{example_id}")
@limiter.limit("20/minute")
def delete_example(
    request: Request,
    example_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    example = db.scalar(
        select(UserExample).where(
            UserExample.id == example_id,
            UserExample.user_id == user.id,
        )
    )
    if example is None:
        raise HTTPException(status_code=404, detail="Cet algorithme est introuvable dans ton compte.")
    db.delete(example)
    db.commit()
    return {"deleted": True, "id": example_id}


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


def _verification_code_digest(user_id: int, code: str) -> str:
    # The six-digit code has low entropy; use a server-only HMAC key so a
    # database leak alone cannot reveal valid codes by offline brute force.
    secret = settings.session_secret or settings.brevo_api_key or settings.firebase_service_account_json
    if secret:
        key = secret.get_secret_value().encode("utf-8")
    elif settings.environment.lower() == "production":
        raise RuntimeError("Une clé secrète serveur est requise pour les codes de vérification.")
    else:
        key = b"algoconvertisseur-development-only"
    return hmac.new(key, f"{user_id}:{code}".encode("ascii"), hashlib.sha256).hexdigest()


def _verification_email_html(code: str) -> str:
    return f"""<!doctype html>
<html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"></head>
<body style="margin:0;padding:32px 12px;background:#f4f7fc;font-family:Arial,Helvetica,sans-serif;color:#202a38">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0"><tr><td align="center">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:560px;background:#ffffff;border:1px solid #e4eaf3;border-radius:18px;overflow:hidden">
<tr><td style="padding:28px 34px;background:#174fc4;color:#ffffff;font-size:20px;font-weight:700">AlgoConvertisseur</td></tr>
<tr><td style="padding:34px">
<p style="margin:0 0 10px;color:#174fc4;font-size:12px;font-weight:700;letter-spacing:1.5px">VÉRIFICATION DU COMPTE</p>
<h1 style="margin:0 0 14px;font-size:26px;line-height:1.25">Confirme ton adresse e-mail</h1>
<p style="margin:0 0 24px;color:#667085;font-size:15px;line-height:1.7">Entre ce code dans la page AlgoConvertisseur pour activer ton compte. Il est valable pendant 10 minutes.</p>
<div style="margin:0 0 24px;padding:20px;text-align:center;background:#f1f5fc;border:1px solid #dce6f5;border-radius:12px">
<div style="font-size:32px;letter-spacing:9px;font-weight:800;color:#174fc4">{code}</div>
</div>
<p style="margin:0;color:#667085;font-size:13px;line-height:1.6">Si tu n'es pas à l'origine de cette demande, ignore cet e-mail. Ne partage jamais ce code.</p>
</td></tr>
<tr><td style="padding:18px 34px;background:#f8faff;border-top:1px solid #edf1f7;color:#8a94a6;font-size:12px">© AlgoConvertisseur · Apprendre, comprendre, programmer.</td></tr>
</table></td></tr></table></body></html>"""


def _send_verification_for_claims(claims: dict, db: Session):
    user = _sync_user(db, claims)
    if not user.verification_required:
        return {"message": "Ton adresse e-mail est déjà vérifiée."}
    code = f"{secrets.randbelow(1_000_000):06d}"
    now = datetime.now(timezone.utc)
    # A newly issued code invalidates previous codes for the same purpose.
    db.query(EmailToken).filter(
        EmailToken.user_id == user.id,
        EmailToken.purpose == "verification",
        EmailToken.consumed_at.is_(None),
    ).update({"consumed_at": now}, synchronize_session=False)
    token = EmailToken(
        user_id=user.id,
        token_hash=_verification_code_digest(user.id, code),
        purpose="verification",
        expires_at=now + timedelta(minutes=10),
    )
    db.add(token)
    db.commit()
    try:
        send_auth_email(
            str(claims["email"]),
            "Ton code de vérification — AlgoConvertisseur",
            f"Ton code de vérification AlgoConvertisseur : {code}\n\nIl expire dans 10 minutes. Ne le partage avec personne.",
            _verification_email_html(code),
        )
    except Exception as exc:
        db.delete(token)
        db.commit()
        provider_status = getattr(getattr(exc, "response", None), "status_code", None)
        logger.exception("Verification email delivery failed (exception=%s, provider_status=%s)", type(exc).__name__, provider_status)
        raise HTTPException(status_code=503, detail="Impossible d'envoyer le code pour le moment. Réessaie dans un instant.")
    return {"message": "Un code à 6 chiffres vient d'être envoyé. Il est valable 10 minutes."}


@router.post("/send-verification")
@limiter.limit("3/hour")
def send_verification(request: Request, db: Session = Depends(get_db)):
    claims = _claims_from_request(request, require_verified=False)
    return _send_verification_for_claims(claims, db)


@router.post("/resend-verification")
@limiter.limit("3/hour")
def resend_verification(request: Request, db: Session = Depends(get_db)):
    claims = _claims_from_request(request, require_verified=False)
    return _send_verification_for_claims(claims, db)


class VerifyEmailCode(BaseModel):
    code: str = Field(pattern=r"^\d{6}$")


@router.post("/verify-email-code")
@limiter.limit("5/minute")
def verify_email_code(
    request: Request,
    data: VerifyEmailCode,
    db: Session = Depends(get_db),
):
    claims = _claims_from_request(request, require_verified=False)
    user = _sync_user(db, claims)
    if not user.verification_required:
        return {"verified": True, "message": "Ton adresse e-mail est déjà vérifiée."}
    now = datetime.now(timezone.utc)
    token = db.scalar(
        select(EmailToken)
        .where(
            EmailToken.user_id == user.id,
            EmailToken.purpose == "verification",
            EmailToken.consumed_at.is_(None),
            EmailToken.expires_at > now,
        )
        .order_by(EmailToken.id.desc())
    )
    supplied_hash = _verification_code_digest(user.id, data.code)
    if token is None or not hmac.compare_digest(token.token_hash, supplied_hash):
        # A wrong attempt burns the current code; request a fresh one.
        if token is not None:
            token.consumed_at = now
            db.commit()
        raise HTTPException(status_code=400, detail="Code incorrect ou expiré. Demande un nouveau code.")
    if claims.get("email_verified") is not True:
        try:
            firebase_auth.update_user(
                str(claims["uid"]),
                email_verified=True,
                app=get_firebase_app(),
            )
        except Exception as exc:
            logger.exception("Firebase verification update failed (exception=%s)", type(exc).__name__)
            raise HTTPException(status_code=503, detail="La vérification n'a pas pu être finalisée. Réessaie.")
    token.consumed_at = now
    user.email_verified_at = now
    user.verification_required = False
    db.commit()
    return {"verified": True, "message": "Adresse e-mail vérifiée. Ton compte est activé."}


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
            firebase_link = create_password_reset_link(
                email, settings.public_base_url.rstrip("/") + "/connexion"
            )
            # Use AlgoConvertisseur's own French password-reset page instead
            # of Firebase's generic English hosted action screen.
            firebase_params = parse_qs(urlparse(firebase_link).query)
            oob_code = (firebase_params.get("oobCode") or [""])[0]
            api_key = (firebase_params.get("apiKey") or [""])[0]
            if not oob_code or not api_key:
                raise RuntimeError("Le lien Firebase de réinitialisation est incomplet.")
            link = settings.public_base_url.rstrip("/") + "/auth/action?" + urlencode({
                "mode": "resetPassword",
                "oobCode": oob_code,
                "apiKey": api_key,
            })
            safe_link = html.escape(link, quote=True)
            reset_html = f"""<!doctype html><html lang="fr"><head><meta charset="utf-8"></head>
<body style="margin:0;padding:32px 12px;background:#f4f7fc;font-family:Arial,sans-serif;color:#202a38">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0"><tr><td align="center">
<table role="presentation" width="100%" style="max-width:560px;background:#fff;border:1px solid #e4eaf3;border-radius:18px;overflow:hidden" cellspacing="0" cellpadding="0">
<tr><td style="padding:26px 32px;background:#174fc4;color:#fff;font-size:20px;font-weight:700">AlgoConvertisseur</td></tr>
<tr><td style="padding:34px"><p style="margin:0 0 10px;color:#174fc4;font-size:12px;font-weight:700;letter-spacing:1px">SÉCURITÉ DU COMPTE</p>
<h1 style="margin:0 0 14px;font-size:26px">Réinitialise ton mot de passe</h1>
<p style="margin:0 0 24px;color:#667085;font-size:15px;line-height:1.7">Tu as demandé à choisir un nouveau mot de passe. Clique sur le bouton ci-dessous pour continuer.</p>
<p style="margin:0 0 25px"><a href="{safe_link}" style="display:inline-block;padding:14px 22px;border-radius:10px;background:#174fc4;color:#fff;text-decoration:none;font-weight:700">Choisir un nouveau mot de passe</a></p>
<p style="margin:0;color:#667085;font-size:13px;line-height:1.6">Si tu n'es pas à l'origine de cette demande, ignore cet e-mail. Ton mot de passe ne changera pas.</p></td></tr>
<tr><td style="padding:18px 32px;background:#f8faff;border-top:1px solid #edf1f7;color:#8a94a6;font-size:12px">© AlgoConvertisseur · Apprendre, comprendre, programmer.</td></tr>
</table></td></tr></table></body></html>"""
            send_auth_email(
                email,
                "Réinitialise ton mot de passe — AlgoConvertisseur",
                "Pour choisir un nouveau mot de passe, ouvre ce lien :\n" + link
                + "\n\nSi tu n'as pas demandé cette opération, ignore ce message.",
                reset_html,
            )
    except Exception as exc:
        # Keep the same public response to prevent account enumeration, but
        # record delivery failures so operators can diagnose missing emails.
        provider_status = getattr(getattr(exc, "response", None), "status_code", None)
        logger.exception(
            "Password reset email delivery failed (exception=%s, provider_status=%s)",
            type(exc).__name__,
            provider_status,
        )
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

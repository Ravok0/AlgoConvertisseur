"""Administrative API for the AlgoConvertisseur owner dashboard."""
import json
import html
import platform
import time
import base64
import hashlib
import hmac
import secrets
import struct
from urllib.parse import quote
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import case, func, or_, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session
from cryptography.fernet import Fernet, InvalidToken
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from .auth import get_current_user
from .chat import DEFAULT_DAILY_CREDIT_LIMIT, get_daily_credit_limit
from .database import get_db
from .limits import limiter
from .config import get_settings
from .models import AppSetting, AuditEvent, DailyUsage, ErrorLog, FeedbackMessage, User, UserExample
from .email_service import send_auth_email
from firebase_admin import auth as firebase_auth
from .firebase_service import get_firebase_app

settings = get_settings()
SERVER_STARTED_AT = datetime.now(timezone.utc)
SERVER_STARTED_MONOTONIC = time.monotonic()

router = APIRouter(prefix="/api/admin", tags=["admin"])


def _allowed_admin_emails(db: Session) -> set[str]:
    setting = db.get(AppSetting, "admin_emails")
    if setting is None:
        return set()
    try:
        return {str(value).strip().lower() for value in json.loads(setting.value) if value}
    except (TypeError, ValueError):
        return set()


def _is_ai_banned(db: Session, user_id: int) -> bool:
    setting = db.get(AppSetting, f"ai_banned_user_{user_id}")
    return setting is not None and setting.value.lower() == "true"


def _is_owner(user: User) -> bool:
    configured_owner = (settings.admin_email or "").strip().lower()
    return bool(configured_owner and user.email.strip().lower() == configured_owner)


def _setting_value(db: Session, key: str, default: str = "") -> str:
    item = db.get(AppSetting, key)
    return item.value if item else default


def _save_setting(db: Session, key: str, value: str) -> None:
    item = db.get(AppSetting, key)
    if item is None:
        db.add(AppSetting(key=key, value=value))
    else:
        item.value = value


def _mfa_signing_secret() -> str:
    value = settings.session_secret.get_secret_value() if settings.session_secret else ""
    if not value:
        raise HTTPException(status_code=503, detail="Configure ALGO_SESSION_SECRET sur Render avant d’activer Google Authenticator.")
    return value


def _mfa_cipher() -> Fernet:
    key = base64.urlsafe_b64encode(hashlib.sha256(b"AlgoConvertisseur admin TOTP v1:" + _mfa_signing_secret().encode()).digest())
    return Fernet(key)


def _totp_code(secret: str, step: int) -> str:
    key = base64.b32decode(secret + "=" * ((8 - len(secret) % 8) % 8), casefold=True)
    digest = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 15
    number = (struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7fffffff) % 1_000_000
    return f"{number:06d}"


def _matching_totp_step(secret: str, code: str) -> int | None:
    if not (code.isdigit() and len(code) == 6):
        return None
    current = int(time.time() // 30)
    for step in (current - 1, current, current + 1):
        if hmac.compare_digest(_totp_code(secret, step), code):
            return step
    return None


def _mfa_setting_key(name: str, user: User) -> str:
    # Preserve the existing owner keys during the migration; every secondary
    # administrator receives an independent TOTP secret and recovery-code set.
    return name if _is_owner(user) else f"{name}_user_{user.id}"


def _mfa_value(db: Session, name: str, user: User, default: str = "") -> str:
    return _setting_value(db, _mfa_setting_key(name, user), default)


def _save_mfa_value(db: Session, name: str, value: str, user: User) -> None:
    _save_setting(db, _mfa_setting_key(name, user), value)


def _mfa_enabled(db: Session, user: User) -> bool:
    return _mfa_value(db, "admin_totp_enabled", user).lower() == "true"


def _authorized_admin_identity(user: User, db: Session) -> None:
    if user.role != "admin" or not (_is_owner(user) or user.email.strip().lower() in _allowed_admin_emails(db)):
        raise HTTPException(status_code=403, detail="Accès réservé aux administrateurs autorisés.")


def require_admin_mfa_session(request: Request, user: User, db: Session) -> User:
    """Require this administrator's own configured TOTP session for sensitive routes."""
    _authorized_admin_identity(user, db)
    if not _mfa_enabled(db, user) or not _mfa_cookie_valid(request, user):
        raise HTTPException(status_code=428, detail="Validation Google Authenticator requise.")
    return user


def _mfa_cookie_valid(request: Request, user: User) -> bool:
    token = request.cookies.get("algo_admin_mfa")
    if not token:
        return False
    try:
        payload = URLSafeTimedSerializer(_mfa_signing_secret(), salt="algo-admin-mfa").loads(token, max_age=43200)
        return payload.get("uid") == user.id and payload.get("email") == user.email.strip().lower()
    except (BadSignature, SignatureExpired, HTTPException, TypeError, ValueError):
        return False


def _owner_identity(user: User) -> None:
    if user.role != "admin" or not _is_owner(user):
        raise HTTPException(status_code=403, detail="Cette action est réservée à l’administrateur principal.")


def require_admin(request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> User:
    _authorized_admin_identity(user, db)
    allowed = {"/api/admin/mfa/status", "/api/admin/mfa/challenge", "/api/admin/mfa/setup", "/api/admin/mfa/confirm", "/api/admin/mfa/verify", "/api/admin/mfa/disable"}
    if request.url.path not in allowed:
        require_admin_mfa_session(request, user, db)
    return user




def require_owner(admin: User = Depends(require_admin)) -> User:
    if not _is_owner(admin):
        raise HTTPException(status_code=403, detail="Cette action est réservée à l'administrateur principal.")
    return admin


def _audit(db: Session, actor: User, event_type: str, target_type: str | None = None,
           target_id: str | None = None, details: dict | None = None) -> None:
    db.add(AuditEvent(
        actor_user_id=actor.id,
        event_type=event_type,
        target_type=target_type,
        target_id=target_id,
        details=json.dumps(details or {}, ensure_ascii=False),
    ))


@router.get("/mfa/status")
@limiter.limit("30/minute")
def admin_mfa_status(request: Request, admin: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _authorized_admin_identity(admin, db)
    return {"enabled": _mfa_enabled(db, admin), "verified": _mfa_cookie_valid(request, admin)}

@router.post("/mfa/challenge")
@limiter.limit("30/minute")
def admin_mfa_challenge(request: Request, response: Response, admin: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Invalidate any previous admin MFA session before each console opening."""
    _authorized_admin_identity(admin, db)
    response.delete_cookie("algo_admin_mfa", path="/api", secure=settings.environment.lower() == "production", httponly=True, samesite="strict")
    return {"enabled": _mfa_enabled(db, admin), "verified": False}




@router.post("/mfa/setup")
@limiter.limit("5/minute")
def admin_mfa_setup(request: Request, admin: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _authorized_admin_identity(admin, db)
    if _mfa_enabled(db, admin):
        raise HTTPException(status_code=409, detail="Google Authenticator est déjà activé.")
    secret = base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")
    encrypted = _mfa_cipher().encrypt(secret.encode("ascii")).decode("ascii")
    _save_mfa_value(db, "admin_totp_pending", encrypted, admin)
    _save_mfa_value(db, "admin_totp_pending_until", str(int(time.time()) + 600), admin)
    db.commit()
    issuer = "AlgoConvertisseur"
    uri = f"otpauth://totp/{quote(issuer + ':' + admin.email.strip().lower())}?secret={secret}&issuer={quote(issuer)}&algorithm=SHA1&digits=6&period=30"
    return {"secret": secret, "otpauth_uri": uri, "expires_in": 600}


@router.post("/mfa/confirm")
@limiter.limit("5/minute")
def admin_mfa_confirm(request: Request, response: Response, data: dict, admin: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _authorized_admin_identity(admin, db)
    encrypted = _mfa_value(db, "admin_totp_pending", admin)
    try:
        if int(_mfa_value(db, "admin_totp_pending_until", admin, "0")) < int(time.time()) or not encrypted:
            raise ValueError("expired")
        secret = _mfa_cipher().decrypt(encrypted.encode("ascii")).decode("ascii")
    except (ValueError, InvalidToken, HTTPException):
        raise HTTPException(status_code=400, detail="La configuration a expiré. Recommence la configuration.")
    step = _matching_totp_step(secret, str(data.get("code", "")).strip())
    if step is None:
        raise HTTPException(status_code=400, detail="Code incorrect. Vérifie l’heure du téléphone et réessaie.")
    recovery = [secrets.token_hex(4).upper() for _ in range(6)]
    hashes = [hmac.new(_mfa_signing_secret().encode(), item.encode(), hashlib.sha256).hexdigest() for item in recovery]
    _save_mfa_value(db, "admin_totp_secret", encrypted, admin)
    _save_mfa_value(db, "admin_totp_enabled", "true", admin)
    _save_mfa_value(db, "admin_totp_last_step", str(step), admin)
    _save_mfa_value(db, "admin_totp_recovery", ",".join(hashes), admin)
    _save_mfa_value(db, "admin_totp_pending", "", admin)
    _save_mfa_value(db, "admin_totp_pending_until", "0", admin)
    _audit(db, admin, "admin_mfa_enabled")
    db.commit()
    token = URLSafeTimedSerializer(_mfa_signing_secret(), salt="algo-admin-mfa").dumps({"uid": admin.id, "email": admin.email.strip().lower()})
    response.set_cookie("algo_admin_mfa", token, max_age=43200, httponly=True, secure=settings.environment.lower() == "production", samesite="strict", path="/api")
    return {"enabled": True, "recovery_codes": recovery}


@router.post("/mfa/verify")
@limiter.limit("8/minute")
def admin_mfa_verify(request: Request, response: Response, data: dict, admin: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _authorized_admin_identity(admin, db)
    if not _mfa_enabled(db, admin):
        raise HTTPException(status_code=409, detail="Google Authenticator n’est pas encore activé.")
    try:
        secret = _mfa_cipher().decrypt(_mfa_value(db, "admin_totp_secret", admin).encode("ascii")).decode("ascii")
    except (InvalidToken, ValueError, HTTPException):
        raise HTTPException(status_code=503, detail="Clé MFA illisible. Vérifie ALGO_SESSION_SECRET.")
    code = str(data.get("code", "")).strip().replace(" ", "").upper()
    step = _matching_totp_step(secret, code)
    if step is not None:
        last_step = int(_mfa_value(db, "admin_totp_last_step", admin, "-1"))
        if step <= last_step:
            raise HTTPException(status_code=400, detail="Ce code a déjà été utilisé. Attends le suivant.")
        _save_mfa_value(db, "admin_totp_last_step", str(step), admin)
    else:
        hashes = [item for item in _mfa_value(db, "admin_totp_recovery", admin).split(",") if item]
        candidate = hmac.new(_mfa_signing_secret().encode(), code.encode(), hashlib.sha256).hexdigest()
        matched = next((item for item in hashes if hmac.compare_digest(item, candidate)), None)
        if not matched:
            raise HTTPException(status_code=401, detail="Code Google Authenticator ou code de secours invalide.")
        hashes.remove(matched)
        _save_mfa_value(db, "admin_totp_recovery", ",".join(hashes), admin)
        _audit(db, admin, "admin_mfa_recovery_used", details={"remaining": len(hashes)})
    db.commit()
    token = URLSafeTimedSerializer(_mfa_signing_secret(), salt="algo-admin-mfa").dumps({"uid": admin.id, "email": admin.email.strip().lower()})
    response.set_cookie("algo_admin_mfa", token, max_age=43200, httponly=True, secure=settings.environment.lower() == "production", samesite="strict", path="/api")
    return {"verified": True, "expires_in": 43200}


@router.post("/mfa/disable")
@limiter.limit("5/minute")
def admin_mfa_disable(request: Request, response: Response, data: dict, admin: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _authorized_admin_identity(admin, db)
    if not _mfa_enabled(db, admin):
        return {"enabled": False}
    try:
        secret = _mfa_cipher().decrypt(_mfa_value(db, "admin_totp_secret", admin).encode("ascii")).decode("ascii")
    except (InvalidToken, ValueError, HTTPException):
        raise HTTPException(status_code=503, detail="Clé MFA illisible.")
    step = _matching_totp_step(secret, str(data.get("code", "")).strip())
    if step is None or step <= int(_mfa_value(db, "admin_totp_last_step", admin, "-1")):
        raise HTTPException(status_code=401, detail="Code invalide ou déjà utilisé.")
    for key in ("admin_totp_secret", "admin_totp_enabled", "admin_totp_last_step", "admin_totp_recovery", "admin_totp_pending", "admin_totp_pending_until"):
        _save_mfa_value(db, key, "", admin)
    _audit(db, admin, "admin_mfa_disabled")
    db.commit()
    response.delete_cookie("algo_admin_mfa", path="/api", secure=settings.environment.lower() == "production", httponly=True, samesite="strict")
    return {"enabled": False}


class UserUpdate(BaseModel):
    is_active: bool | None = None
    role: str | None = Field(default=None, pattern="^(user|admin)$")


class CreditUpdate(BaseModel):
    credits: int = Field(ge=0, le=1000)


class DailyCreditLimitUpdate(BaseModel):
    daily_credit_limit: int = Field(ge=1, le=1000)


class BanUserPayload(BaseModel):
    reason: str = Field(min_length=3, max_length=500)
    duration_days: int = Field(ge=0, le=3650)
    scope: str = Field(default="site", pattern="^(site|ai)$")


class MessageReplyPayload(BaseModel):
    reply: str = Field(min_length=2, max_length=4000)


class AdminSettingsUpdate(BaseModel):
    daily_credit_limit: int | None = Field(default=None, ge=1, le=1000)
    registrations_enabled: bool | None = None
    assistant_enabled: bool | None = None
    maintenance_mode: bool | None = None
    site_maintenance_mode: bool | None = None
    announcement: str | None = Field(default=None, max_length=160)


@router.get("/overview")
@limiter.limit("60/minute")
def overview(request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    now = datetime.now(timezone.utc)
    today = now.date().isoformat()
    since = (now.date() - timedelta(days=6)).isoformat()

    # Regrouper les compteurs indépendants dans une seule requête SQL réduit
    # les allers-retours à Neon sans changer les statistiques affichées.
    counts = db.execute(select(
        select(func.count(User.id)).scalar_subquery(),
        select(func.coalesce(func.sum(case((User.is_active.is_(True), 1), else_=0)), 0)).scalar_subquery(),
        select(func.coalesce(func.sum(case((User.email_verified_at.is_not(None), 1), else_=0)), 0)).scalar_subquery(),
        select(func.coalesce(func.sum(case((func.date(User.created_at) == now.date(), 1), else_=0)), 0)).scalar_subquery(),
        select(func.coalesce(func.sum(case((User.last_seen_at >= now - timedelta(minutes=5), 1), else_=0)), 0)).scalar_subquery(),
        select(func.coalesce(func.sum(case((User.is_active.is_(False), 1), else_=0)), 0)).scalar_subquery(),
        select(func.count(UserExample.id)).scalar_subquery(),
        select(func.count(FeedbackMessage.id)).where(FeedbackMessage.status == "new").scalar_subquery(),
        select(func.count(AuditEvent.id)).where(AuditEvent.event_type == "translation_completed").scalar_subquery(),
        select(func.coalesce(func.sum(DailyUsage.credits_used), 0)).where(DailyUsage.usage_date == today).scalar_subquery(),
    )).one()
    (
        total_users, active_users, verified_users, new_today, online_users,
        banned_users, total_examples, pending_messages, total_translations,
        credits_used_today,
    ) = (int(value or 0) for value in counts)

    usage_rows = db.execute(
        select(DailyUsage.usage_date, func.sum(DailyUsage.credits_used))
        .where(DailyUsage.usage_date >= since)
        .group_by(DailyUsage.usage_date)
        .order_by(DailyUsage.usage_date.asc())
    ).all()
    usage = [{"date": day, "credits_used": max(0, int(count or 0))} for day, count in usage_rows]
    translation_rows = db.execute(
        select(func.date(AuditEvent.created_at), func.count(AuditEvent.id))
        .where(
            AuditEvent.event_type == "translation_completed",
            AuditEvent.created_at >= datetime.combine(
                now.date() - timedelta(days=6), datetime.min.time(), tzinfo=timezone.utc
            ),
        )
        .group_by(func.date(AuditEvent.created_at))
        .order_by(func.date(AuditEvent.created_at).asc())
    ).all()
    daily_translations = [{"date": str(day), "translations": int(count or 0)} for day, count in translation_rows]

    recent_users = db.scalars(select(User).order_by(User.created_at.desc()).limit(8)).all()
    setting_keys = ["daily_credit_limit"] + [f"ai_banned_user_{user.id}" for user in recent_users]
    setting_rows = db.scalars(select(AppSetting).where(AppSetting.key.in_(setting_keys))).all()
    setting_values = {item.key: item.value for item in setting_rows}
    try:
        daily_credit_limit = int(setting_values.get("daily_credit_limit", DEFAULT_DAILY_CREDIT_LIMIT))
    except (TypeError, ValueError):
        daily_credit_limit = DEFAULT_DAILY_CREDIT_LIMIT
    if not 1 <= daily_credit_limit <= 1000:
        daily_credit_limit = DEFAULT_DAILY_CREDIT_LIMIT
    ai_ban_settings = {
        f"ai_banned_user_{user.id}": setting_values.get(f"ai_banned_user_{user.id}", "").lower() == "true"
        for user in recent_users
    }
    recent_events = db.scalars(
        select(AuditEvent)
        .where(AuditEvent.event_type != "translation_completed")
        .order_by(AuditEvent.created_at.desc())
        .limit(12)
    ).all()
    return {
        "admin": {"id": admin.id, "email": admin.email, "display_name": admin.display_name},
        "stats": {
            "total_users": total_users, "active_users": active_users,
            "verified_users": verified_users, "new_today": new_today,
            "total_examples": total_examples,
            "pending_messages": pending_messages,
            "online_users": online_users,
            "banned_users": banned_users,
            "total_translations": max(0, total_translations),
            "credits_used_today": max(0, credits_used_today),
        },
        "daily_usage": usage,
        "daily_translations": daily_translations,
        "recent_users": [{
            "id": user.id, "email": user.email, "display_name": user.display_name,
            "role": user.role, "is_owner": user.email.strip().lower() == (settings.admin_email or "").strip().lower(),
            "is_active": user.is_active,
            "ai_banned": ai_ban_settings.get(f"ai_banned_user_{user.id}", False),
            "email_verified": user.email_verified_at is not None,
            "created_at": user.created_at.isoformat(),
        } for user in recent_users],
        "recent_events": [{
            "id": event.id, "event_type": event.event_type, "target_type": event.target_type,
            "target_id": event.target_id, "details": event.details,
            "created_at": event.created_at.isoformat(),
        } for event in recent_events],
        "daily_credit_limit": daily_credit_limit,
    }


@router.get("/users")
@limiter.limit("60/minute")
def list_users(
    request: Request,
    q: str = Query(default="", max_length=200),
    offset: int = Query(default=0, ge=0, le=100000),
    limit: int = Query(default=25, ge=1, le=100),
    status: str = Query(default="all", pattern="^(all|online|banned|active)$"),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    daily_credit_limit = get_daily_credit_limit(db)
    stmt = select(User)
    count_stmt = select(func.count(User.id))
    now = datetime.now(timezone.utc)
    if status == "online":
        condition = User.last_seen_at >= now - timedelta(minutes=5)
        stmt = stmt.where(condition)
        count_stmt = count_stmt.where(condition)
    elif status == "banned":
        condition = User.is_active.is_(False)
        stmt = stmt.where(condition)
        count_stmt = count_stmt.where(condition)
    elif status == "active":
        condition = User.is_active.is_(True)
        stmt = stmt.where(condition)
        count_stmt = count_stmt.where(condition)
    if q.strip():
        term = f"%{q.strip().lower()}%"
        condition = or_(func.lower(User.email).like(term), func.lower(func.coalesce(User.display_name, "")).like(term))
        stmt = stmt.where(condition)
        count_stmt = count_stmt.where(condition)
    total = db.scalar(count_stmt) or 0
    users = db.scalars(stmt.order_by(User.created_at.desc()).offset(offset).limit(limit)).all()
    ids = [u.id for u in users]
    usage_map = {}
    ai_ban_map = {}
    if ids:
        today = datetime.now(timezone.utc).date().isoformat()
        usage_rows = db.scalars(
            select(DailyUsage).where(
                DailyUsage.user_id.in_(ids),
                DailyUsage.usage_date == today,
            )
        ).all()
        usage_map = {row.user_id: row.credits_used for row in usage_rows}
        # Une seule requête pour tous les utilisateurs de la page (au lieu
        # d'une requête AppSetting par utilisateur).
        ban_keys = [f"ai_banned_user_{user_id}" for user_id in ids]
        ban_rows = db.scalars(select(AppSetting).where(AppSetting.key.in_(ban_keys))).all()
        ban_values = {row.key: row.value.lower() == "true" for row in ban_rows}
        ai_ban_map = {
            user_id: ban_values.get(f"ai_banned_user_{user_id}", False)
            for user_id in ids
        }
    return {
        "total": total, "offset": offset, "limit": limit,
        "users": [{
            "id": u.id, "email": u.email, "display_name": u.display_name,
            "role": u.role, "is_active": u.is_active, "ai_banned": ai_ban_map.get(u.id, False),
            "email_verified": u.email_verified_at is not None,
            "created_at": u.created_at.isoformat(),
            "last_seen_at": u.last_seen_at.isoformat() if u.last_seen_at else None,
            "online": bool(u.last_seen_at and (now - (u.last_seen_at if u.last_seen_at.tzinfo else u.last_seen_at.replace(tzinfo=timezone.utc))).total_seconds() <= 300),
            "translation_count": max(0, int(u.translation_count or 0)),
            "ban_reason": u.ban_reason,
            "banned_until": u.banned_until.isoformat() if u.banned_until else None,
            "credits_used_today": max(0, usage_map.get(u.id, 0)),
            "credits_remaining_today": max(0, daily_credit_limit - usage_map.get(u.id, 0)),
        } for u in users],
    }


@router.patch("/users/{user_id}")
@limiter.limit("20/minute")
def update_user(
    request: Request,
    user_id: int,
    data: UserUpdate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=404, detail="Utilisateur introuvable.")
    if target.id == admin.id and data.is_active is False:
        raise HTTPException(status_code=400, detail="Tu ne peux pas désactiver ton propre compte.")
    changes = {}
    if data.role is not None:
        if not _is_owner(admin):
            raise HTTPException(status_code=403, detail="Seul l'administrateur principal peut modifier les droits.")
        if target.id == admin.id or target.email.strip().lower() == (settings.admin_email or "").strip().lower():
            raise HTTPException(status_code=400, detail="Le compte administrateur principal est protégé.")
        allowed = _allowed_admin_emails(db)
        if data.role == "admin":
            allowed.add(target.email.strip().lower())
            target.role = "admin"
        else:
            allowed.discard(target.email.strip().lower())
            target.role = "user"
        setting = db.get(AppSetting, "admin_emails")
        serialized = json.dumps(sorted(allowed), ensure_ascii=False)
        if setting is None:
            db.add(AppSetting(key="admin_emails", value=serialized))
        else:
            setting.value = serialized
        changes["role"] = data.role
    if target.email.strip().lower() == (settings.admin_email or "").strip().lower() and data.is_active is False:
        raise HTTPException(status_code=400, detail="Le compte administrateur officiel ne peut pas être désactivé depuis cette console.")
    if data.is_active is not None and target.is_active != data.is_active:
        target.is_active = data.is_active
        changes["is_active"] = data.is_active
    if changes:
        _audit(db, admin, "admin_user_updated", "user", str(target.id), changes)
        db.commit()
    return {
        "id": target.id, "email": target.email, "role": target.role,
        "is_active": target.is_active, "email_verified": target.email_verified_at is not None,
    }


@router.put("/users/{user_id}/credits")
@limiter.limit("20/minute")
def set_user_credits(
    request: Request,
    user_id: int,
    data: CreditUpdate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=404, detail="Utilisateur introuvable.")
    daily_limit = get_daily_credit_limit(db)
    if data.credits > daily_limit:
        raise HTTPException(status_code=422, detail=f"Le maximum actuel est de {daily_limit} crédits.")
    today = datetime.now(timezone.utc).date().isoformat()
    used = daily_limit - data.credits
    dialect = db.get_bind().dialect.name
    insert_statement = pg_insert if dialect == "postgresql" else sqlite_insert
    statement = insert_statement(DailyUsage).values(
        user_id=target.id, usage_date=today, credits_used=used
    ).on_conflict_do_update(
        index_elements=[DailyUsage.user_id, DailyUsage.usage_date],
        set_={"credits_used": used},
    )
    db.execute(statement)
    _audit(db, admin, "admin_user_credits_set", "user", str(target.id), {
        "credits_remaining": data.credits, "usage_date": today,
    })
    db.commit()
    return {
        "user_id": target.id, "credits_remaining": data.credits,
        "daily_credit_limit": daily_limit, "usage_date": today,
    }


@router.get("/settings")
@limiter.limit("30/minute")
def get_admin_settings(
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    keys = (
        "daily_credit_limit", "registrations_enabled", "assistant_enabled",
        "maintenance_mode", "site_maintenance_mode", "announcement",
    )
    rows = db.scalars(select(AppSetting).where(AppSetting.key.in_(keys))).all()
    values = {item.key: item.value for item in rows}

    def read_bool(key: str, default: bool) -> bool:
        value = values.get(key)
        return default if value is None else value.lower() == "true"

    try:
        daily_limit = int(values.get("daily_credit_limit", DEFAULT_DAILY_CREDIT_LIMIT))
    except (TypeError, ValueError):
        daily_limit = DEFAULT_DAILY_CREDIT_LIMIT
    return {
        "daily_credit_limit": max(1, min(1000, daily_limit)),
        "default_daily_credit_limit": DEFAULT_DAILY_CREDIT_LIMIT,
        "registrations_enabled": read_bool("registrations_enabled", True),
        "assistant_enabled": read_bool("assistant_enabled", True),
        "maintenance_mode": read_bool("maintenance_mode", False),
        "site_maintenance_mode": read_bool("site_maintenance_mode", False),
        "announcement": values.get("announcement", ""),
    }


@router.put("/settings")
@limiter.limit("10/minute")
def update_admin_settings(
    request: Request,
    data: AdminSettingsUpdate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    changes = data.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=422, detail="Aucun réglage à enregistrer.")
    if any(key in changes for key in ("registrations_enabled", "maintenance_mode", "site_maintenance_mode")) and not _is_owner(admin):
        raise HTTPException(status_code=403, detail="Seul l'administrateur principal peut modifier ces réglages.")

    rows = db.scalars(select(AppSetting).where(AppSetting.key.in_(tuple(changes)))).all()
    settings_by_key = {item.key: item for item in rows}
    values = {key: item.value for key, item in settings_by_key.items()}
    for key, value in changes.items():
        serialized = str(value).lower() if isinstance(value, bool) else str(value)
        previous = values.get(key)
        if key == "daily_credit_limit":
            try:
                previous = int(previous) if previous is not None else DEFAULT_DAILY_CREDIT_LIMIT
            except (TypeError, ValueError):
                previous = DEFAULT_DAILY_CREDIT_LIMIT
        if previous == (value if key == "daily_credit_limit" else serialized):
            continue
        setting = settings_by_key.get(key)
        if setting is None:
            setting = AppSetting(key=key, value=serialized)
            db.add(setting)
            settings_by_key[key] = setting
        else:
            setting.value = serialized
        values[key] = serialized
        event_type = "admin_daily_credit_limit_updated" if key == "daily_credit_limit" else "admin_setting_updated"
        audit_previous = previous
        audit_current = int(value) if key == "daily_credit_limit" else serialized
        _audit(db, admin, event_type, "setting", key, {
            "previous": audit_previous, "current": audit_current,
        })
    db.commit()

    def read_bool(key: str, default: bool) -> bool:
        value = values.get(key)
        return default if value is None else value.lower() == "true"

    try:
        daily_limit = int(values.get("daily_credit_limit", DEFAULT_DAILY_CREDIT_LIMIT))
    except (TypeError, ValueError):
        daily_limit = DEFAULT_DAILY_CREDIT_LIMIT
    return {
        "daily_credit_limit": max(1, min(1000, daily_limit)),
        "registrations_enabled": read_bool("registrations_enabled", True),
        "assistant_enabled": read_bool("assistant_enabled", True),
        "maintenance_mode": read_bool("maintenance_mode", False),
        "site_maintenance_mode": read_bool("site_maintenance_mode", False),
        "announcement": values.get("announcement", ""),
    }


@router.get("/events")
@limiter.limit("60/minute")
def list_events(
    request: Request,
    offset: int = Query(default=0, ge=0, le=100000),
    limit: int = Query(default=50, ge=1, le=100),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    total = db.scalar(select(func.count(AuditEvent.id)).where(AuditEvent.event_type != "translation_completed")) or 0
    events = db.scalars(select(AuditEvent).where(AuditEvent.event_type != "translation_completed").order_by(AuditEvent.created_at.desc()).offset(offset).limit(limit)).all()
    return {
        "total": total, "offset": offset, "limit": limit,
        "events": [{
            "id": e.id, "actor_user_id": e.actor_user_id,
            "event_type": e.event_type, "target_type": e.target_type,
            "target_id": e.target_id, "details": e.details,
            "created_at": e.created_at.isoformat(),
        } for e in events],
    }


class FeedbackStatusUpdate(BaseModel):
    status: str = Field(pattern="^(new|resolved)$")


@router.get("/messages")
@limiter.limit("60/minute")
def list_messages(
    request: Request,
    status: str = Query(default="all", pattern="^(all|new|resolved)$"),
    q: str = Query(default="", max_length=200),
    offset: int = Query(default=0, ge=0, le=100000),
    limit: int = Query(default=25, ge=1, le=100),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    stmt = select(FeedbackMessage)
    count_stmt = select(func.count(FeedbackMessage.id))
    if status != "all":
        stmt = stmt.where(FeedbackMessage.status == status)
        count_stmt = count_stmt.where(FeedbackMessage.status == status)
    if q.strip():
        term = f"%{q.strip().lower()}%"
        condition = or_(
            func.lower(FeedbackMessage.subject).like(term),
            func.lower(FeedbackMessage.message).like(term),
            func.lower(FeedbackMessage.email).like(term),
            func.lower(FeedbackMessage.reason).like(term),
        )
        stmt = stmt.where(condition)
        count_stmt = count_stmt.where(condition)
    total = db.scalar(count_stmt) or 0
    rows = db.scalars(
        stmt.order_by(FeedbackMessage.created_at.desc(), FeedbackMessage.id.desc())
        .offset(offset).limit(limit)
    ).all()
    return {
        "total": total, "offset": offset, "limit": limit, "status": status,
        "messages": [{
            "id": item.id, "user_id": item.user_id, "reason": item.reason,
            "subject": item.subject, "message": item.message, "email": item.email,
            "algorithm": item.algorithm, "status": item.status,
            "created_at": item.created_at.isoformat(),
            "resolved_at": item.resolved_at.isoformat() if item.resolved_at else None,
            "admin_reply": item.admin_reply,
            "replied_at": item.replied_at.isoformat() if item.replied_at else None,
        } for item in rows],
    }


@router.patch("/messages/{message_id}")
@limiter.limit("30/minute")
def update_message_status(
    request: Request,
    message_id: int,
    data: FeedbackStatusUpdate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    item = db.get(FeedbackMessage, message_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Message introuvable.")
    if item.status != data.status:
        item.status = data.status
        item.resolved_at = datetime.now(timezone.utc) if data.status == "resolved" else None
        item.resolved_by_user_id = admin.id if data.status == "resolved" else None
        _audit(db, admin, "admin_feedback_status_updated", "feedback", str(item.id), {"status": data.status})
        db.commit()
    return {
        "id": item.id, "status": item.status,
        "resolved_at": item.resolved_at.isoformat() if item.resolved_at else None,
    }


@router.get("/examples")
@limiter.limit("60/minute")
def list_examples(
    request: Request,
    q: str = Query(default="", max_length=200),
    offset: int = Query(default=0, ge=0, le=100000),
    limit: int = Query(default=25, ge=1, le=100),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    stmt = select(UserExample, User).outerjoin(User, UserExample.user_id == User.id)
    count_stmt = select(func.count(UserExample.id))
    if q.strip():
        term = f"%{q.strip().lower()}%"
        condition = or_(
            func.lower(UserExample.title).like(term),
            func.lower(UserExample.algorithm).like(term),
            func.lower(func.coalesce(User.email, "")).like(term),
            func.lower(func.coalesce(User.display_name, "")).like(term),
        )
        stmt = stmt.where(condition)
        count_stmt = count_stmt.select_from(UserExample).outerjoin(
            User, UserExample.user_id == User.id
        ).where(condition)
    total = db.scalar(count_stmt) or 0
    rows = db.execute(
        stmt.order_by(UserExample.created_at.desc(), UserExample.id.desc())
        .offset(offset).limit(limit)
    ).all()
    return {
        "total": total, "offset": offset, "limit": limit,
        "examples": [{
            "id": example.id,
            "title": example.title,
            "algorithm": example.algorithm,
            "user_id": example.user_id,
            "user_email": owner.email if owner else None,
            "user_name": owner.display_name if owner else None,
            "created_at": example.created_at.isoformat(),
            "updated_at": example.updated_at.isoformat(),
            "is_public": example.is_public,
        } for example, owner in rows],
    }


@router.get("/errors")
@limiter.limit("30/minute")
def list_errors(
    request: Request,
    offset: int = Query(default=0, ge=0, le=100000),
    limit: int = Query(default=50, ge=1, le=100),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    total = db.scalar(select(func.count(ErrorLog.id)).where(ErrorLog.resolved_at.is_(None))) or 0
    rows = db.scalars(
        select(ErrorLog).where(ErrorLog.resolved_at.is_(None))
        .order_by(ErrorLog.created_at.desc(), ErrorLog.id.desc())
        .offset(offset).limit(limit)
    ).all()
    unresolved = total
    return {
        "total": total, "unresolved": unresolved, "offset": offset, "limit": limit,
        "errors": [{
            "id": row.id, "method": row.method, "path": row.path,
            "status_code": row.status_code, "error_type": row.error_type,
            "message": row.message, "created_at": row.created_at.isoformat(),
            "resolved": row.resolved_at is not None,
            "resolved_at": row.resolved_at.isoformat() if row.resolved_at else None,
        } for row in rows],
    }


@router.get("/assistant")
@limiter.limit("30/minute")
def assistant_status(
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Return safe AI configuration and aggregate provider usage for the owner."""
    from datetime import datetime, timedelta, timezone
    from .config import get_settings

    settings = get_settings()
    providers = [
        {"name": "Gemini", "configured": bool(settings.gemini_api_key), "model": settings.gemini_model, "order": 1, "supports_images": True},
        {"name": "Groq", "configured": bool(settings.groq_api_key), "model": settings.groq_model, "order": 2, "supports_images": False},
        {"name": "OpenRouter", "configured": bool(settings.openrouter_api_key), "model": settings.openrouter_model, "order": 3, "supports_images": False},
    ]
    since = datetime.now(timezone.utc) - timedelta(days=7)
    rows = db.execute(
        select(AuditEvent.target_id, func.count(AuditEvent.id))
        .where(AuditEvent.event_type == "ai_provider_used", AuditEvent.created_at >= since)
        .group_by(AuditEvent.target_id)
    ).all()
    usage = {name: int(count) for name, count in rows if name}
    today = datetime.now(timezone.utc).date().isoformat()
    questions_today = db.scalar(select(func.coalesce(func.sum(DailyUsage.credits_used), 0)).where(DailyUsage.usage_date == today)) or 0
    users_today = db.scalar(select(func.count(DailyUsage.id)).where(DailyUsage.usage_date == today, DailyUsage.credits_used > 0)) or 0
    average_credits_per_user_today = round(max(0, int(questions_today)) / users_today, 2) if users_today else 0
    top_rows = db.execute(
        select(User.id, User.email, User.display_name, DailyUsage.credits_used)
        .join(DailyUsage, DailyUsage.user_id == User.id)
        .where(DailyUsage.usage_date == today)
        .order_by(DailyUsage.credits_used.desc()).limit(5)
    ).all()
    return {
        "providers": providers,
        "fallback_order": ["Gemini", "Groq", "OpenRouter"],
        "usage_7d": [{"provider": item["name"], "requests": usage.get(item["name"], 0)} for item in providers],
        "total_requests_7d": sum(usage.values()),
        "questions_today": max(0, int(questions_today)),
        "users_today": users_today,
        "average_credits_per_user_today": average_credits_per_user_today,
        "daily_credit_limit": get_daily_credit_limit(db),
        "top_users_today": [{"id": row.id, "email": row.email, "display_name": row.display_name,
                            "credits_used": max(0, int(row.credits_used or 0))} for row in top_rows],
        "tracking_note": "Les statistiques commencent à être collectées à partir de l’activation de cette version. Aucun contenu de conversation n’est conservé dans ces statistiques.",
    }




@router.get("/users/{user_id}")
@limiter.limit("30/minute")
def user_detail(request: Request, user_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=404, detail="Utilisateur introuvable.")
    events = db.scalars(select(AuditEvent).where(
        AuditEvent.target_type == "user", AuditEvent.target_id == str(user_id)
    ).order_by(AuditEvent.created_at.desc()).limit(30)).all()
    usage = db.scalars(select(DailyUsage).where(DailyUsage.user_id == user_id)
                       .order_by(DailyUsage.usage_date.desc()).limit(30)).all()
    return {
        "user": {"id": target.id, "email": target.email, "display_name": target.display_name,
                 "role": target.role, "is_owner": target.email.strip().lower() == (settings.admin_email or "").strip().lower(),
            "is_active": target.is_active,
                 "email_verified": target.email_verified_at is not None,
                 "created_at": target.created_at.isoformat(),
                 "last_seen_at": target.last_seen_at.isoformat() if target.last_seen_at else None,
                 "translation_count": target.translation_count, "ban_reason": target.ban_reason,
                 "banned_until": target.banned_until.isoformat() if target.banned_until else None},
        "usage": [{"date": row.usage_date, "credits_used": row.credits_used} for row in usage],
        "sanctions": [{"event_type": event.event_type, "details": event.details,
                       "created_at": event.created_at.isoformat()} for event in events
                      if event.event_type in {"admin_user_banned", "admin_user_unbanned"}],
    }


@router.post("/users/{user_id}/ban")
@limiter.limit("10/minute")
def ban_user(request: Request, user_id: int, data: BanUserPayload, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=404, detail="Utilisateur introuvable.")
    if target.id == admin.id or target.email.strip().lower() == (settings.admin_email or "").strip().lower() or target.role == "admin":
        raise HTTPException(status_code=400, detail="Ce compte administrateur est protégé.")
    now = datetime.now(timezone.utc)
    if data.scope == "ai":
        setting = db.get(AppSetting, f"ai_banned_user_{target.id}")
        if setting is None:
            db.add(AppSetting(key=f"ai_banned_user_{target.id}", value="true"))
        else:
            setting.value = "true"
        _audit(db, admin, "admin_user_ai_banned", "user", str(target.id), {"reason": data.reason.strip()})
        db.commit()
        return {"id": target.id, "scope": "ai", "ai_banned": True}
    target.is_active = False
    target.ban_reason = data.reason.strip()
    target.banned_until = now + timedelta(days=data.duration_days) if data.duration_days else None
    _audit(db, admin, "admin_user_site_banned", "user", str(target.id), {
        "reason": target.ban_reason, "duration_days": data.duration_days,
        "banned_until": target.banned_until.isoformat() if target.banned_until else None,
    })
    db.commit()
    return {"id": target.id, "scope": "site", "is_active": False, "ban_reason": target.ban_reason,
            "banned_until": target.banned_until.isoformat() if target.banned_until else None}


@router.post("/users/{user_id}/unban")
@limiter.limit("10/minute")
def unban_user(request: Request, user_id: int, scope: str = Query(default="site", pattern="^(site|ai)$"), admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=404, detail="Utilisateur introuvable.")
    if target.email.strip().lower() == (settings.admin_email or "").strip().lower() or target.role == "admin":
        raise HTTPException(status_code=400, detail="Ce compte administrateur est protégé.")
    if scope == "ai":
        setting = db.get(AppSetting, f"ai_banned_user_{target.id}")
        if setting is not None:
            db.delete(setting)
        _audit(db, admin, "admin_user_ai_unbanned", "user", str(target.id), {})
        db.commit()
        return {"id": target.id, "scope": "ai", "ai_banned": False}
    target.is_active = True
    target.ban_reason = None
    target.banned_until = None
    _audit(db, admin, "admin_user_site_unbanned", "user", str(target.id), {})
    db.commit()
    return {"id": target.id, "scope": "site", "is_active": True}


@router.delete("/users/{user_id}")
@limiter.limit("5/minute")
def delete_user(request: Request, user_id: int, admin: User = Depends(require_owner), db: Session = Depends(get_db)):
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=404, detail="Utilisateur introuvable.")
    if target.id == admin.id or target.email.strip().lower() == (settings.admin_email or "").strip().lower() or target.role == "admin":
        raise HTTPException(status_code=400, detail="Ce compte administrateur est protégé.")
    if target.firebase_uid:
        try:
            firebase_auth.delete_user(target.firebase_uid, app=get_firebase_app())
        except firebase_auth.UserNotFoundError:
            pass
        except Exception:
            raise HTTPException(status_code=502, detail="La suppression du compte Firebase a échoué. Aucune donnée locale n'a été supprimée.")
    _audit(db, admin, "admin_user_deleted", "user", str(target.id), {"email": target.email})
    db.delete(target)
    db.commit()
    return {"deleted": True, "id": user_id}


@router.post("/messages/{message_id}/reply")
@limiter.limit("10/minute")
def reply_to_message(request: Request, message_id: int, data: MessageReplyPayload, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    item = db.get(FeedbackMessage, message_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Message introuvable.")
    recipient = (item.email or "").strip()
    if not recipient:
        raise HTTPException(status_code=422, detail="Ce message ne contient aucune adresse e-mail de réponse.")
    reply = data.reply.strip()
    try:
        send_auth_email(recipient, "Réponse à ton message — AlgoConvertisseur",
                        f"Bonjour,\\n\\n{reply}\\n\\nL'équipe AlgoConvertisseur",
                        "<div style='font-family:Arial,sans-serif;line-height:1.7'>Bonjour,<br><br>"
                        + html.escape(reply).replace("\\n", "<br>")
                        + "<br><br>L'équipe AlgoConvertisseur</div>")
    except Exception:
        raise HTTPException(status_code=502, detail="L'envoi de la réponse a échoué. Le message n'a pas été marqué comme traité.")
    item.admin_reply = reply
    item.replied_at = datetime.now(timezone.utc)
    item.status = "resolved"
    item.resolved_at = item.replied_at
    item.resolved_by_user_id = admin.id
    _audit(db, admin, "admin_feedback_replied", "feedback", str(item.id), {"recipient": recipient})
    db.commit()
    return {"id": item.id, "status": item.status, "admin_reply": item.admin_reply,
            "replied_at": item.replied_at.isoformat()}


@router.patch("/examples/{example_id}")
@limiter.limit("20/minute")
def update_example(request: Request, example_id: int, data: dict, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    if set(data) != {"is_public"} or not isinstance(data.get("is_public"), bool):
        raise HTTPException(status_code=422, detail="Seul le statut de publication peut être modifié.")
    example = db.get(UserExample, example_id)
    if example is None:
        raise HTTPException(status_code=404, detail="Exemple introuvable.")
    example.is_public = data["is_public"]
    _audit(db, admin, "admin_example_published" if example.is_public else "admin_example_unpublished",
           "example", str(example.id), {"title": example.title})
    db.commit()
    return {"id": example.id, "is_public": example.is_public}


@router.delete("/examples/{example_id}")
@limiter.limit("10/minute")
def delete_example(request: Request, example_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    example = db.get(UserExample, example_id)
    if example is None:
        raise HTTPException(status_code=404, detail="Exemple introuvable.")
    title = example.title
    db.delete(example)
    _audit(db, admin, "admin_example_deleted", "example", str(example_id), {"title": title})
    db.commit()
    return {"deleted": True, "id": example_id}


@router.patch("/errors/{error_id}")
@limiter.limit("20/minute")
def resolve_error(request: Request, error_id: int, data: dict, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    if set(data) != {"resolved"} or not isinstance(data.get("resolved"), bool):
        raise HTTPException(status_code=422, detail="Statut d'erreur invalide.")
    error = db.get(ErrorLog, error_id)
    if error is None:
        raise HTTPException(status_code=404, detail="Erreur introuvable.")
    error.resolved_at = datetime.now(timezone.utc) if data["resolved"] else None
    _audit(db, admin, "admin_error_resolved" if data["resolved"] else "admin_error_reopened",
           "error", str(error.id), {"path": error.path})
    db.commit()
    return {"id": error.id, "resolved": error.resolved_at is not None}


@router.get("/server")
@limiter.limit("30/minute")
def server_status(request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """Expose safe runtime diagnostics without revealing infrastructure secrets."""
    database_engine = db.get_bind()
    database_status = "online"
    response_time_started = time.monotonic()
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        database_status = "unavailable"
        db.rollback()
    database_response_ms = round((time.monotonic() - response_time_started) * 1000, 2)
    uptime_seconds = max(0, int(time.monotonic() - SERVER_STARTED_MONOTONIC))
    return {
        "service": "AlgoConvertisseur API",
        "status": "online" if database_status == "online" else "degraded",
        "environment": settings.environment,
        "python_version": platform.python_version(),
        "runtime": platform.system(),
        "started_at": SERVER_STARTED_AT.isoformat(),
        "uptime_seconds": uptime_seconds,
        "database": {"status": database_status, "engine": database_engine.dialect.name, "response_ms": database_response_ms},
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "security_note": "Aucune clé API, chaîne de connexion, variable secrète ou donnée utilisateur n’est exposée.",
    }

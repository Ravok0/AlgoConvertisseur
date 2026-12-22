"""Administrative API for the AlgoConvertisseur owner dashboard."""
import json
import platform
import time
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from .auth import get_current_user
from .chat import DEFAULT_DAILY_CREDIT_LIMIT, get_daily_credit_limit
from .database import get_db
from .limits import limiter
from .config import get_settings
from .models import AppSetting, AuditEvent, DailyUsage, ErrorLog, FeedbackMessage, User, UserExample

settings = get_settings()
SERVER_STARTED_AT = datetime.now(timezone.utc)
SERVER_STARTED_MONOTONIC = time.monotonic()

router = APIRouter(prefix="/api/admin", tags=["admin"])


def require_admin(user: User = Depends(get_current_user)) -> User:
    configured_owner = (settings.admin_email or "").strip().lower()
    if not configured_owner or user.email.strip().lower() != configured_owner or user.role != "admin":
        raise HTTPException(status_code=403, detail="Accès réservé au compte administrateur officiel.")
    return user


def _audit(db: Session, actor: User, event_type: str, target_type: str | None = None,
           target_id: str | None = None, details: dict | None = None) -> None:
    db.add(AuditEvent(
        actor_user_id=actor.id,
        event_type=event_type,
        target_type=target_type,
        target_id=target_id,
        details=json.dumps(details or {}, ensure_ascii=False),
    ))


class UserUpdate(BaseModel):
    is_active: bool | None = None
    role: str | None = Field(default=None, pattern="^(user|admin)$")


class CreditUpdate(BaseModel):
    credits: int = Field(ge=0, le=1000)


class DailyCreditLimitUpdate(BaseModel):
    daily_credit_limit: int = Field(ge=1, le=1000)


@router.get("/overview")
@limiter.limit("60/minute")
def overview(request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    now = datetime.now(timezone.utc)
    daily_credit_limit = get_daily_credit_limit(db)
    today = now.date().isoformat()
    since = (now.date() - timedelta(days=6)).isoformat()
    total_users = db.scalar(select(func.count(User.id))) or 0
    active_users = db.scalar(select(func.count(User.id)).where(User.is_active.is_(True))) or 0
    verified_users = db.scalar(select(func.count(User.id)).where(User.email_verified_at.is_not(None))) or 0
    new_today = db.scalar(select(func.count(User.id)).where(func.date(User.created_at) == now.date())) or 0
    total_examples = db.scalar(select(func.count(UserExample.id))) or 0
    usage_rows = db.execute(
        select(DailyUsage.usage_date, func.sum(DailyUsage.credits_used))
        .where(DailyUsage.usage_date >= since)
        .group_by(DailyUsage.usage_date)
        .order_by(DailyUsage.usage_date.asc())
    ).all()
    usage = [{"date": day, "credits_used": max(0, int(count or 0))} for day, count in usage_rows]
    recent_users = db.scalars(select(User).order_by(User.created_at.desc()).limit(8)).all()
    recent_events = db.scalars(select(AuditEvent).order_by(AuditEvent.created_at.desc()).limit(12)).all()
    credits_used_today = db.scalar(
        select(func.coalesce(func.sum(DailyUsage.credits_used), 0)).where(DailyUsage.usage_date == today)
    ) or 0
    return {
        "admin": {"id": admin.id, "email": admin.email, "display_name": admin.display_name},
        "stats": {
            "total_users": total_users, "active_users": active_users,
            "verified_users": verified_users, "new_today": new_today,
            "total_examples": total_examples,
            "credits_used_today": max(0, int(credits_used_today)),
        },
        "daily_usage": usage,
        "recent_users": [{
            "id": u.id, "email": u.email, "display_name": u.display_name,
            "role": u.role, "is_active": u.is_active,
            "email_verified": u.email_verified_at is not None,
            "created_at": u.created_at.isoformat(),
        } for u in recent_users],
        "recent_events": [{
            "id": e.id, "event_type": e.event_type, "target_type": e.target_type,
            "target_id": e.target_id, "details": e.details,
            "created_at": e.created_at.isoformat(),
        } for e in recent_events],
        "daily_credit_limit": daily_credit_limit,
    }


@router.get("/users")
@limiter.limit("60/minute")
def list_users(
    request: Request,
    q: str = Query(default="", max_length=200),
    offset: int = Query(default=0, ge=0, le=100000),
    limit: int = Query(default=25, ge=1, le=100),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    daily_credit_limit = get_daily_credit_limit(db)
    stmt = select(User)
    count_stmt = select(func.count(User.id))
    if q.strip():
        term = f"%{q.strip().lower()}%"
        condition = or_(func.lower(User.email).like(term), func.lower(func.coalesce(User.display_name, "")).like(term))
        stmt = stmt.where(condition)
        count_stmt = count_stmt.where(condition)
    total = db.scalar(count_stmt) or 0
    users = db.scalars(stmt.order_by(User.created_at.desc()).offset(offset).limit(limit)).all()
    ids = [u.id for u in users]
    usage_map = {}
    if ids:
        today = datetime.now(timezone.utc).date().isoformat()
        for row in db.scalars(select(DailyUsage).where(DailyUsage.user_id.in_(ids), DailyUsage.usage_date == today)).all():
            usage_map[row.user_id] = row.credits_used
    return {
        "total": total, "offset": offset, "limit": limit,
        "users": [{
            "id": u.id, "email": u.email, "display_name": u.display_name,
            "role": u.role, "is_active": u.is_active,
            "email_verified": u.email_verified_at is not None,
            "created_at": u.created_at.isoformat(),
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
    if data.role is not None:
        raise HTTPException(status_code=400, detail="Le rôle administrateur est contrôlé par la configuration sécurisée du serveur.")
    if target.email.strip().lower() == (settings.admin_email or "").strip().lower() and data.is_active is False:
        raise HTTPException(status_code=400, detail="Le compte administrateur officiel ne peut pas être désactivé depuis cette console.")
    changes = {}
    if data.is_active is not None and target.is_active != data.is_active:
        target.is_active = data.is_active
        changes["is_active"] = data.is_active
    if data.role is not None and target.role != data.role:
        target.role = data.role
        changes["role"] = data.role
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
    return {"daily_credit_limit": get_daily_credit_limit(db), "default_daily_credit_limit": DEFAULT_DAILY_CREDIT_LIMIT}


@router.put("/settings")
@limiter.limit("10/minute")
def update_admin_settings(
    request: Request,
    data: DailyCreditLimitUpdate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    setting = db.get(AppSetting, "daily_credit_limit")
    previous = get_daily_credit_limit(db)
    if setting is None:
        setting = AppSetting(key="daily_credit_limit", value=str(data.daily_credit_limit))
        db.add(setting)
    else:
        setting.value = str(data.daily_credit_limit)
    if previous != data.daily_credit_limit:
        _audit(db, admin, "admin_daily_credit_limit_updated", "setting", "daily_credit_limit", {
            "previous": previous, "current": data.daily_credit_limit,
        })
    db.commit()
    return {"daily_credit_limit": data.daily_credit_limit}


@router.get("/events")
@limiter.limit("60/minute")
def list_events(
    request: Request,
    offset: int = Query(default=0, ge=0, le=100000),
    limit: int = Query(default=50, ge=1, le=100),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    total = db.scalar(select(func.count(AuditEvent.id))) or 0
    events = db.scalars(select(AuditEvent).order_by(AuditEvent.created_at.desc()).offset(offset).limit(limit)).all()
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
    total = db.scalar(select(func.count(ErrorLog.id))) or 0
    rows = db.scalars(
        select(ErrorLog).order_by(ErrorLog.created_at.desc(), ErrorLog.id.desc())
        .offset(offset).limit(limit)
    ).all()
    return {
        "total": total, "offset": offset, "limit": limit,
        "errors": [{
            "id": row.id, "method": row.method, "path": row.path,
            "status_code": row.status_code, "error_type": row.error_type,
            "message": row.message, "created_at": row.created_at.isoformat(),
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
    return {
        "providers": providers,
        "fallback_order": ["Gemini", "Groq", "OpenRouter"],
        "usage_7d": [{"provider": item["name"], "requests": usage.get(item["name"], 0)} for item in providers],
        "total_requests_7d": sum(usage.values()),
        "tracking_note": "Les statistiques commencent à être collectées à partir de l’activation de cette version. Aucun contenu de conversation n’est conservé dans ces statistiques.",
    }


@router.get("/server")
@limiter.limit("30/minute")
def server_status(request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """Expose safe runtime diagnostics without revealing infrastructure secrets."""
    database_engine = db.get_bind()
    database_status = "online"
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        database_status = "unavailable"
        db.rollback()
    uptime_seconds = max(0, int(time.monotonic() - SERVER_STARTED_MONOTONIC))
    return {
        "service": "AlgoConvertisseur API",
        "status": "online" if database_status == "online" else "degraded",
        "environment": settings.environment,
        "python_version": platform.python_version(),
        "runtime": platform.system(),
        "started_at": SERVER_STARTED_AT.isoformat(),
        "uptime_seconds": uptime_seconds,
        "database": {"status": database_status, "engine": database_engine.dialect.name},
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "security_note": "Aucune clé API, chaîne de connexion, variable secrète ou donnée utilisateur n’est exposée.",
    }

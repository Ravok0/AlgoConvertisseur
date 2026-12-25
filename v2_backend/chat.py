"""Authenticated chatbot endpoint and atomic daily-credit accounting."""
from datetime import datetime, timezone
import json

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from .ai_service import AIProviderError, generate_chat_reply, transcribe_audio
from .attachments import prepare_attachments
from .auth import get_current_user
from .database import get_db
from .limits import limiter
from .models import AppSetting, AuditEvent, DailyUsage, User
import re

router = APIRouter(prefix="/api/chat", tags=["chat"])
DEFAULT_DAILY_CREDIT_LIMIT = 10
DAILY_CREDIT_LIMIT = DEFAULT_DAILY_CREDIT_LIMIT


def get_daily_credit_limit(db: Session) -> int:
    """Read the persisted global daily quota, falling back safely on fresh installs."""
    setting = db.get(AppSetting, "daily_credit_limit")
    try:
        value = int(setting.value) if setting else DEFAULT_DAILY_CREDIT_LIMIT
    except (TypeError, ValueError):
        value = DEFAULT_DAILY_CREDIT_LIMIT
    return value if 1 <= value <= 1000 else DEFAULT_DAILY_CREDIT_LIMIT


class ChatMessage(BaseModel):
    role: str
    content: str = Field(max_length=4000)

    @field_validator("role")
    @classmethod
    def validate_role(cls, value: str) -> str:
        if value not in {"user", "assistant"}:
            raise ValueError("Rôle de message invalide.")
        return value

    @field_validator("content")
    @classmethod
    def validate_content(cls, value: str) -> str:
        return value.strip()


class ChatAttachment(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    mime_type: str = Field(min_length=1, max_length=120)
    data: str = Field(min_length=1, max_length=5_600_000)


class ChatRequest(BaseModel):
    attachments: list[ChatAttachment] = Field(default_factory=list, max_length=3)
    messages: list[ChatMessage] = Field(min_length=1, max_length=20)
    algorithm: str | None = Field(default=None, max_length=12000)
    translation_error: str | None = Field(default=None, max_length=1500)


def _consume_one_credit(db: Session, user_id: int, daily_limit: int) -> tuple[int, int, str]:
    """Atomically reserve one credit and return its UTC date for an exact refund."""
    usage_date = datetime.now(timezone.utc).date().isoformat()
    dialect = db.get_bind().dialect.name
    insert_statement = pg_insert if dialect == "postgresql" else sqlite_insert
    statement = (
        insert_statement(DailyUsage)
        .values(user_id=user_id, usage_date=usage_date, credits_used=1)
        .on_conflict_do_update(
            index_elements=[DailyUsage.user_id, DailyUsage.usage_date],
            set_={"credits_used": DailyUsage.credits_used + 1},
            where=DailyUsage.credits_used < daily_limit,
        )
        .returning(DailyUsage.credits_used)
    )
    result = db.execute(statement).scalar_one_or_none()
    if result is None:
        db.rollback()
        raise HTTPException(
            status_code=429,
            detail=f"Tu as utilisé tes {daily_limit} crédits gratuits pour aujourd'hui. Reviens demain.",
        )
    db.commit()
    return result, daily_limit - result, usage_date


def _refund_one_credit(db: Session, user_id: int, usage_date: str) -> None:
    """Refund the reserved credit on the original UTC date, even across midnight."""
    db.execute(
        update(DailyUsage)
        .where(
            DailyUsage.user_id == user_id,
            DailyUsage.usage_date == usage_date,
            DailyUsage.credits_used > 0,
        )
        .values(credits_used=DailyUsage.credits_used - 1)
    )
    db.commit()


@router.post("/commands/give10credi")
@limiter.limit("5/minute")
def give_ten_credits(
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Grant ten bonus credits only to an administrator with a valid MFA session."""
    from .admin import require_admin_mfa_session
    require_admin_mfa_session(request, user, db)

    daily_limit = get_daily_credit_limit(db)
    usage_date = datetime.now(timezone.utc).date().isoformat()
    dialect = db.get_bind().dialect.name
    insert_statement = pg_insert if dialect == "postgresql" else sqlite_insert
    statement = (
        insert_statement(DailyUsage)
        .values(user_id=user.id, usage_date=usage_date, credits_used=-daily_limit)
        .on_conflict_do_update(
            index_elements=[DailyUsage.user_id, DailyUsage.usage_date],
            set_={"credits_used": DailyUsage.credits_used - daily_limit},
        )
        .returning(DailyUsage.credits_used)
    )
    try:
        credits_used = db.execute(statement).scalar_one()
        db.add(AuditEvent(
            actor_user_id=user.id,
            event_type="admin_bonus_credits_granted",
            target_type="user",
            target_id=str(user.id),
            details=json.dumps({"credits": daily_limit, "command": "/give10credi", "scope": "utc_day"}),
        ))
        db.commit()
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="Impossible d’ajouter les crédits pour le moment.")

    return {
        "ok": True,
        "message": f"{daily_limit} crédits bonus ont été ajoutés à ton compte pour aujourd’hui.",
        "credits_remaining": max(0, daily_limit - credits_used),
        "daily_credit_limit": daily_limit,
    }


@router.post("/commands/givecredit")
@limiter.limit("5/minute")
def give_test_credits(
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Reset the admin's daily test balance only with a valid MFA session."""
    from .admin import require_admin_mfa_session
    require_admin_mfa_session(request, user, db)

    daily_limit = get_daily_credit_limit(db)
    usage_date = datetime.now(timezone.utc).date().isoformat()
    dialect = db.get_bind().dialect.name
    insert_statement = pg_insert if dialect == "postgresql" else sqlite_insert
    statement = (
        insert_statement(DailyUsage)
        .values(user_id=user.id, usage_date=usage_date, credits_used=0)
        .on_conflict_do_update(
            index_elements=[DailyUsage.user_id, DailyUsage.usage_date],
            set_={"credits_used": 0},
        )
        .returning(DailyUsage.credits_used)
    )
    try:
        credits_used = db.execute(statement).scalar_one()
        db.add(AuditEvent(
            actor_user_id=user.id,
            event_type="admin_test_credits_reset",
            target_type="user",
            target_id=str(user.id),
            details=json.dumps({"credits_remaining": daily_limit, "command": "/givecredit", "scope": "utc_day"}),
        ))
        db.commit()
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="Impossible de réinitialiser les crédits de test.")

    return {
        "ok": True,
        "message": f"Tes crédits de test ont été réinitialisés. Tu as {daily_limit} crédits disponibles aujourd’hui.",
        "credits_remaining": max(0, daily_limit - credits_used),
        "daily_credit_limit": daily_limit,
    }


@router.post("/voice/transcribe")
@limiter.limit("10/minute")
async def transcribe_voice(
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Transcribe Safari/MediaRecorder audio without exposing the Gemini key to clients."""
    banned_setting = db.get(AppSetting, f"ai_banned_user_{user.id}")
    if banned_setting is not None and banned_setting.value.lower() == "true":
        raise HTTPException(status_code=403, detail="Ton accès à l’Assistant IA a été suspendu.")
    assistant_setting = db.get(AppSetting, "assistant_enabled")
    if assistant_setting is not None and assistant_setting.value.lower() == "false":
        raise HTTPException(status_code=503, detail="L'assistant IA est temporairement désactivé.")
    mime_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    allowed_types = {"audio/mp4", "audio/m4a", "audio/aac", "audio/webm", "audio/ogg", "audio/wav", "audio/mpeg"}
    if mime_type not in allowed_types:
        raise HTTPException(status_code=415, detail="Format audio non pris en charge par la transcription.")
    audio = await request.body()
    if not audio:
        raise HTTPException(status_code=400, detail="Aucun enregistrement audio reçu.")
    if len(audio) > 8 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Enregistrement trop long ou trop volumineux. Fais une dictée plus courte.")
    try:
        transcript = await transcribe_audio(audio, mime_type)
    except AIProviderError:
        raise HTTPException(status_code=503, detail="La transcription est momentanément indisponible. Réessaie dans un instant.")
    return {"transcript": transcript}


@router.get("/usage")
def chat_usage(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return the authenticated user's current UTC-day credit balance."""
    daily_limit = get_daily_credit_limit(db)
    usage_date = datetime.now(timezone.utc).date().isoformat()
    usage = db.scalar(
        select(DailyUsage).where(
            DailyUsage.user_id == user.id,
            DailyUsage.usage_date == usage_date,
        )
    )
    used = usage.credits_used if usage else 0
    return {
        "credits_used_today": used,
        "credits_remaining": max(0, daily_limit - used),
        "daily_credit_limit": daily_limit,
        "usage_date": usage_date,
    }


def _is_algorithm_photo_request(question: str, images: list[dict]) -> bool:
    """Detect an attached algorithm photo that the user asks us to correct or translate."""
    if not images:
        return False
    text = question.lower()
    cues = ("algorith", "pseudo-code", "pseudo code", "corrige", "corriger", "correction", "traduire", "traduction", "convertis", "convertir", "code c")
    return any(cue in text for cue in cues)


def _extract_action_proposal(answer: str, current_algorithm: str | None) -> tuple[str, dict | None]:
    """Extract supported actions from closed or EOF-terminated model markers."""
    marker = "[[AC_ACTION]]"
    start = answer.find(marker)
    if start < 0:
        return answer.strip(), None

    # Some model responses omit [[/AC_ACTION]]. Decode one complete JSON value
    # so nested objects and escaped strings are handled correctly.
    payload_text = answer[start + len(marker):].lstrip()
    try:
        raw, consumed = json.JSONDecoder().raw_decode(payload_text)
    except (TypeError, ValueError):
        return answer[:start].rstrip(), None

    trailing = payload_text[consumed:].strip()
    if trailing and trailing != "[[/AC_ACTION]]":
        return answer[:start].rstrip(), None
    proposal = None
    if isinstance(raw, dict) and raw.get("type") == "replace_algorithm":
        algorithm = raw.get("algorithm")
        if isinstance(algorithm, str) and algorithm.strip() and len(algorithm) <= 12000:
            proposal = {"type": "replace_algorithm", "algorithm": algorithm.strip()}
    elif isinstance(raw, dict) and raw.get("type") == "translate":
        if isinstance(current_algorithm, str) and current_algorithm.strip():
            proposal = {"type": "translate"}
    elif isinstance(raw, dict) and raw.get("type") == "create_document_solution":
        filename = raw.get("filename")
        content = raw.get("content")
        algorithm = raw.get("algorithm")
        if (isinstance(filename, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,60}\.txt", filename)
                and isinstance(content, str) and content.strip() and len(content) <= 20000
                and (algorithm is None or (isinstance(algorithm, str) and len(algorithm) <= 12000))):
            proposal = {"type": "create_document_solution", "filename": filename,
                        "content": content.strip(), "algorithm": algorithm.strip() if algorithm else None}
    clean = answer[:start].rstrip()
    return clean, proposal


def _extract_algorithm_block(text: str) -> str | None:
    """Extract a complete algorithm block returned by the vision model."""
    match = re.search(r"\x60{3}(?:algo|algorithm|pseudo[- ]?code)?\s*\n(.*?)\n\x60{3}", text, re.IGNORECASE | re.DOTALL)
    if match:
        return match.group(1).strip()
    candidate = text.strip()
    if re.search(r"(?im)^\s*d[eé]but\s*$", candidate) and re.search(r"(?im)^\s*fin\s*$", candidate):
        return candidate
    return None


async def _answer_algorithm_photo(messages: list[dict], images: list[dict]) -> tuple[str, str]:
    """Read a photographed algorithm and request consent before replacing the editor."""
    extraction_messages = [*messages]
    extraction_messages[-1] = {
        "role": "user",
        "content": (
            messages[-1]["content"]
            + "\n\nTÂCHE SPÉCIALE : lis l'algorithme visible dans la photo. Corrige uniquement les erreurs certaines, sans inventer les parties illisibles. Si une information essentielle est illisible, réponds en commençant par « PHOTO À CLARIFIER : » et indique ce qui manque. Sinon, réponds avec une courte explication suivie d'un seul bloc de code algo contenant l'algorithme complet corrigé. Ne génère PAS de code C et ne lance aucune traduction."
        ),
    }
    vision_answer, provider = await generate_chat_reply(extraction_messages, images=images)
    if vision_answer.lstrip().upper().startswith("PHOTO À CLARIFIER"):
        return vision_answer, provider
    algorithm = _extract_algorithm_block(vision_answer)
    if not algorithm:
        return ("Je n'ai pas pu reconstituer un algorithme complet et fiable depuis cette photo. Envoie une image plus nette ou recopie les lignes illisibles ; je préfère ne pas inventer le code.", provider)
    marker = "[[AC_ACTION]]" + json.dumps(
        {"type": "replace_algorithm", "algorithm": algorithm}, ensure_ascii=False
    ) + "[[/AC_ACTION]]"
    fence = chr(96) * 3
    answer = (
        "J'ai reconstitué l'algorithme de la photo. Vérifie-le ci-dessous. "
        "Si tu m'y autorises, je pourrai remplacer le contenu de l'éditeur. "
        "La traduction C sera une action séparée, après ton accord.\n\n"
        + fence + "algo\n" + algorithm + "\n" + fence + "\n\n" + marker
    )
    return answer, provider

@router.post("")
@limiter.limit("30/minute")
async def chat(
    request: Request,
    payload: ChatRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    banned_setting = db.get(AppSetting, f"ai_banned_user_{user.id}")
    if banned_setting is not None and banned_setting.value.lower() == "true":
        raise HTTPException(status_code=403, detail="Ton accès à l’Assistant IA a été suspendu. Le traducteur classique reste disponible.")
    assistant_setting = db.get(AppSetting, "assistant_enabled")
    if assistant_setting is not None and assistant_setting.value.lower() == "false":
        raise HTTPException(status_code=503, detail="L'assistant IA est temporairement désactivé par l'administration.")
    maintenance_setting = db.get(AppSetting, "maintenance_mode")
    if maintenance_setting is not None and maintenance_setting.value.lower() == "true" and user.role != "admin":
        raise HTTPException(status_code=503, detail="AlgoConvertisseur est temporairement en maintenance.")
    if payload.messages[-1].role != "user":
        raise HTTPException(status_code=400, detail="Le dernier message doit être une question.")
    if not payload.messages[-1].content.strip() and not payload.attachments:
        raise HTTPException(status_code=400, detail="Écris un message ou joins un fichier avant d'envoyer.")
    images, documents = prepare_attachments([item.model_dump() for item in payload.attachments])
    messages = [message.model_dump() for message in payload.messages]
    editor_context = []
    if payload.algorithm and payload.algorithm.strip():
        editor_context.append(
            "Algorithme actuellement présent dans l'éditeur :\n"
            + payload.algorithm.strip()
        )
    if payload.translation_error and payload.translation_error.strip():
        editor_context.append(
            "Dernière erreur de traduction affichée :\n"
            + payload.translation_error.strip()
        )
    for document in documents:
        editor_context.append(
            "Contenu extrait du document joint " + document["name"] + ":\n" + document["text"]
        )
    if payload.attachments and not messages[-1]["content"].strip():
        editor_context.append(
            "L'utilisateur a joint un ou plusieurs fichiers sans ajouter de texte. "
            "Analyse leur contenu et explique les éléments importants de façon pédagogique. "
            "Ne prétends pas connaître une consigne que l'utilisateur n'a pas donnée."
        )
    question_lower = messages[-1]["content"].lower()
    summary_only_cues = ("résume", "resume", "fais un résumé", "faire un résumé",
                         "synthèse", "synthese", "résumé uniquement", "ne résous pas",
                         "ne resous pas", "sans résoudre", "sans resoudre")
    exercise_cues = ("corrige", "corriger", "correction", "résous", "resous", "résoudre",
                     "exercice", "exo", "solution", "fais l'exercice", "faire l'exercice",
                     "algorithme", "écris", "ecris", "calculer", "déterminer", "determiner",
                     "afficher", "saisir", "travail demandé", "travail demande")
    # With a document attached, let the model inspect the extracted statement itself.
    # A user does not need to know the exact wording "résous cet exercice".
    document_exercise = bool(documents) and not any(
        cue in question_lower for cue in summary_only_cues
    )
    if document_exercise:
        messages[-1]["content"] += (
            "\n\nANALYSE INTELLIGENTE DU DOCUMENT JOINT : examine le texte extrait de chaque "
            "document avant de répondre. Détermine toi-même s'il contient un ou plusieurs exercices "
            "(consignes, questions, calculs ou tâches à programmer). Si c'est clairement un exercice "
            "et que l'utilisateur n'a pas demandé explicitement un simple résumé, résous-le directement "
            "et complètement, même si son message est vide ou dit seulement « regarde ce document ». "
            "Ne demande pas à l'utilisateur de reformuler une consigne déjà présente dans le fichier. "
            "Pour un exercice d'algorithmique, rédige un algorithme complet, cohérent et directement "
            "compatible avec AlgoConvertisseur, avec les déclarations de variables et les structures "
            "nécessaires. Affiche cet algorithme dans un bloc ```algo```. Si plusieurs exercices "
            "sont présents, traite-les tous et prépare un algorithme distinct pour chacun ; si un seul "
            "peut être inséré dans l'éditeur, indique clairement lequel. Pour un exercice qui ne demande "
            "pas d'algorithme, donne tout de même sa correction sans inventer de pseudo-code. "
            "Termine par un marqueur [[AC_ACTION]] avec un JSON valide de type create_document_solution, "
            "filename (nom simple terminé par .txt), content (correction complète en texte UTF-8) et "
            "algorithm (algorithme complet seul, ou null si aucun algorithme n'est demandé), puis "
            "[[/AC_ACTION]]. Si le document ne contient pas d'exercice identifiable, dis-le simplement "
            "et demande ce que l'utilisateur souhaite faire. Si l'utilisateur demande explicitement "
            "un résumé ou une explication du document sans résolution, respecte cette demande et "
            "n'ajoute aucun marqueur d'action. Le client proposera séparément le téléchargement, "
            "l'insertion dans le Traducteur et la traduction ; aucun clic ni changement ne doit être "
            "déclenché automatiquement."
        )
    if editor_context:
        messages[-1]["content"] += (
            "\n\n[Contexte de l'éditeur AlgoConvertisseur — utilise-le pour répondre précisément, "
            "sans supposer que le code a été exécuté]\n"
            + "\n\n".join(editor_context)
        )
    # One user request consumes exactly one credit, regardless of provider fallback.
    daily_limit = get_daily_credit_limit(db)
    used, remaining, reservation_date = _consume_one_credit(db, user.id, daily_limit)
    try:
        if _is_algorithm_photo_request(messages[-1]["content"], images):
            answer, provider = await _answer_algorithm_photo(messages, images)
        elif images:
            answer, provider = await generate_chat_reply(messages, images=images)
        else:
            answer, provider = await generate_chat_reply(messages)
    except AIProviderError:
        _refund_one_credit(db, user.id, reservation_date)
        raise HTTPException(
            status_code=503,
            detail="Les services IA ne répondent pas pour le moment. Ton crédit a été conservé. Réessaie dans quelques instants.",
        )
    # Record provider usage for the owner dashboard without storing prompts,
    # attachments, model responses, or credentials.
    try:
        db.add(AuditEvent(
            actor_user_id=user.id,
            event_type="ai_provider_used",
            target_type="ai_provider",
            target_id=provider,
            details="Demande chatbot traitée avec succès.",
        ))
        db.commit()
    except Exception:
        db.rollback()
    answer, action_proposal = _extract_action_proposal(answer, payload.algorithm)
    return {
        "answer": answer,
        "action_proposal": action_proposal,
        "credits_used_today": used,
        "credits_remaining": remaining,
        "daily_credit_limit": daily_limit,
    }

"""AI provider orchestration for the authenticated AlgoConvertisseur chatbot.

The translation engine is deliberately not called here: this service only
answers educational chat questions. Provider keys are read from server settings.
"""
from __future__ import annotations

import asyncio
import logging

import httpx

from .config import get_settings


logger = logging.getLogger(__name__)
PROVIDER_TIMEOUT = httpx.Timeout(18.0, connect=3.0, read=16.0, write=5.0, pool=2.0)
PROVIDER_CALL_TIMEOUT = 18.5


class AIProviderError(RuntimeError):
    """A provider could not return a usable answer, with safe diagnostic metadata."""

    def __init__(self, message: str, *, provider: str | None = None, cause: Exception | None = None):
        super().__init__(message)
        self.provider = provider
        self.cause_type = type(cause).__name__ if cause is not None else None
        self.status_code = getattr(getattr(cause, "response", None), "status_code", None)


SYSTEM_PROMPT = (
    "Tu es l'assistant pédagogique d'AlgoConvertisseur. "
    "Tu aides les apprenants à comprendre les algorithmes, la logique, "
    "les structures de contrôle et le langage C. Réponds en français simple "
    "sauf si l'utilisateur demande une autre langue. Explique étape par étape, "
    "avec de petits exemples utiles. Présente les réponses avec une mise en forme sobre et naturelle : paragraphes clairs, titres courts seulement si utiles et listes uniquement quand elles améliorent la lecture. Quand une image est jointe, commence par décrire clairement ce que tu y vois, puis réponds à la question. Distingue les éléments réellement lisibles de tes déductions et n’invente pas les parties floues. "
    "N’affiche pas les marqueurs Markdown bruts comme ####, ** ou __ dans le texte rendu ; utilise la mise en forme uniquement lorsqu’elle apporte quelque chose, sans gras décoratif excessif. " 
    "Quand tu fournis un algorithme, du pseudo-code ou du code, place toujours le code complet dans un bloc clôturé par trois accents graves et indique le langage juste après (algo, c, python, etc.). " 
    "Ne mélange jamais le code avec les phrases d’explication : présente le bloc séparément, puis explique-le en dessous. N’utilise pas de bloc de code pour une phrase ordinaire ou un mot isolé. " 
    "Ne prétends jamais avoir exécuté du code. "
    "Pour la traduction finale d'un algorithme en C, rappelle que le moteur "
    "AlgoConvertisseur est la référence et ne remplace pas son résultat par "
    "une génération improvisée."
)


async def _gemini(messages: list[dict[str, str]], api_key: str, model: str, images: list[dict] | None = None) -> str:
    contents = []
    for message in messages:
        contents.append({
            "role": "model" if message["role"] == "assistant" else "user",
            "parts": [{"text": message["content"]}],
        })
    if images:
        last_user = next((item for item in reversed(contents) if item["role"] == "user"), None)
        if last_user is not None:
            last_user["parts"].append({
                "text": (
                    "L'utilisateur a joint une ou plusieurs images ou pages de document. "
                    "Examine réellement leur contenu visuel avant de répondre. "
                    "Décris ce qui est lisible, relève les éléments importants et relie-les à sa question. "
                    "Si une partie est floue ou illisible, dis-le clairement au lieu d'inventer."
                )
            })
            for image in images:
                last_user["parts"].append({"inline_data": {"mime_type": image["mime_type"], "data": image["data"]}})
    payload = {
        "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "contents": contents,
        # Gemini 3.8 rejects temperature; use its default generation behavior.
        "generationConfig": {"maxOutputTokens": 2048},
    }
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    try:
        async with httpx.AsyncClient(timeout=PROVIDER_TIMEOUT) as client:
            response = await client.post(
                url, headers={"x-goog-api-key": api_key}, json=payload
            )
            response.raise_for_status()
            data = response.json()
        parts = data["candidates"][0]["content"]["parts"]
        answer = "\n".join(part.get("text", "") for part in parts).strip()
        if not answer:
            raise AIProviderError("Réponse vide de Gemini.")
        return answer
    except AIProviderError:
        raise
    except Exception as exc:
        raise AIProviderError("Gemini n'a pas répondu correctement.", provider="Gemini", cause=exc) from exc


async def _openai_compatible(
    base_url: str,
    messages: list[dict[str, str]],
    api_key: str,
    model: str,
    provider: str,
    images: list[dict] | None = None,
) -> str:
    token_limit_field = "max_completion_tokens" if provider == "Groq" else "max_tokens"
    history = [{"role": item["role"], "content": item["content"]} for item in messages]
    if images:
        last_user = next((item for item in reversed(history) if item["role"] == "user"), None)
        if last_user is not None:
            parts = [{
                "type": "text",
                "text": last_user["content"] + (
                    "\n\nExamine réellement chaque image jointe. Décris ce qui est visible et lisible, "
                    "réponds à la question de l'utilisateur et n'invente jamais les détails illisibles."
                ),
            }]
            for image in images:
                mime = str(image.get("mime_type") or "")
                if mime.startswith("image/"):
                    parts.append({
                        "type": "image_url",
                        "image_url": {
                            "url": "data:" + mime + ";base64," + image["data"]
                        },
                    })
            last_user["content"] = parts
    payload = {
        "model": model,
        "messages": [{"role": "system", "content": SYSTEM_PROMPT}, *history],
        "temperature": 0.3,
        token_limit_field: 2048,
    }
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    if provider == "OpenRouter":
        headers["X-Title"] = "AlgoConvertisseur"
    try:
        async with httpx.AsyncClient(timeout=PROVIDER_TIMEOUT) as client:
            response = await client.post(
                f"{base_url}/chat/completions", headers=headers, json=payload
            )
            response.raise_for_status()
            data = response.json()
        answer = data["choices"][0]["message"]["content"]
        if isinstance(answer, list):
            answer = "\n".join(
                part.get("text", "") for part in answer if isinstance(part, dict)
            )
        answer = str(answer or "").strip()
        if not answer:
            raise AIProviderError(f"Réponse vide de {provider}.")
        return answer
    except AIProviderError:
        raise
    except Exception as exc:
        raise AIProviderError(f"{provider} n'a pas répondu correctement.", provider=provider, cause=exc) from exc


async def generate_chat_reply(messages: list[dict[str, str]], images: list[dict] | None = None) -> tuple[str, str]:
    """Try configured providers in order, with a hard timeout and safe fallback."""
    settings = get_settings()
    attempts = [
        ("Gemini", settings.gemini_api_key, settings.gemini_model),
        ("Groq", settings.groq_api_key, settings.groq_model),
        ("OpenRouter", settings.openrouter_api_key, settings.openrouter_model),
    ]
    if images and any(not str(item.get("mime_type", "")).startswith("image/") for item in images):
        # PDF pages are handled by Gemini; chat-completions image_url accepts raster images.
        attempts = [item for item in attempts if item[0] == "Gemini"]

    for provider, secret, model in attempts:
        if not secret:
            continue
        api_key = "".join(secret.get_secret_value().split())
        if not api_key:
            continue
        try:
            if provider == "Gemini":
                pending = (
                    _gemini(messages, api_key, model, images=images)
                    if images else _gemini(messages, api_key, model)
                )
            elif provider == "Groq":
                if images:
                    pending = _openai_compatible(
                        "https://api.groq.com/openai/v1", messages, api_key, model, "Groq", images=images
                    )
                else:
                    pending = _openai_compatible(
                        "https://api.groq.com/openai/v1", messages, api_key, model, "Groq"
                    )
            else:
                if images:
                    pending = _openai_compatible(
                        "https://openrouter.ai/api/v1", messages, api_key, model, "OpenRouter", images=images
                    )
                else:
                    pending = _openai_compatible(
                        "https://openrouter.ai/api/v1", messages, api_key, model, "OpenRouter"
                    )
            answer = await asyncio.wait_for(pending, timeout=PROVIDER_CALL_TIMEOUT)
            return answer, provider
        except Exception as exc:
            # Log provider metadata only; never log prompts, files, or credentials.
            response = getattr(exc, "response", None)
            status = getattr(response, "status_code", None)
            logger.warning(
                "AI provider failed: provider=%s exception=%s status=%s",
                provider, type(exc).__name__, status,
            )
            continue
    raise AIProviderError("Les services IA sont momentanément indisponibles. Réessaie plus tard.")

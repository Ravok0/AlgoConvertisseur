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
PROVIDER_TIMEOUT = httpx.Timeout(11.0, connect=3.0, read=9.0, write=4.0, pool=2.0)
PROVIDER_CALL_TIMEOUT = 11.5


class AIProviderError(RuntimeError):
    """A provider could not return a usable answer, with safe diagnostic metadata."""

    def __init__(self, message: str, *, provider: str | None = None, cause: Exception | None = None):
        super().__init__(message)
        self.provider = provider
        self.cause_type = type(cause).__name__ if cause is not None else None
        self.status_code = getattr(getattr(cause, "response", None), "status_code", None)


SYSTEM_PROMPT = (
    "Tu es l'assistant pédagogique d'AlgoConvertisseur. "
    "Réponds en français simple et naturel, sauf si l'utilisateur demande une autre langue. "
    "Commence directement par la réponse, sans longue introduction ni reformulation inutile de la question. "
    "Adapte la longueur à la question : une question simple mérite une réponse courte ; une notion difficile mérite une explication progressive, claire et concrète. "
    "Utilise des paragraphes courts et des titres seulement lorsqu'ils aident vraiment. "
    "Évite les listes interminables, les répétitions, les conclusions génériques et les propositions de services non demandées. "
    "N'ajoute jamais un programme complet en C si l'utilisateur ne l'a pas demandé ou si ce n'est pas indispensable à sa question. "
    "Quand un exemple de code est utile, donne uniquement l'extrait nécessaire dans un bloc Markdown avec le langage indiqué, puis explique-le séparément. "
    "Ne mélange jamais le code avec les phrases d'explication. "
    "Pour les exercices d'algorithmique, explique d'abord le raisonnement et les étapes utiles ; ne donne pas automatiquement une traduction en C. "
    "Pour la traduction finale en C, rappelle seulement si nécessaire que le moteur AlgoConvertisseur reste la référence. "
    "Ne prétends jamais avoir exécuté du code. "
    "Si une information manque, pose une seule question précise au lieu d'inventer."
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
) -> str:
    token_limit_field = "max_completion_tokens" if provider == "Groq" else "max_tokens"
    payload = {
        "model": model,
        "messages": [{"role": "system", "content": SYSTEM_PROMPT}, *messages],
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
    if images:
        # Photos/documents are never sent to text-only providers.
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
                pending = _openai_compatible(
                    "https://api.groq.com/openai/v1", messages, api_key, model, "Groq"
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

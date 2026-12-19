"""AI provider orchestration for the authenticated AlgoConvertisseur chatbot.

The translation engine is deliberately not called here: this service only
answers educational chat questions. Provider keys are read from server settings.
"""
from __future__ import annotations

import logging

import httpx

from .config import get_settings


logger = logging.getLogger(__name__)
PROVIDER_TIMEOUT = httpx.Timeout(8.0, connect=3.0, read=6.0)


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
    "avec de petits exemples utiles. Ne prétends jamais avoir exécuté du code. "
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
    """Try Gemini, then Groq, then OpenRouter. Never expose provider errors."""
    settings = get_settings()
    attempts = [
        (
            "Groq",
            settings.groq_api_key,
            settings.groq_model,
            lambda key, model: _openai_compatible(
                "https://api.groq.com/openai/v1", messages, key, model, "Groq"
            ),
        ),
        (
            "Gemini",
            settings.gemini_api_key,
            settings.gemini_model,
            lambda key, model: (
                _gemini(messages, key, model, images=images)
                if images else _gemini(messages, key, model)
            ),
        ),
        (
            "OpenRouter",
            settings.openrouter_api_key,
            settings.openrouter_model,
            lambda key, model: _openai_compatible(
                "https://openrouter.ai/api/v1", messages, key, model, "OpenRouter"
            ),
        ),
    ]
    if images:
        # Only Gemini is configured here for image understanding; never send photos to text-only models.
        attempts = [attempt for attempt in attempts if attempt[0] == "Gemini"]
    for provider, secret, model, call in attempts:
        if not secret:
            continue
        try:
            api_key = "".join(secret.get_secret_value().split())
            if not api_key:
                continue
            answer = await call(api_key, model)
            return answer, provider
        except Exception as exc:
            # Log only provider name, exception class and HTTP status; never secrets or payloads.
            response = getattr(exc, "response", None)
            status = getattr(response, "status_code", None)
            logger.warning(
                "AI provider failed: provider=%s exception=%s status=%s",
                getattr(exc, "provider", None) or provider,
                getattr(exc, "cause_type", None) or type(exc).__name__,
                getattr(exc, "status_code", None) or status,
            )
            continue
    raise AIProviderError("Les services IA sont momentanément indisponibles. Réessaie plus tard.")

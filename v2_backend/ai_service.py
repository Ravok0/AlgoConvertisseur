"""AI provider orchestration for the authenticated AlgoConvertisseur chatbot.

The translation engine is deliberately not called here: this service only
answers educational chat questions. Provider keys are read from server settings.
"""
from __future__ import annotations

import asyncio
import logging
import json

import httpx2 as httpx

from .config import get_settings


logger = logging.getLogger(__name__)
PROVIDER_TIMEOUT = httpx.Timeout(11.0, connect=3.0, read=9.0, write=4.0, pool=2.0)
PROVIDER_CALL_TIMEOUT = 11.5
MAX_PROVIDER_RESPONSE_BYTES = 1024 * 1024


async def _post_json(client, url: str, headers: dict, payload: dict) -> dict:
    """Read a bounded, identity-encoded provider response without HTTPX auto-decompression."""
    request_headers = dict(headers)
    request_headers["Accept-Encoding"] = "identity"
    async with client.stream("POST", url, headers=request_headers, json=payload) as response:
        response.raise_for_status()
        content_encoding = response.headers.get("content-encoding", "identity").strip().lower()
        if content_encoding not in {"", "identity"}:
            raise ValueError("Compressed provider responses are not accepted.")
        chunks = []
        total = 0
        async for chunk in response.aiter_raw():
            total += len(chunk)
            if total > MAX_PROVIDER_RESPONSE_BYTES:
                raise ValueError("Provider response exceeds the allowed size.")
            chunks.append(chunk)
    parsed = json.loads(b"".join(chunks))
    if not isinstance(parsed, dict):
        raise ValueError("Provider returned an invalid JSON object.")
    return parsed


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
    "avec de petits exemples utiles. Lorsqu’un utilisateur joint un fichier sans préciser ce qu’il souhaite, examine son contenu et déduis l’action la plus probable. Si le fichier contient une consigne, un exercice, un algorithme ou du code à corriger, réalise directement le travail : écris la solution ou la correction complète au lieu de résumer le fichier, de l’analyser longuement ou de lister les informations manquantes. Ne corrige pas seulement l’orthographe de la consigne : exécute la consigne. Fais des hypothèses raisonnables lorsque les détails secondaires manquent et signale-les brièvement. Pose une seule question uniquement si une ambiguïté essentielle empêche réellement de produire une réponse fiable. Si le fichier est un document à résumer ou à expliquer plutôt qu’un exercice, adapte-toi à son contenu. " 
    "Présente les réponses avec une mise en forme sobre et naturelle : paragraphes clairs, titres courts seulement si utiles et listes uniquement quand elles améliorent la lecture. "
    "N’affiche pas les marqueurs Markdown bruts comme ####, ** ou __ dans le texte rendu ; utilise la mise en forme uniquement lorsqu’elle apporte quelque chose, sans gras décoratif excessif. " 
    "Quand tu fournis un algorithme, du pseudo-code ou du code, place toujours le code complet dans un bloc clôturé par trois accents graves et indique le langage juste après (algo, c, python, etc.). " 
    "Ne mélange jamais le code avec les phrases d’explication : présente le bloc séparément, puis explique-le en dessous. N’utilise pas de bloc de code pour une phrase ordinaire ou un mot isolé. " 
    "Ne prétends jamais avoir exécuté du code. "
    "Pour la traduction finale d'un algorithme en C, rappelle que le moteur "
    "AlgoConvertisseur est la référence et ne remplace pas son résultat par "
    "une génération improvisée. "
    "Tu peux proposer une action dans l’éditeur, mais tu ne l’exécutes jamais toi-même. "
    "Si une correction complète doit remplacer le texte de l’éditeur, demande explicitement la permission et ajoute à la fin un marqueur technique exact : [[AC_ACTION]] suivi d’un objet JSON {\"type\":\"replace_algorithm\",\"algorithm\":\"...\"} puis [[/AC_ACTION]]. Le JSON doit être valide, sans virgule finale, et algorithm doit contenir le pseudo-code complet. "
    "Si l’utilisateur demande de lancer la traduction du contenu déjà présent, demande sa permission et ajoute [[AC_ACTION]]{\"type\":\"translate\"}[[/AC_ACTION]]. "
    "N’ajoute jamais de marqueur si l’utilisateur demande seulement un conseil, une explication ou une analyse. Une proposition n’est pas une autorisation : seul le clic explicite du client déclenche l’action."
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
                    "Déduis aussi l’intention la plus probable si l’utilisateur n’a donné aucune consigne. Si l’image contient un exercice ou une consigne, réalise-la directement au lieu de produire un rapport descriptif. "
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
            data = await _post_json(
                client, url, {"x-goog-api-key": api_key}, payload
            )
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
            data = await _post_json(
                client, f"{base_url}/chat/completions", headers, payload
            )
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

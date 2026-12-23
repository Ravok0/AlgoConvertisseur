import asyncio
import json
from types import SimpleNamespace

import pytest
from pydantic import SecretStr

from v2_backend import ai_service


def test_provider_fallback_order_gemini_then_groq_then_openrouter(monkeypatch):
    settings = SimpleNamespace(
        gemini_api_key=SecretStr("gemini-secret"),
        groq_api_key=SecretStr("groq-secret"),
        openrouter_api_key=SecretStr("openrouter-secret"),
        gemini_model="gemini-test",
        groq_model="groq-test",
        openrouter_model="router-test",
    )
    calls = []

    async def failed_gemini(messages, key, model):
        calls.append(("Gemini", model))
        raise ai_service.AIProviderError("unavailable")

    async def successful_groq(base_url, messages, key, model, provider):
        calls.append((provider, model))
        return "Réponse Groq"

    monkeypatch.setattr(ai_service, "get_settings", lambda: settings)
    monkeypatch.setattr(ai_service, "_gemini", failed_gemini)
    monkeypatch.setattr(ai_service, "_openai_compatible", successful_groq)

    answer, provider = asyncio.run(
        ai_service.generate_chat_reply(
            [{"role": "user", "content": "Explique une boucle."}]
        )
    )

    assert answer == "Réponse Groq"
    assert provider == "Groq"
    assert calls == [("Gemini", "gemini-test"), ("Groq", "groq-test")]


def test_all_configured_providers_are_attempted(monkeypatch):
    settings = SimpleNamespace(
        gemini_api_key=SecretStr("gemini-secret"),
        groq_api_key=SecretStr("groq-secret"),
        openrouter_api_key=SecretStr("router-secret"),
        gemini_model="g",
        groq_model="q",
        openrouter_model="o",
    )
    calls = []

    async def fail_gemini(*args):
        calls.append("Gemini")
        raise RuntimeError("private provider detail")

    async def fail_compatible(base_url, messages, key, model, provider):
        calls.append(provider)
        raise RuntimeError("private provider detail")

    monkeypatch.setattr(ai_service, "get_settings", lambda: settings)
    monkeypatch.setattr(ai_service, "_gemini", fail_gemini)
    monkeypatch.setattr(ai_service, "_openai_compatible", fail_compatible)

    with pytest.raises(ai_service.AIProviderError) as error:
        asyncio.run(
            ai_service.generate_chat_reply(
                [{"role": "user", "content": "Bonjour"}]
            )
        )

    assert calls == ["Gemini", "Groq", "OpenRouter"]
    assert "private provider detail" not in str(error.value)



def test_missing_openrouter_key_does_not_block_gemini_or_groq(monkeypatch):
    """OpenRouter remains optional while account creation is unavailable."""
    settings = SimpleNamespace(
        gemini_api_key=None,
        groq_api_key=SecretStr("  groq-secret \n"),
        openrouter_api_key=None,
        gemini_model="gemini-test",
        groq_model="groq-test",
        openrouter_model="router-test",
    )
    calls = []

    async def successful_groq(base_url, messages, key, model, provider):
        calls.append(provider)
        assert key == "groq-secret"
        return "Réponse Groq"

    async def unused_gemini(*args):
        raise AssertionError("Gemini must be skipped without an API key")

    monkeypatch.setattr(ai_service, "get_settings", lambda: settings)
    monkeypatch.setattr(ai_service, "_gemini", unused_gemini)
    monkeypatch.setattr(ai_service, "_openai_compatible", successful_groq)

    answer, provider = asyncio.run(
        ai_service.generate_chat_reply(
            [{"role": "user", "content": "Explique une condition."}]
        )
    )

    assert answer == "Réponse Groq"
    assert provider == "Groq"
    assert calls == ["Groq"]

def test_gemini_request_omits_unsupported_temperature(monkeypatch):
    captured = {}

    class FakeResponse:
        headers = {"content-encoding": "identity"}

        def raise_for_status(self):
            return None

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def aiter_raw(self):
            yield json.dumps({
                "candidates": [
                    {"content": {"parts": [{"text": "Réponse de test."}]}}
                ]
            }).encode("utf-8")

    class FakeAsyncClient:
        def __init__(self, timeout):
            captured["timeout"] = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        def stream(self, method, url, headers, json):
            captured.update({"method": method, "url": url, "headers": headers, "payload": json})
            return FakeResponse()

    monkeypatch.setattr(ai_service.httpx, "AsyncClient", FakeAsyncClient)

    answer = asyncio.run(
        ai_service._gemini(
            [{"role": "user", "content": "Explique une boucle."}],
            "test-secret",
            "gemini-3.8-flash",
        )
    )

    assert answer == "Réponse de test."
    assert captured["timeout"].connect == 3.0
    assert captured["timeout"].read == 9.0
    assert captured["url"].endswith("/models/gemini-3.8-flash:generateContent")
    assert captured["headers"] == {"x-goog-api-key": "test-secret", "Accept-Encoding": "identity"}
    assert captured["payload"]["generationConfig"] == {"maxOutputTokens": 2048}
    assert "temperature" not in captured["payload"]["generationConfig"]


def test_groq_request_uses_current_completion_token_parameter(monkeypatch):
    captured = {}

    class FakeResponse:
        headers = {"content-encoding": "identity"}

        def raise_for_status(self):
            return None

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def aiter_raw(self):
            yield json.dumps({"choices": [{"message": {"content": "Réponse Groq."}}]}).encode("utf-8")

    class FakeAsyncClient:
        def __init__(self, timeout):
            captured["timeout"] = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        def stream(self, method, url, headers, json):
            captured.update(method=method, url=url, headers=headers, payload=json)
            return FakeResponse()

    monkeypatch.setattr(ai_service.httpx, "AsyncClient", FakeAsyncClient)
    answer = asyncio.run(
        ai_service._openai_compatible(
            "https://api.groq.com/openai/v1",
            [{"role": "user", "content": "Bonjour"}],
            "test-secret",
            "openai/gpt-oss-120b",
            "Groq",
        )
    )
    assert answer == "Réponse Groq."
    assert captured["timeout"].connect == 3.0
    assert captured["timeout"].read == 9.0
    assert captured["headers"]["Accept-Encoding"] == "identity"
    assert captured["payload"]["max_completion_tokens"] == 2048
    assert "max_tokens" not in captured["payload"]


def test_photo_requests_use_gemini_vision_only(monkeypatch):
    settings = SimpleNamespace(
        gemini_api_key=SecretStr("gemini-secret"),
        groq_api_key=SecretStr("groq-secret"),
        openrouter_api_key=SecretStr("router-secret"),
        gemini_model="gemini-vision-test",
        groq_model="text-model",
        openrouter_model="router-model",
    )
    received = {}

    async def fake_gemini(messages, key, model, images=None):
        received["key"] = key
        received["model"] = model
        received["images"] = images
        return "Je vois une photo."

    async def unused_text_provider(*args, **kwargs):
        raise AssertionError("A photo must not be sent to a text-only model")

    monkeypatch.setattr(ai_service, "get_settings", lambda: settings)
    monkeypatch.setattr(ai_service, "_gemini", fake_gemini)
    monkeypatch.setattr(ai_service, "_openai_compatible", unused_text_provider)

    answer, provider = asyncio.run(
        ai_service.generate_chat_reply(
            [{"role": "user", "content": "Que vois-tu ?"}],
            images=[{"mime_type": "image/png", "data": "aW1hZ2U="}],
        )
    )
    assert answer == "Je vois une photo."
    assert provider == "Gemini"
    assert received["model"] == "gemini-vision-test"
    assert received["images"][0]["mime_type"] == "image/png"



def test_provider_response_reader_rejects_compressed_content():
    class FakeResponse:
        headers = {"content-encoding": "gzip"}

        def raise_for_status(self):
            return None

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def aiter_raw(self):
            raise AssertionError("Compressed responses must be rejected before reading")

    class FakeClient:
        def stream(self, *args, **kwargs):
            return FakeResponse()

    with pytest.raises(ValueError, match="Compressed provider responses"):
        asyncio.run(ai_service._post_json(FakeClient(), "https://provider.invalid", {}, {}))


def test_provider_response_reader_rejects_oversized_raw_body():
    class FakeResponse:
        headers = {"content-encoding": "identity"}

        def raise_for_status(self):
            return None

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def aiter_raw(self):
            yield b"x" * (ai_service.MAX_PROVIDER_RESPONSE_BYTES + 1)

    class FakeClient:
        def stream(self, *args, **kwargs):
            return FakeResponse()

    with pytest.raises(ValueError, match="exceeds the allowed size"):
        asyncio.run(ai_service._post_json(FakeClient(), "https://provider.invalid", {}, {}))

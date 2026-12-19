import asyncio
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

def test_photo_falls_back_to_groq_vision(monkeypatch):
    settings = SimpleNamespace(
        gemini_api_key=SecretStr("gemini-secret"),
        groq_api_key=SecretStr("groq-secret"),
        openrouter_api_key=SecretStr("router-secret"),
        gemini_model="gemini-vision-test",
        groq_model="qwen/qwen3.6-27b",
        openrouter_model="router-vision-test",
    )
    calls = []

    async def failed_gemini(messages, key, model, images=None):
        calls.append(("Gemini", images[0]["mime_type"]))
        raise ai_service.AIProviderError("Gemini unavailable")

    async def successful_groq(base_url, messages, key, model, provider, images=None):
        calls.append((provider, model, images[0]["mime_type"]))
        return "J'ai bien analysé l'image."

    monkeypatch.setattr(ai_service, "get_settings", lambda: settings)
    monkeypatch.setattr(ai_service, "_gemini", failed_gemini)
    monkeypatch.setattr(ai_service, "_openai_compatible", successful_groq)

    answer, provider = asyncio.run(
        ai_service.generate_chat_reply(
            [{"role": "user", "content": "Que vois-tu sur cette image ?"}],
            images=[{"mime_type": "image/png", "data": "aW1hZ2U="}],
        )
    )

    assert answer == "J'ai bien analysé l'image."
    assert provider == "Groq"
    assert calls == [
        ("Gemini", "image/png"),
        ("Groq", "qwen/qwen3.6-27b", "image/png"),
    ]


def test_openai_compatible_sends_image_as_base64_url(monkeypatch):
    captured = {}

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {"choices": [{"message": {"content": "Je vois une image."}}]}

    class FakeAsyncClient:
        def __init__(self, timeout):
            captured["timeout"] = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, url, headers, json):
            captured.update(url=url, payload=json)
            return FakeResponse()

    monkeypatch.setattr(ai_service.httpx, "AsyncClient", FakeAsyncClient)
    answer = asyncio.run(
        ai_service._openai_compatible(
            "https://api.groq.com/openai/v1",
            [{"role": "user", "content": "Que vois-tu ?"}],
            "test-secret",
            "qwen/qwen3.6-27b",
            "Groq",
            images=[{"mime_type": "image/png", "data": "aW1hZ2U="}],
        )
    )

    content = captured["payload"]["messages"][1]["content"]
    assert answer == "Je vois une image."
    assert content[0]["type"] == "text"
    assert "Examine réellement chaque image" in content[0]["text"]
    assert content[1]["type"] == "image_url"
    assert content[1]["image_url"]["url"] == "data:image/png;base64,aW1hZ2U="


def test_gemini_request_omits_unsupported_temperature(monkeypatch):
    captured = {}

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "candidates": [
                    {"content": {"parts": [{"text": "Réponse de test."}]}}
                ]
            }

    class FakeAsyncClient:
        def __init__(self, timeout):
            captured["timeout"] = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, url, headers, json):
            captured.update({"url": url, "headers": headers, "payload": json})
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
    assert captured["timeout"].read == 16.0
    assert captured["url"].endswith("/models/gemini-3.8-flash:generateContent")
    assert captured["headers"] == {"x-goog-api-key": "test-secret"}
    assert captured["payload"]["generationConfig"] == {"maxOutputTokens": 2048}
    assert "temperature" not in captured["payload"]["generationConfig"]


def test_groq_request_uses_current_completion_token_parameter(monkeypatch):
    captured = {}

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {"choices": [{"message": {"content": "Réponse Groq."}}]}

    class FakeAsyncClient:
        def __init__(self, timeout):
            captured["timeout"] = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, url, headers, json):
            captured.update(url=url, payload=json)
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
    assert captured["timeout"].read == 16.0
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

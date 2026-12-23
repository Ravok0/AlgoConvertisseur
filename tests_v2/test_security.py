import pytest

from v2_backend.security import hash_password, hash_token, new_opaque_token, verify_password


def test_password_hash_is_not_plaintext_and_verifies():
    password = "Correct-Horse-Battery-42!"
    encoded = hash_password(password)
    assert encoded != password
    assert encoded.startswith("$argon2id$")
    assert verify_password(encoded, password)
    assert not verify_password(encoded, "wrong-password")


def test_password_policy_rejects_short_password():
    with pytest.raises(ValueError):
        hash_password("short")

def test_password_policy_accepts_eight_characters():
    encoded = hash_password("Abc12345")
    assert verify_password(encoded, "Abc12345")


def test_opaque_tokens_are_random_and_stored_as_hashes():
    token = new_opaque_token()
    assert len(token) >= 40
    assert hash_token(token) != token
    assert hash_token(token) == hash_token(token)


def test_render_forwarded_ip_uses_first_valid_address():
    from starlette.requests import Request
    from v2_backend.limits import get_client_ip

    request = Request({
        "type": "http",
        "method": "POST",
        "path": "/api/translate",
        "headers": [(b"x-forwarded-for", b"203.0.113.10, 10.0.0.5")],
        "client": ("10.0.0.5", 12345),
        "server": ("testserver", 80),
        "scheme": "https",
    })

    assert get_client_ip(request) == "203.0.113.10"


def test_render_forwarded_ip_does_not_use_invalid_value():
    from starlette.requests import Request
    from v2_backend.limits import get_client_ip

    request = Request({
        "type": "http",
        "method": "POST",
        "path": "/api/translate",
        "headers": [(b"x-forwarded-for", b"not-an-ip, 10.0.0.5")],
        "client": ("10.0.0.5", 12345),
        "server": ("testserver", 80),
        "scheme": "https",
    })

    assert get_client_ip(request) == "10.0.0.5"


def test_different_forwarded_ips_get_different_rate_limit_keys():
    from starlette.requests import Request
    from v2_backend.limits import get_client_ip

    def request_for(ip):
        return Request({
            "type": "http",
            "method": "POST",
            "path": "/api/translate",
            "headers": [(b"x-forwarded-for", f"{ip}, 10.0.0.5".encode())],
            "client": ("10.0.0.5", 12345),
            "server": ("testserver", 80),
            "scheme": "https",
        })

    assert get_client_ip(request_for("203.0.113.10")) != get_client_ip(
        request_for("203.0.113.11")
    )


def test_chat_body_limit_rejects_oversized_content_length():
    import asyncio
    from v2_backend.main import ChatBodyLimitMiddleware, MAX_CHAT_BODY_SIZE

    async def never_called(scope, receive, send):
        raise AssertionError("Oversized request must be rejected before reaching FastAPI")

    sent = []
    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/chat",
        "headers": [(b"content-length", str(MAX_CHAT_BODY_SIZE + 1).encode())],
    }
    asyncio.run(ChatBodyLimitMiddleware(never_called, MAX_CHAT_BODY_SIZE)(scope, receive, send))
    assert sent[0]["status"] == 413


def test_chat_body_limit_rejects_oversized_stream_without_content_length():
    import asyncio
    from v2_backend.main import ChatBodyLimitMiddleware, MAX_CHAT_BODY_SIZE

    async def never_called(scope, receive, send):
        raise AssertionError("Oversized stream must be rejected before reaching FastAPI")

    sent = []
    messages = iter([
        {"type": "http.request", "body": b"x" * MAX_CHAT_BODY_SIZE, "more_body": True},
        {"type": "http.request", "body": b"x", "more_body": False},
    ])

    async def receive():
        return next(messages)

    async def send(message):
        sent.append(message)

    scope = {"type": "http", "method": "POST", "path": "/api/chat", "headers": []}
    asyncio.run(ChatBodyLimitMiddleware(never_called, MAX_CHAT_BODY_SIZE)(scope, receive, send))
    assert sent[0]["status"] == 413


def test_security_headers_allow_same_origin_iframe_only():
    import asyncio
    from starlette.requests import Request
    from starlette.responses import Response
    from v2_backend.main import security_headers

    request = Request({
        "type": "http",
        "method": "GET",
        "path": "/admin-secret-123",
        "headers": [],
        "client": ("127.0.0.1", 12345),
        "server": ("testserver", 80),
        "scheme": "https",
    })

    async def call_next(_request):
        return Response("ok")

    response = asyncio.run(security_headers(request, call_next))
    assert response.headers["X-Frame-Options"] == "SAMEORIGIN"
    assert response.headers["X-Content-Type-Options"] == "nosniff"



def test_runtime_framework_and_pdf_parser_versions_include_security_fixes():
    from importlib.metadata import version

    def version_tuple(distribution):
        return tuple(int(part) for part in version(distribution).split(".")[:3])

    # Starlette 1.0.1 fixes malformed Host handling and is above the
    # 0.49.1 fix for crafted Range headers.
    assert version_tuple("starlette") >= (1, 0, 1)
    assert version_tuple("fastapi") >= (0, 168, 4)
    assert version_tuple("pypdf") >= (6, 7, 3)
    assert version_tuple("httpx2") >= (2, 18, 1)

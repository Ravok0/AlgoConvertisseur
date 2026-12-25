from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from v2_backend.chat import get_current_user
from v2_backend.database import Base, get_db
from v2_backend.main import app
from v2_backend.models import AppSetting, User


def test_chat_requires_verified_user_and_enforces_ten_daily_credits(tmp_path, monkeypatch):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'chat.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override_db():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = lambda: User(
        id=1, email="student@example.com", role="user", is_active=True
    )

    received_messages = []

    async def fake_reply(messages):
        received_messages.append(messages[-1]["content"])
        return "Voici une explication.", "Gemini"

    monkeypatch.setattr("v2_backend.chat.generate_chat_reply", fake_reply)
    client = TestClient(app)
    payload = {
        "messages": [{"role": "user", "content": "Pourquoi cette boucle échoue ?"}],
        "algorithm": "Algorithme Test\\nDébut\\n    Pour i de 1 à 3 Faire\\n    FinPour\\nFin",
        "translation_error": "Ligne 3 : variable i non déclarée.",
    }

    try:
        initial_usage = client.get("/api/chat/usage")
        assert initial_usage.status_code == 200
        assert initial_usage.json()["credits_used_today"] == 0
        assert initial_usage.json()["credits_remaining"] == 10

        for expected_used in range(1, 11):
            response = client.post("/api/chat", json=payload)
            assert response.status_code == 200
            assert response.json()["answer"] == "Voici une explication."
            assert "provider" not in response.json()
            assert response.json()["credits_used_today"] == expected_used
            assert response.json()["credits_remaining"] == 10 - expected_used

        assert "Algorithme Test" in received_messages[0]
        assert "variable i non déclarée" in received_messages[0]
        assert "Pourquoi cette boucle échoue ?" in received_messages[0]

        final_usage = client.get("/api/chat/usage")
        assert final_usage.status_code == 200
        assert final_usage.json()["credits_used_today"] == 10
        assert final_usage.json()["credits_remaining"] == 0

        exhausted = client.post("/api/chat", json=payload)
        assert exhausted.status_code == 429
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_chat_rejects_assistant_as_last_message(tmp_path, monkeypatch):
    """Use a separate client address so previous quota calls cannot rate-limit this check."""
    engine = create_engine(
        f"sqlite:///{tmp_path / 'chat-invalid.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override_db():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = lambda: User(
        id=1, email="student@example.com", role="user", is_active=True
    )

    async def unused_reply(messages):
        raise AssertionError("Provider must not be called")

    monkeypatch.setattr("v2_backend.chat.generate_chat_reply", unused_reply)
    try:
        response = TestClient(app, client=("invalid-chat-test", 50001)).post(
            "/api/chat",
            json={"messages": [{"role": "assistant", "content": "Bonjour"}]},
        )
        assert response.status_code == 400
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_chat_uses_persisted_daily_credit_limit(tmp_path, monkeypatch):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'chat-configured-limit.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override_db():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    with testing_session() as db:
        db.add(AppSetting(key="daily_credit_limit", value="3"))
        db.commit()
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = lambda: User(
        id=1, email="quota@example.com", role="user", is_active=True
    )
    async def fake_reply(messages):
        return "Réponse.", "Gemini"
    monkeypatch.setattr("v2_backend.chat.generate_chat_reply", fake_reply)
    client = TestClient(app, client=("configured-limit-test", 50006))
    payload = {"messages": [{"role": "user", "content": "Bonjour"}]}
    try:
        usage = client.get("/api/chat/usage").json()
        assert usage["daily_credit_limit"] == 3
        assert usage["credits_remaining"] == 3
        for used in range(1, 4):
            response = client.post("/api/chat", json=payload)
            assert response.status_code == 200
            assert response.json()["daily_credit_limit"] == 3
            assert response.json()["credits_used_today"] == used
        exhausted = client.post("/api/chat", json=payload)
        assert exhausted.status_code == 429
        assert "3 crédits" in exhausted.json()["detail"]
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_chat_refunds_credit_when_all_ai_providers_fail(tmp_path, monkeypatch):
    from v2_backend.ai_service import AIProviderError

    engine = create_engine(
        f"sqlite:///{tmp_path / 'chat-refund.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override_db():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = lambda: User(
        id=1, email="student@example.com", role="user", is_active=True
    )

    async def failed_reply(messages):
        raise AIProviderError("No provider available")

    monkeypatch.setattr("v2_backend.chat.generate_chat_reply", failed_reply)
    client = TestClient(app, client=("credit-refund-test", 50002))
    payload = {"messages": [{"role": "user", "content": "Bonjour"}]}
    try:
        before = client.get("/api/chat/usage").json()
        assert before["credits_remaining"] == 10

        response = client.post("/api/chat", json=payload)
        assert response.status_code == 503
        assert "crédit a été conservé" in response.json()["detail"]

        after = client.get("/api/chat/usage").json()
        assert after["credits_used_today"] == 0
        assert after["credits_remaining"] == 10
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_chat_forwards_photo_to_vision_provider(tmp_path, monkeypatch):
    import base64

    engine = create_engine(
        f"sqlite:///{tmp_path / 'chat-photo.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override_db():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = lambda: User(
        id=1, email="photo@example.com", role="user", is_active=True
    )
    received = {}

    async def fake_reply(messages, images=None):
        received["message"] = messages[-1]["content"]
        received["images"] = images
        return "Je vois un algorithme sur la photo.", "Gemini"

    monkeypatch.setattr("v2_backend.chat.generate_chat_reply", fake_reply)
    image_data = base64.b64encode(b"\x89PNG\r\n\x1a\nsample-image").decode("ascii")
    try:
        response = TestClient(app, client=("photo-chat-test", 50003)).post(
            "/api/chat",
            json={
                "messages": [{"role": "user", "content": "Explique cette photo."}],
                "attachments": [{
                    "name": "algorithme.png",
                    "mime_type": "image/png",
                    "data": image_data,
                }],
            },
        )
        assert response.status_code == 200
        assert response.json()["answer"] == "Je vois un algorithme sur la photo."
        assert "provider" not in response.json()
        assert received["message"] == "Explique cette photo."
        assert received["images"][0]["mime_type"] == "image/png"
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_algorithm_photo_request_uses_official_converter(monkeypatch):
    import asyncio
    from v2_backend import chat

    algorithm = "Algorithme Test\nVariables n : entier\nDébut\n    Ecrire(n)\nFin"
    fence = chr(96) * 3
    async def fake_vision(messages, images=None):
        assert images
        assert "Ne génère PAS de code C" in messages[-1]["content"]
        return ("Voici la correction :\n" + fence + "algo\n" + algorithm + "\n" + fence, "Gemini")

    monkeypatch.setattr(chat, "generate_chat_reply", fake_vision)
    answer, provider = asyncio.run(
        chat._answer_algorithm_photo(
            [{"role": "user", "content": "Corrige cet algorithme sur la photo."}],
            [{"mime_type": "image/png", "data": "aW1hZ2U="}],
        )
    )

    assert provider == "Gemini"
    assert "remplacer le contenu de l'éditeur" in answer
    assert "[[AC_ACTION]]" in answer
    assert "Traduction générée par notre moteur" not in answer
    clean, proposal = chat._extract_action_proposal(answer, "")
    assert proposal == {"type": "replace_algorithm", "algorithm": algorithm}
    assert "[[AC_ACTION]]" not in clean


def test_algorithm_photo_detection_requires_photo_and_algorithm_intent():
    from v2_backend.chat import _is_algorithm_photo_request

    image = [{"mime_type": "image/png", "data": "aW1hZ2U="}]
    assert _is_algorithm_photo_request("Corrige cet algorithme", image)
    assert not _is_algorithm_photo_request("Bonjour", image)
    assert not _is_algorithm_photo_request("Corrige cet algorithme", [])


def test_credit_refund_uses_original_reservation_date(tmp_path):
    from v2_backend.chat import _consume_one_credit, _refund_one_credit

    engine = create_engine(
        f"sqlite:///{tmp_path / 'chat-midnight-refund.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    db = testing_session()
    try:
        user = User(email="midnight@example.com", role="user", is_active=True)
        db.add(user)
        db.commit()
        used, remaining, reservation_date = _consume_one_credit(db, user.id, 10)
        assert used == 1
        assert remaining == 9

        # The refund receives the reservation's date, not the current date.
        _refund_one_credit(db, user.id, reservation_date)
        usage = db.query(__import__("v2_backend.models", fromlist=["DailyUsage"]).DailyUsage).one()
        assert usage.usage_date == reservation_date
        assert usage.credits_used == 0
    finally:
        db.close()
        engine.dispose()



def test_chat_accepts_document_attachment_without_visible_prompt(tmp_path, monkeypatch):
    import base64

    engine = create_engine(
        f"sqlite:///{tmp_path / 'chat-attachment-only.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override_db():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = lambda: User(
        id=1, email="files@example.com", role="user", is_active=True
    )
    received = {}

    async def fake_reply(messages):
        received["content"] = messages[-1]["content"]
        return "Le document explique les bases de l'algorithmique.", "Groq"

    monkeypatch.setattr("v2_backend.chat.generate_chat_reply", fake_reply)
    document = base64.b64encode("Variables : entier\nDébut\nFin".encode()).decode()
    try:
        response = TestClient(app, client=("attachment-only-test", 50004)).post(
            "/api/chat",
            json={
                "messages": [{"role": "user", "content": ""}],
                "attachments": [{
                    "name": "cours.txt",
                    "mime_type": "text/plain",
                    "data": document,
                }],
            },
        )
        assert response.status_code == 200
        assert "cours.txt" in received["content"]
        assert "Variables : entier" in received["content"]
        assert "ANALYSE INTELLIGENTE DU DOCUMENT JOINT" in received["content"]
        assert response.json()["answer"].startswith("Le document")
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_chat_rejects_empty_message_without_attachment(tmp_path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'chat-empty.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override_db():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = lambda: User(
        id=1, email="empty@example.com", role="user", is_active=True
    )
    try:
        response = TestClient(app, client=("empty-chat-test", 50005)).post(
            "/api/chat",
            json={"messages": [{"role": "user", "content": ""}]},
        )
        assert response.status_code == 400
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_action_proposal_requires_valid_explicitly_supported_action():
    import json
    from v2_backend.chat import _extract_action_proposal

    algorithm = "Algorithme Test\\nDébut\\nEcrire(1)\\nFin"
    marker = "[[AC_ACTION]]" + json.dumps(
        {"type": "replace_algorithm", "algorithm": algorithm}, ensure_ascii=False
    ) + "[[/AC_ACTION]]"
    answer, proposal = _extract_action_proposal("Correction proposée. " + marker, "")
    assert answer == "Correction proposée."
    assert proposal == {"type": "replace_algorithm", "algorithm": algorithm}

    translate = '[[AC_ACTION]]{"type":"translate"}[[/AC_ACTION]]'
    _, accepted = _extract_action_proposal(translate, "Algorithme Test")
    _, rejected = _extract_action_proposal(translate, "")
    assert accepted == {"type": "translate"}
    assert rejected is None

    invalid = '[[AC_ACTION]]{"type":"delete_account"}[[/AC_ACTION]]'
    _, rejected = _extract_action_proposal(invalid, "Algorithme Test")
    assert rejected is None


def test_extract_document_solution_action_is_validated_and_cleaned():
    import json
    from v2_backend.chat import _extract_action_proposal

    payload = {
        "type": "create_document_solution",
        "filename": "exercice-corrige.txt",
        "content": "Algorithme Majorite\\nDébut\\nFin",
        "algorithm": "Algorithme Majorite\\nDébut\\nFin",
    }
    marker = "[[AC_ACTION]]" + json.dumps(payload, ensure_ascii=False) + "[[/AC_ACTION]]"
    clean, proposal = _extract_action_proposal("Voici la correction.\n" + marker, "")
    assert clean == "Voici la correction."
    assert proposal == payload

    payload["filename"] = "../private.txt"
    marker = "[[AC_ACTION]]" + json.dumps(payload) + "[[/AC_ACTION]]"
    clean, proposal = _extract_action_proposal(marker, "")
    assert clean == ""
    assert proposal is None


def test_document_exercise_prompt_is_added_for_attached_text_file(tmp_path, monkeypatch):
    import base64
    engine = create_engine(
        f"sqlite:///{tmp_path / 'chat-exercise-document.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override_db():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = lambda: User(
        id=1, email="exercise@example.com", role="user", is_active=True
    )
    received = {}

    async def fake_reply(messages):
        received["content"] = messages[-1]["content"]
        return "Solution prête.", "Gemini"

    monkeypatch.setattr("v2_backend.chat.generate_chat_reply", fake_reply)
    document = base64.b64encode(
        "Écris un algorithme qui demande l'âge et affiche majeur ou mineur.".encode()
    ).decode()
    try:
        response = TestClient(app, client=("document-exercise-test", 50011)).post(
            "/api/chat",
            json={
                "messages": [{"role": "user", "content": "Corrige l'exercice de ce document."}],
                "attachments": [{
                    "name": "exo.txt",
                    "mime_type": "text/plain",
                    "data": document,
                }],
            },
        )
        assert response.status_code == 200
        assert "ANALYSE INTELLIGENTE DU DOCUMENT JOINT" in received["content"]
        assert "create_document_solution" in received["content"]
    finally:
        app.dependency_overrides.clear()
        engine.dispose()



def test_extract_document_solution_action_without_closing_marker():
    import json
    from v2_backend.chat import _extract_action_proposal

    payload = {
        "type": "create_document_solution",
        "filename": "verifier_majeur.txt",
        "content": "Correction de l'exercice\nAlgorithme VerifierMajeur",
        "algorithm": "Algorithme VerifierMajeur\nDébut\nFin",
    }
    marker = "[[AC_ACTION]]" + json.dumps(payload, ensure_ascii=False)
    visible, proposal = _extract_action_proposal(
        "Voici l'exercice corrigé.\n\n" + marker, None
    )
    assert visible == "Voici l'exercice corrigé."
    assert proposal == payload
    assert "[[AC_ACTION]]" not in visible
    assert '"type": "create_document_solution"' not in visible


def test_malformed_action_marker_is_never_shown_to_user():
    from v2_backend.chat import _extract_action_proposal

    visible, proposal = _extract_action_proposal(
        "Réponse utile.\n[[AC_ACTION]]{ JSON incomplet", None
    )
    assert visible == "Réponse utile."
    assert proposal is None

def test_voice_transcription_endpoint_accepts_safari_audio_without_using_chat_credits(tmp_path, monkeypatch):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'voice-transcription.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override_db():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = lambda: User(
        id=1, email="safari@example.com", role="user", is_active=True
    )
    received = {}

    async def fake_transcribe(audio, mime_type):
        received["audio"] = audio
        received["mime_type"] = mime_type
        return "Bonjour, peux-tu m'aider en algorithmique ?"

    monkeypatch.setattr("v2_backend.chat.transcribe_audio", fake_transcribe)
    try:
        client = TestClient(app, client=("safari-voice-test", 50121))
        response = client.post(
            "/api/chat/voice/transcribe",
            content=b"fake-mp4-audio",
            headers={"Content-Type": "audio/mp4"},
        )
        assert response.status_code == 200
        assert response.json()["transcript"] == "Bonjour, peux-tu m'aider en algorithmique ?"
        assert received == {"audio": b"fake-mp4-audio", "mime_type": "audio/mp4"}
        usage = client.get("/api/chat/usage")
        assert usage.json()["credits_used_today"] == 0
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_voice_transcription_rejects_unsupported_audio_type(tmp_path, monkeypatch):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'voice-transcription-type.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override_db():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = lambda: User(
        id=1, email="safari@example.com", role="user", is_active=True
    )
    try:
        response = TestClient(app, client=("safari-voice-type-test", 50122)).post(
            "/api/chat/voice/transcribe",
            content=b"not-audio",
            headers={"Content-Type": "text/plain"},
        )
        assert response.status_code == 415
    finally:
        app.dependency_overrides.clear()
        engine.dispose()

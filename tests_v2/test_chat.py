from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from v2_backend.chat import get_current_user
from v2_backend.database import Base, get_db
from v2_backend.main import app
from v2_backend.models import User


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
            assert response.json()["provider"] == "Gemini"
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


def test_chat_forwards_photo_to_vision_provider(tmp_path, monkeypatch):  # attachment guidance is appended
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
    image_data = base64.b64encode(b"sample-image").decode("ascii")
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
        assert response.json()["provider"] == "Gemini"
        assert received["message"].startswith("Explique cette photo.")
        assert "INSTRUCTION PRIORITAIRE POUR LES FICHIERS JOINTS" in received["message"]
        assert "TÂCHE SPÉCIALE" in received["message"]
        assert received["images"][0]["mime_type"] == "image/png"
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_algorithm_photo_request_proposes_replacement_without_translating(monkeypatch):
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
    assert proposal["type"] == "replace_algorithm"
    assert proposal["algorithm"] == algorithm
    assert "[[AC_ACTION]]" not in clean


def test_algorithm_photo_detection_requires_photo_and_algorithm_intent():
    from v2_backend.chat import _is_algorithm_photo_request

    image = [{"mime_type": "image/png", "data": "aW1hZ2U="}]
    assert _is_algorithm_photo_request("Corrige cet algorithme", image)
    assert not _is_algorithm_photo_request("Bonjour", image)
    assert not _is_algorithm_photo_request("Corrige cet algorithme", [])



def test_uploaded_exercise_without_extra_instruction_gets_direct_task_guidance():
    from v2_backend.chat import _attachment_intent_instruction

    guidance = _attachment_intent_instruction(
        [{"name": "Nouveau Document texte.txt", "text": "Ecrit un algoritim qui demande à utilise si majeur ou pas"}],
        [],
    )

    assert "fais directement le travail demandé" in guidance
    assert "Ne réponds pas par un résumé" in guidance
    assert "Pose une seule question uniquement" in guidance


def test_no_attachment_does_not_add_attachment_guidance():
    from v2_backend.chat import _attachment_intent_instruction

    assert _attachment_intent_instruction([], []) == ""



def test_action_proposal_extracts_valid_algorithm_replacement():
    import json
    from v2_backend.chat import _extract_action_proposal

    algorithm = "Algorithme Test\nDébut\n    Ecrire(\"Bonjour\")\nFin"
    marker = "[[AC_ACTION]]" + json.dumps(
        {"type": "replace_algorithm", "algorithm": algorithm}, ensure_ascii=False
    ) + "[[/AC_ACTION]]"
    answer, proposal = _extract_action_proposal(
        "Voici la correction.\n\n" + marker, "Ancien algorithme"
    )

    assert answer == "Voici la correction."
    assert proposal == {"type": "replace_algorithm", "algorithm": algorithm}


def test_action_proposal_allows_translation_only_with_editor_content():
    from v2_backend.chat import _extract_action_proposal

    marker = '[[AC_ACTION]]{"type":"translate"}[[/AC_ACTION]]'
    answer, proposal = _extract_action_proposal("Je peux lancer la traduction. " + marker, "Algorithme Test")

    assert answer == "Je peux lancer la traduction."
    assert proposal == {"type": "translate"}
    _, rejected = _extract_action_proposal(marker, "")
    assert rejected is None


def test_malformed_action_proposal_is_never_executable():
    from v2_backend.chat import _extract_action_proposal

    malformed = '[[AC_ACTION]]{"type":"delete_everything"}[[/AC_ACTION]]'
    answer, proposal = _extract_action_proposal("Réponse. " + malformed, "Algorithme Test")

    assert answer == "Réponse."
    assert proposal is None

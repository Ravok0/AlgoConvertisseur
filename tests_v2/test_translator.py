from fastapi.testclient import TestClient

from v2_backend.main import app


def test_v2_serves_home_and_login_pages():
    client = TestClient(app)
    home = client.get("/")
    login = client.get("/connexion")

    assert home.status_code == 200
    assert "AlgoConvertisseur" in home.text
    assert login.status_code == 200
    assert "Firebase" in login.text or "firebase" in login.text.lower()


def test_translation_route_preserves_existing_response_contract(monkeypatch):
    client = TestClient(app)
    monkeypatch.setattr("v2_backend.main.generate_c", lambda algorithm: "int main(void) { return 0; }")

    response = client.post("/api/translate", json={"algorithm": "Algorithme Test"})

    assert response.status_code == 200
    assert response.json() == {
        "success": True,
        "code": "int main(void) { return 0; }",
    }


def test_translation_route_rejects_empty_algorithm():
    client = TestClient(app)

    response = client.post("/api/translate", json={"algorithm": "   "})

    assert response.status_code == 400
    assert "error" in response.json()


def test_translation_route_returns_line_error_from_engine(monkeypatch):
    client = TestClient(app)

    def invalid_algorithm(_):
        raise ValueError("Erreur de syntaxe à la ligne 7")

    monkeypatch.setattr("v2_backend.main.generate_c", invalid_algorithm)
    response = client.post("/api/translate", json={"algorithm": "Algorithme invalide"})

    assert response.status_code == 422
    assert response.json()["line"] == 7

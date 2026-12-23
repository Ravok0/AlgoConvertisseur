from fastapi.testclient import TestClient

from v2_backend.main import app


def test_password_reset_action_route_serves_firebase_handler():
    client = TestClient(app)
    response = client.get(
        "/auth/action",
        params={"mode": "resetPassword", "oobCode": "test-one-time-code"},
    )

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert "Récupération du compte" in response.text
    assert "verifyPasswordResetCode" in response.text
    assert "confirmPasswordReset" in response.text
    assert "test-one-time-code" not in response.text


def test_password_reset_page_validates_password_and_handles_expired_links():
    client = TestClient(app)
    response = client.get("/auth/action")

    assert response.status_code == 200
    page = response.text
    assert 'id="newPassword"' in page
    assert 'id="confirmPassword"' in page
    assert "password.length < 8" in page
    assert "password !== confirmation" in page
    assert "auth/expired-action-code" in page
    assert "auth/invalid-action-code" in page
    assert "history.replaceState" in page

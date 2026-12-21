from pathlib import Path

from fastapi.testclient import TestClient

from v2_backend.main import app


ROOT = Path(__file__).resolve().parents[1]


def test_chat_history_and_examples_are_scoped_to_firebase_uid():
    source = (ROOT / "interface" / "index.html").read_text(encoding="utf-8")
    assert 'const scopedKey=name=>"ac."+name+(storageUid?":"+storageUid:":guest")' in source
    assert 'algo-auth-user-changed' in source
    assert 'localStorage.getItem("ac.chats")' not in source
    assert 'localStorage.getItem("ac.examples")' not in source
    assert 'localStorage.setItem(scopedKey("chats")' in source
    assert 'localStorage.setItem(scopedKey("examples")' in source


def test_password_reset_page_is_served_by_custom_route():
    response = TestClient(app).get("/auth/action?mode=resetPassword&oobCode=test")
    assert response.status_code == 200
    assert "Nouveau mot de passe" in response.text
    assert "Confirmer le nouveau mot de passe" in response.text
    assert "verifyPasswordResetCode" in response.text
    assert "confirmPasswordReset" in response.text


def test_password_reset_email_uses_custom_action_url():
    source = (ROOT / "v2_backend" / "auth.py").read_text(encoding="utf-8")
    assert '"/auth/action?"' in source
    assert '"mode": "resetPassword"' in source
    assert '"oobCode": oob_code' in source



def test_password_reset_page_has_loading_and_duplicate_click_guard():
    source = (ROOT / "interface" / "index.html").read_text(encoding="utf-8")
    assert 'id="forgotPage"' in source
    assert 'id="forgotForm"' in source
    assert 'id="forgotEmail"' in source
    assert "let passwordResetBusy=false" in source
    assert "if(passwordResetBusy)return" in source
    assert "forgotSubmit.disabled=true" in source
    assert 'forgotSubmit.querySelector("span").textContent="Envoi en cours…"' in source
    assert 'forgotSubmit.disabled=false' in source
    assert 'request("/api/auth/request-password-reset",{email},"POST",false)' in source
    assert 'id="forgotBack"' in source

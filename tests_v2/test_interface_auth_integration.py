"""Static contract tests for the standalone interface-v3 candidate page."""
from html.parser import HTMLParser
from pathlib import Path

PAGE = Path(__file__).resolve().parents[1] / "interface" / "index (7).html"


class IdCollector(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []

    def handle_starttag(self, tag, attrs):
        for key, value in attrs:
            if key == "id" and value:
                self.ids.append(value)


def read_page():
    assert PAGE.is_file(), "La page candidate index (7).html doit exister."
    return PAGE.read_text(encoding="utf-8")


def test_candidate_page_has_no_duplicate_html_ids():
    parser = IdCollector()
    parser.feed(read_page())
    assert len(parser.ids) == len(set(parser.ids))


def test_firebase_auth_is_connected_to_v2_auth_routes():
    page = read_page()
    for expected in (
        "firebase-assistant-integration",
        "createUserWithEmailAndPassword",
        "signInWithEmailAndPassword",
        "signInWithPopup",
        'authApi("sync")',
        'authApi("me"',
        'authApi("send-verification")',
        'authApi("verify-email-code"',
        '"/api/auth/request-password-reset"',
    ):
        assert expected in page, f"Intégration Firebase manquante : {expected}"


def test_chat_uses_authenticated_api_and_server_side_credits():
    page = read_page()
    assert 'request("/api/chat",payload,"POST",true)' in page
    assert 'request("/api/chat/usage",undefined,"GET")' in page
    assert "ensureChatAccess" in page
    assert "credits_remaining" in page
    assert "L’assistant sera relié à ton compte à l’étape suivante." not in page
    assert "L’assistant sera relié à ton compte dans la prochaine étape." not in page


def test_chat_attachments_match_backend_limits_and_formats():
    page = read_page()
    assert "files.length>=3" in page
    assert "f.size>4194304" in page
    assert "files.reduce((n,x)=>n+x.size,0)+f.size" in page
    assert "mime_type:mime,data:btoa(binary)" in page
    assert ".docx" in page and ".pdf" in page
    assert "image/webp" in page
    assert 'amSign.classList.toggle("hidden",logged)' in page
    assert 'sSign.classList.toggle("hidden",logged)' in page
    assert ':scope > .fld' in page
    assert '$("lsw").parentElement.classList.add("hidden")' in page


def test_settings_signup_uses_firebase_registration_mode():
    page = read_page()
    assert 'if($("sSign"))$("sSign").onclick=()=>openAuth(true);' in page


def test_fake_login_and_fake_assistant_responses_are_removed():
    page = read_page()
    assert "La connexion réelle arrive à l’étape suivante" not in page
    assert "L’assistant sera relié à ton compte dans la prochaine étape" not in page
    assert "setTimeout(()=>{const x=" not in page

def test_assistant_settings_match_actual_attachment_limits():
    page = read_page()
    assert '<span class="val">3 fichiers, 4 Mo chacun · 8 Mo au total</span>' in page
    assert "files.length>=3" in page
    assert "f.size>4194304" in page
    assert "total>8388608" in page


def test_feedback_form_displays_server_errors():
    page = read_page()
    assert 'fetch("/api/feedback"' in page
    assert "data.detail||data.message" in page
    assert "Le formulaire n’est pas encore relié au serveur" not in page

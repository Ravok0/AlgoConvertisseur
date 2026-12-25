from pathlib import Path
import re
import shutil
import subprocess
import tempfile

import pytest


@pytest.mark.parametrize("relative_path", ["interface/admin.html", "interface/index.html", "interface/connexion.html"])
def test_frontend_inline_javascript_is_valid(relative_path):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is not installed; JavaScript syntax check is unavailable.")
    source_path = Path(__file__).resolve().parents[1] / relative_path
    source = source_path.read_text(encoding="utf-8")
    scripts = [
        (match.group(1), match.group(2))
        for match in re.finditer(r'<script([^>]*)>(.*?)</script>', source, flags=re.DOTALL | re.IGNORECASE)
        if match.group(2).strip() and "application/ld+json" not in match.group(1).lower()
    ]
    assert scripts, f"No inline JavaScript found in {relative_path}"
    for index, (_, script) in enumerate(scripts):
        with tempfile.NamedTemporaryFile("w", suffix=".mjs", encoding="utf-8", delete=False) as temporary:
            temporary.write(script)
            temporary_path = temporary.name
        try:
            result = subprocess.run([node, "--check", temporary_path], capture_output=True, text=True, check=False)
            assert result.returncode == 0, f"{relative_path} inline script {index + 1}: {result.stderr}"
        finally:
            Path(temporary_path).unlink(missing_ok=True)


def test_admin_login_uses_integrated_site_modal_and_returns_to_admin():
    root = Path(__file__).resolve().parents[1]
    site = (root / "interface/index.html").read_text(encoding="utf-8")
    admin = (root / "interface/admin.html").read_text(encoding="utf-8")
    assert 'location.href="/?admin_login=1"' in admin
    assert 'new URLSearchParams(window.location.search).get("admin_login")==="1"' in site
    assert 'if(adminLoginReturn)openAuth(false);' in site
    assert 'if(adminShortcutActive){adminShortcutActive=false;openAdminConsole();return true}' in site
    assert 'if(adminShortcutActive){adminShortcutActive=false;openAdminConsole();return}' in site
    assert 'accountState=await authApi("sync")' in site
    verification_gate = 'if(accountState.verification_required||!user.emailVerified)'
    admin_shortcut = 'if(adminShortcutActive){adminShortcutActive=false;openAdminConsole();return true}'
    assert verification_gate in site
    assert site.index(verification_gate) < site.index(admin_shortcut)
    assert 'if(step===1 && event.key==="2")' in site
    assert 'event.key.toLowerCase()==="m"' in site
    assert 'window.__algoAdminShortcut=()=>{adminShortcutActive=true;' in site
    assert 'typeof window.__algoAdminShortcut==="function")window.__algoAdminShortcut()' in site
    assert 'if(step===2 && event.key.toLowerCase()==="m"){event.preventDefault();reset();if(typeof window.__algoAdminShortcut==="function")window.__algoAdminShortcut();return}' in site
    assert 'overlay.querySelector("iframe").src="/admin-secret-123?open="+Date.now()' in site
    assert 'frame.src="about:blank"' in site
    assert 'window.location.assign("/admin-secret-123")' not in site
    assert '"/api/admin/mfa/challenge"' in (root / "v2_backend/admin.py").read_text(encoding="utf-8")
    assert 'mfaGate.showModal()' in admin
    assert 'api("/mfa/setup",{method:"POST"})' in admin
    assert "La configuration MFA est obligatoire" in admin
    assert "Saisis le code de vérification à 6 chiffres pour accéder à l’administration." in admin
    assert "Ouvre Google Authenticator et saisis" not in admin
    assert 'clipboardData?.getData("text")' in admin
    assert 'mfaInputs[n+1].focus()' in admin
    assert 'location.href="/connexion?next=%2Fadmin-secret-123"' not in admin


def test_registration_collects_and_persists_display_name():
    root = Path(__file__).resolve().parents[1]
    site = (root / "interface/index.html").read_text(encoding="utf-8")
    assert 'id="regNameField"' in site
    assert 'id="regName"' in site
    assert 'autocomplete="name"' in site
    assert 'updateProfile as updateFirebaseProfile' in site
    assert 'await updateFirebaseProfile(credential.user,{displayName})' in site
    assert 'authApi("profile",{display_name:displayName},"PUT")' in site
    assert 'if claims.get("name"):' in (root / "v2_backend/auth.py").read_text(encoding="utf-8")


def test_admin_and_homepage_use_the_same_firebase_project_config():
    root = Path(__file__).resolve().parents[1]
    site = (root / "interface/index.html").read_text(encoding="utf-8")
    admin = (root / "interface/admin.html").read_text(encoding="utf-8")
    site_key = re.search(r'apiKey:\\s*"([^"]+)"', site)
    admin_key = re.search(r'apiKey:\\s*"([^"]+)"', admin)
    assert site_key, "Firebase API key is missing from the homepage."
    assert admin_key, "Firebase API key is missing from the admin page."
    assert admin_key.group(1) == site_key.group(1), "Admin and homepage must use the same Firebase project."


def test_public_announcement_is_uncached_and_clears_empty_banner():
    root = Path(__file__).resolve().parents[1]
    homepage = (root / "interface" / "index.html").read_text(encoding="utf-8")
    backend = (root / "v2_backend" / "main.py").read_text(encoding="utf-8")
    admin = (root / "interface" / "admin.html").read_text(encoding="utf-8")
    assert 'fetch("/api/site-config", { cache: "no-store"' in homepage
    assert 'banner.hidden = true;' in homepage
    assert 'banner.textContent = "";' in homepage
    assert 'headers={"Cache-Control": "no-store, max-age=0"}' in backend
    assert 'data-a="announcement-delete"' in admin
    assert 'announcement:""' in admin


def test_admin_moderation_separates_site_and_ai_bans():
    root = Path(__file__).resolve().parents[1]
    admin = (root / "v2_backend" / "admin.py").read_text(encoding="utf-8")
    chat = (root / "v2_backend" / "chat.py").read_text(encoding="utf-8")
    frontend = (root / "interface" / "admin.html").read_text(encoding="utf-8")
    assert 'scope: str = Field(default="site", pattern="^(site|ai)$")' in admin
    assert '"admin_user_ai_banned"' in admin
    assert '"admin_user_site_banned"' in admin
    assert 'ai_banned_user_' in chat
    assert "Le traducteur classique reste disponible" in chat
    assert 'scope:mode' in frontend


def test_site_and_ai_maintenance_are_independent_and_admin_stays_accessible():
    root = Path(__file__).resolve().parents[1]
    backend = (root / "v2_backend" / "main.py").read_text(encoding="utf-8")
    admin = (root / "v2_backend" / "admin.py").read_text(encoding="utf-8")
    frontend = (root / "interface" / "admin.html").read_text(encoding="utf-8")
    assert 'db.get(AppSetting, "site_maintenance_mode")' in backend
    assert 'db.get(AppSetting, "maintenance_mode")' not in backend[backend.index('@app.post("/api/translate")'):]
    assert 'path.startswith("/api/admin/")' in backend
    assert 'request.query_params.get("admin_login") == "1"' in backend
    assert "site_maintenance_mode: bool | None = None" in admin
    assert 'toggle("site_maintenance_mode"' in frontend
    assert 'toggle("maintenance_mode","Maintenance de l’IA"' in frontend


def test_admin_dashboard_uses_account_name_and_readable_weekly_stats():
    root = Path(__file__).resolve().parents[1]
    frontend = (root / "interface" / "admin.html").read_text(encoding="utf-8")
    assert 'overview?.admin?.display_name' in frontend
    assert "Nombre de traductions terminées chaque jour" in frontend
    assert "overflow-wrap:anywhere" in frontend
    assert '/favicon.svg' in frontend


def test_voice_input_requests_permission_and_supports_continuous_listening():
    root = Path(__file__).resolve().parents[1]
    site = (root / "interface/index.html").read_text(encoding="utf-8")
    assert 'navigator.mediaDevices?.getUserMedia' in site
    assert 'echoCancellation:true,noiseSuppression:true,autoGainControl:true' in site
    assert 'rec.continuous=true' in site
    assert 'rec.interimResults=true' in site
    assert 'rec.lang="fr-FR"' in site
    assert 'window.AudioContext||window.webkitAudioContext' in site
    assert 'micIndicator.classList.add("active")' in site
    assert 'restartTimer=setTimeout(startRecognition,300)' in site
    assert 'row.append(plus,cam,ta,ana,mic,micIndicator,snd)' in site
    assert 'mic.disabled=true' not in site


def test_safari_voice_fallback_uses_media_recorder_and_server_transcription():
    root = Path(__file__).resolve().parents[1]
    site = (root / "interface/index.html").read_text(encoding="utf-8")
    assert "window.MediaRecorder" in site
    assert 'new MediaRecorder(permissionStream' in site
    assert 'mic.title="Arrêter l’enregistrement"' in site
    assert 'fetch("/api/chat/voice/transcribe"' in site
    assert '"Content-Type":blob.type.split(";")[0]||"audio/mp4"' in site
    assert 'micIndicator.lastElementChild.textContent="Transcription…"' in site
    assert 'ta.value=baseText+transcript' in site

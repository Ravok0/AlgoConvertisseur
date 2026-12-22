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


def test_admin_login_returns_to_admin_without_changing_default_site_login():
    root = Path(__file__).resolve().parents[1]
    login = (root / "interface/connexion.html").read_text(encoding="utf-8")
    admin = (root / "interface/admin.html").read_text(encoding="utf-8")
    assert 'get("next") === "/admin" ? "/admin" : "/"' in login
    assert 'if (returnTo === "/admin") window.location.replace("/admin");' in login
    assert 'else window.location.replace("/");' in login
    assert '" /connexion?next=%2Fadmin"' not in admin
    assert '"/connexion?next=%2Fadmin"' in admin

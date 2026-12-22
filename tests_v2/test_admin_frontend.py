from pathlib import Path
import re
import shutil
import subprocess
import tempfile

import pytest


@pytest.mark.parametrize("relative_path", ["interface/admin.html", "interface/index.html"])
def test_frontend_module_scripts_have_valid_javascript(relative_path):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is not installed; JavaScript syntax check is unavailable.")
    source_path = Path(__file__).resolve().parents[1] / relative_path
    source = source_path.read_text(encoding="utf-8")
    scripts = re.findall(r'<script(?:\\s+type=["\\']module["\\'])?[^>]*>(.*?)</script>', source, flags=re.DOTALL)
    assert scripts, f"No inline script found in {relative_path}"
    with tempfile.NamedTemporaryFile("w", suffix=".mjs", encoding="utf-8", delete=False) as temporary:
        temporary.write("\\n".join(scripts))
        temporary_path = temporary.name
    try:
        result = subprocess.run([node, "--check", temporary_path], capture_output=True, text=True, check=False)
        assert result.returncode == 0, result.stderr
    finally:
        Path(temporary_path).unlink(missing_ok=True)

from pathlib import Path


def test_mobile_assistant_has_keyboard_aware_viewport_layout():
    page = Path(__file__).resolve().parents[1] / "interface" / "index.html"
    source = page.read_text(encoding="utf-8")

    assert 'id="mobile-assistant-viewport-fix"' in source
    assert 'id="mobile-assistant-viewport-fix-js"' in source
    assert "visualViewport" in source
    assert "ac-keyboard-open" in source
    assert "@media(max-width:375px)" in source
    assert "#v-ai #aiComposer" in source
    assert "100dvh" in source

from html.parser import HTMLParser
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


HTML_FILE = Path(__file__).resolve().parent / "interface" / "index.html"


class InterfaceParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []
        self.scripts = []
        self.in_script = False
        self.current_script = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            self.ids.append(attrs["id"])
        if tag == "script":
            self.in_script = True
            self.current_script = []

    def handle_data(self, data):
        if self.in_script:
            self.current_script.append(data)

    def handle_endtag(self, tag):
        if tag == "script" and self.in_script:
            self.scripts.append("".join(self.current_script))
            self.in_script = False


def main():
    print("=== TEST DE L'INTERFACE WEB ===")
    if not HTML_FILE.is_file():
        print("[ECHEC] interface/index.html introuvable.")
        return 1

    source = HTML_FILE.read_text(encoding="utf-8")
    parser = InterfaceParser()
    parser.feed(source)
    parser.close()

    duplicates = sorted({item for item in parser.ids if parser.ids.count(item) > 1})
    if duplicates:
        print("[ECHEC] Identifiants HTML en double :", ", ".join(duplicates))
        return 1

    required = {
        "translator", "examples", "learn", "help", "algorithm", "output",
        "inputHighlight", "newExample", "customList", "builtInList"
    }
    missing = sorted(required.difference(parser.ids))
    if missing:
        print("[ECHEC] Éléments d'interface absents :", ", ".join(missing))
        return 1

    if not parser.scripts:
        print("[ECHEC] Aucun script JavaScript trouvé.")
        return 1

    node = shutil.which("node")
    if node is None:
        print("[ATTENTION] Node.js absent : vérification syntaxique JavaScript ignorée.")
    else:
        for index, script in enumerate(parser.scripts, start=1):
            checked = subprocess.run(
                [node, "--check"],
                input=script,
                text=True,
                capture_output=True
            )
            if checked.returncode:
                print(f"[ECHEC] Syntaxe JavaScript invalide dans le script {index}.")
                print(checked.stderr)
                return 1

    print("[OK] Structure HTML, identifiants et JavaScript vérifiés.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

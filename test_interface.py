from html.parser import HTMLParser
from pathlib import Path
import shutil
import subprocess


ROOT = Path(__file__).resolve().parent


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


def inspect_page(path, required_ids, node):
    if not path.is_file():
        print(f"[ECHEC] {path.relative_to(ROOT)} introuvable.")
        return False

    source = path.read_text(encoding="utf-8")
    parser = InterfaceParser()
    parser.feed(source)
    parser.close()

    duplicates = sorted({item for item in parser.ids if parser.ids.count(item) > 1})
    if duplicates:
        print(f"[ECHEC] Identifiants HTML en double dans {path.name} :", ", ".join(duplicates))
        return False

    missing = sorted(required_ids.difference(parser.ids))
    if missing:
        print(f"[ECHEC] Éléments absents dans {path.name} :", ", ".join(missing))
        return False

    if not parser.scripts:
        print(f"[ECHEC] Aucun script JavaScript dans {path.name}.")
        return False

    if node:
        for index, script in enumerate(parser.scripts, start=1):
            checked = subprocess.run(
                [node, "--check", "--input-type=module"],
                input=script,
                text=True,
                capture_output=True
            )
            if checked.returncode:
                print(f"[ECHEC] Syntaxe JavaScript invalide dans {path.name}, script {index}.")
                print(checked.stderr)
                return False

    print(f"[OK] {path.name} : structure, identifiants et JavaScript vérifiés.")
    return source


def main():
    print("=== TEST DES INTERFACES WEB V2 ===")
    node = shutil.which("node")
    if node is None:
        print("[ATTENTION] Node.js absent : vérification syntaxique JavaScript ignorée.")

    home = inspect_page(
        ROOT / "interface" / "index.html",
        {
            "v-home", "v-trad", "v-ex", "v-ai", "v-learn", "v-help",
            "al", "outH", "go", "cards", "lessons", "steps",
            "aiComposer", "miniComposer", "newChat",
            "openLogin", "openLogin2", "openLogin3",
            "fbForm", "fbSend", "status"
        },
        node
    )
    if not home:
        return 1

    required_home_features = {
        "/api/translate", "/api/chat", "/api/chat/usage",
        "firebase-app.js", "firebase-auth.js", 'authApi("sync")',
        "/api/feedback", "attachments", "credits_remaining",
        "window.__algoAuth={", "ensureChatAccess:async",
        'sendChat:(payload,signal)=>request("/api/chat"'
    }
    missing_features = sorted(item for item in required_home_features if item not in home)
    if missing_features:
        print("[ECHEC] Fonctions absentes de la nouvelle interface :", ", ".join(missing_features))
        return 1
    if "La connexion réelle arrive à l’étape suivante" in home or "L’assistant sera relié à ton compte" in home:
        print("[ECHEC] Une action factice est encore présente dans l’interface principale.")
        return 1

    account = inspect_page(
        ROOT / "interface" / "connexion.html",
        {
            "form", "verificationForm", "verificationCode", "email",
            "password", "passwordToggle", "remember", "forgot",
            "googleButton", "loginTab", "registerTab"
        },
        node
    )
    if not account:
        return 1

    required_login_features = {
        "verify-email-code", "/api/auth/request-password-reset",
        "signInWithEmailAndPassword", "signInWithPopup",
        'window.location.replace("/")',
        'id="connexion-reference-style"', "#14264f", "#f8f7f3",
        "sample-algo", "sample-c"
    }
    missing_login_features = sorted(item for item in required_login_features if item not in account)
    if missing_login_features:
        print("[ECHEC] Fonctions ou styles absents de la page de connexion :", ", ".join(missing_login_features))
        return 1

    forbidden_dashboard = {
        "TON ESPACE PERSONNEL", "accountDashboard", "showAccountDashboard",
        "savedExamplesList", "accountCredits", "accountRemember", "accountLogout"
    }
    remaining_dashboard = sorted(item for item in forbidden_dashboard if item in account)
    if remaining_dashboard:
        print("[ECHEC] L’ancien tableau de bord est encore présent :", ", ".join(remaining_dashboard))
        return 1

    print("[OK] Traduction, authentification Firebase, assistant IA, crédits et nouvelle page de connexion contrôlés.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

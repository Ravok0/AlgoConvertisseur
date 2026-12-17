from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from threading import Lock
import json
import os
import re
import time

from converter.generator_c import generate_c

ROOT = Path(__file__).resolve().parent
WEB_DIR = ROOT / "interface"
HOST = os.environ.get("HOST", "0.0.0.0" if os.environ.get("PORT") else "127.0.0.1")
PORT = int(os.environ.get("PORT", "8000"))
MAX_BODY_SIZE = 100_000
MAX_ALGORITHM_LINES = 5_000
RATE_LIMIT_REQUESTS = 30
RATE_LIMIT_WINDOW_SECONDS = 60
RATE_LIMIT_LOCK = Lock()
REQUEST_HISTORY = {}

STATIC_FILES = {
    "/": (WEB_DIR / "index.html", "text/html; charset=utf-8"),
    "/index.html": (WEB_DIR / "index.html", "text/html; charset=utf-8"),
    "/favicon.svg": (ROOT / "favicon.svg", "image/svg+xml"),
    "/logo.svg": (ROOT / "logo.svg", "image/svg+xml"),
    "/captures/traducteur.svg": (ROOT / "captures" / "traducteur.svg", "image/svg+xml"),
    "/captures/exemples.svg": (ROOT / "captures" / "exemples.svg", "image/svg+xml"),
    "/captures/guide-1-ecrire.svg": (ROOT / "captures" / "guide-1-ecrire.svg", "image/svg+xml"),
    "/captures/guide-2-traduire.svg": (ROOT / "captures" / "guide-2-traduire.svg", "image/svg+xml"),
    "/captures/guide-3-resultat.svg": (ROOT / "captures" / "guide-3-resultat.svg", "image/svg+xml"),
    "/captures/guide-4-copier.svg": (ROOT / "captures" / "guide-4-copier.svg", "image/svg+xml"),
}


def is_rate_limited(client_ip, now=None):
    """Limite les traductions par adresse IP sur une fenêtre glissante."""
    current_time = time.monotonic() if now is None else now
    cutoff = current_time - RATE_LIMIT_WINDOW_SECONDS
    with RATE_LIMIT_LOCK:
        recent = [
            timestamp
            for timestamp in REQUEST_HISTORY.get(client_ip, [])
            if timestamp > cutoff
        ]
        if len(recent) >= RATE_LIMIT_REQUESTS:
            REQUEST_HISTORY[client_ip] = recent
            return True
        recent.append(current_time)
        REQUEST_HISTORY[client_ip] = recent
        if len(REQUEST_HISTORY) > 2_048:
            for ip in list(REQUEST_HISTORY):
                kept = [
                    timestamp
                    for timestamp in REQUEST_HISTORY[ip]
                    if timestamp > cutoff
                ]
                if kept:
                    REQUEST_HISTORY[ip] = kept
                else:
                    del REQUEST_HISTORY[ip]
        return False


class AlgoConverterHandler(BaseHTTPRequestHandler):
    def _send(self, status, body, content_type="application/json; charset=utf-8"):
        encoded = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(encoded)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path in ("/robots.txt", "/sitemap.xml"):
            site_url = os.environ.get("SITE_URL", "").strip().rstrip("/")
            if not site_url:
                host = self.headers.get("Host", "")
                if host:
                    scheme = self.headers.get("X-Forwarded-Proto", "https")
                    site_url = f"{scheme}://{host}"
            if not site_url:
                self._send(503, "SITE_URL n'est pas configuré.", "text/plain; charset=utf-8")
                return
            if path == "/robots.txt":
                body = f"User-agent: *\nAllow: /\nSitemap: {site_url}/sitemap.xml\n"
                self._send(200, body, "text/plain; charset=utf-8")
            else:
                body = (
                    '<?xml version="1.0" encoding="UTF-8"?>\n'
                    '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                    f"<url><loc>{site_url}/</loc></url></urlset>"
                )
                self._send(200, body, "application/xml; charset=utf-8")
            return

        resource = STATIC_FILES.get(path)
        if resource is None:
            self._send(404, "Page introuvable.", "text/plain; charset=utf-8")
            return

        file_path, content_type = resource
        if not file_path.is_file():
            self._send(500, "Un fichier du site est introuvable.", "text/plain; charset=utf-8")
            return
        encoded = file_path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header("Cache-Control", "no-cache" if path in ("/", "/index.html") else "public, max-age=3600")
        self.end_headers()
        self.wfile.write(encoded)

    def do_POST(self):
        if urlsplit(self.path).path != "/api/translate":
            self._send(404, json.dumps({"error": "Route inconnue."}))
            return
        if is_rate_limited(self.client_address[0]):
            self._send(429, json.dumps({
                "error": "Trop de demandes en peu de temps. Attends une minute avant de réessayer."
            }))
            return

        try:
            self.connection.settimeout(10)
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0:
                self._send(400, json.dumps({"error": "La requête est vide."}))
                return
            if length > MAX_BODY_SIZE:
                self._send(413, json.dumps({"error": "L'algorithme est trop volumineux."}))
                return

            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            algorithm = payload.get("algorithm", "") if isinstance(payload, dict) else ""
            if not isinstance(algorithm, str) or not algorithm.strip():
                self._send(400, json.dumps({"error": "Écris ou ouvre un algorithme avant de traduire."}))
                return
            if len(algorithm.splitlines()) > MAX_ALGORITHM_LINES:
                self._send(413, json.dumps({
                    "error": f"L'algorithme dépasse la limite de {MAX_ALGORITHM_LINES} lignes."
                }, ensure_ascii=False))
                return

            code = generate_c(algorithm)
            self._send(200, json.dumps({"success": True, "code": code}, ensure_ascii=False))
        except (json.JSONDecodeError, UnicodeDecodeError):
            self._send(400, json.dumps({"error": "La requête reçue est invalide."}))
        except ValueError as error:
            message = str(error)
            match = re.search(r"ligne\s+(\d+)", message, re.IGNORECASE)
            self._send(422, json.dumps({
                "success": False,
                "error": message,
                "line": int(match.group(1)) if match else None
            }, ensure_ascii=False))
        except Exception as error:
            self.log_error("Erreur interne : %s", error)
            self._send(500, json.dumps({
                "error": "Une erreur inattendue est survenue. Réessaie ou consulte la console."
            }, ensure_ascii=False))

    def log_message(self, format, *args):
        print("[AlgoConverter] " + (format % args))


def main():
    server = ThreadingHTTPServer((HOST, PORT), AlgoConverterHandler)
    print("=" * 56)
    print("AlgoConvertisseur - Traducteur d'algorithmes vers C")
    print("Le site est prêt ! Ouvre cette adresse dans ton navigateur :")
    print(f"http://127.0.0.1:{PORT}")
    print("Pour arrêter le serveur : Ctrl + C")
    print("=" * 56)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nArrêt d'AlgoConvertisseur...")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()

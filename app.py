from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import json
import re

from converter.generator_c import generate_c

ROOT = Path(__file__).resolve().parent
WEB_DIR = ROOT / "interface"
HOST = "127.0.0.1"
PORT = 8000
MAX_BODY_SIZE = 1_000_000


class AlgoConverterHandler(BaseHTTPRequestHandler):
    def _send(self, status, body, content_type="application/json; charset=utf-8"):
        encoded = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(encoded)

    def do_GET(self):
        if self.path not in ("/", "/index.html"):
            self._send(404, "Page introuvable.", "text/plain; charset=utf-8")
            return
        index = WEB_DIR / "index.html"
        if not index.is_file():
            self._send(500, "Le fichier interface/index.html est introuvable.", "text/plain; charset=utf-8")
            return
        self._send(200, index.read_bytes(), "text/html; charset=utf-8")

    def do_POST(self):
        if self.path != "/api/translate":
            self._send(404, json.dumps({"error": "Route inconnue."}))
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0 or length > MAX_BODY_SIZE:
                self._send(413, json.dumps({"error": "Le fichier est vide ou trop volumineux."}))
                return
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            algorithm = payload.get("algorithm", "")
            if not isinstance(algorithm, str) or not algorithm.strip():
                self._send(400, json.dumps({"error": "Écris ou ouvre un algorithme avant de traduire."}))
                return
            code = generate_c(algorithm)
            self._send(200, json.dumps({"success": True, "code": code}, ensure_ascii=False))
        except json.JSONDecodeError:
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
                "error": "Une erreur inattendue est survenue. Vérifie l'algorithme ou consulte la console."
            }, ensure_ascii=False))

    def log_message(self, format, *args):
        print("[AlgoConverter] " + (format % args))


def main():
    server = ThreadingHTTPServer((HOST, PORT), AlgoConverterHandler)
    print("=" * 56)
    print("AlgoConverter - Traducteur d'algorithmes vers le langage C")
    print(f"Interface : http://{HOST}:{PORT}")
    print("Pour arrêter le serveur : Ctrl + C")
    print("=" * 56)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nArrêt d'AlgoConverter...")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()

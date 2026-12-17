"""Tests des limites et protections de l'endpoint de traduction."""
import app


def main():
    assert app.MAX_BODY_SIZE == 100_000, app.MAX_BODY_SIZE
    assert app.MAX_ALGORITHM_LINES == 5_000, app.MAX_ALGORITHM_LINES
    assert app.RATE_LIMIT_REQUESTS == 30, app.RATE_LIMIT_REQUESTS
    assert app.RATE_LIMIT_WINDOW_SECONDS == 60, app.RATE_LIMIT_WINDOW_SECONDS

    app.REQUEST_HISTORY.clear()
    ip = "192.0.2.10"
    for index in range(app.RATE_LIMIT_REQUESTS):
        if app.is_rate_limited(ip, now=100 + index):
            raise AssertionError("La limite a été déclenchée trop tôt.")

    if not app.is_rate_limited(ip, now=130):
        raise AssertionError("La 31e requête aurait dû être limitée.")

    if app.is_rate_limited(ip, now=161):
        raise AssertionError("La fenêtre devrait autoriser une nouvelle requête.")

    print("[OK] Taille maximale, nombre de lignes et limitation par IP.")
    print("TOUS LES TESTS DE SÉCURITÉ DU SERVEUR SONT RÉUSSIS.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

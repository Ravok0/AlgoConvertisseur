from v2_backend.database import normalize_database_url


def test_standard_postgres_url_uses_psycopg3_driver():
    url = normalize_database_url(
        "postgresql://user:secret@ep-example.neon.tech/app?sslmode=require"
    )

    assert url.startswith("postgresql+psycopg://")
    assert "user:secret@" in url
    assert "sslmode=require" in url


def test_postgres_short_scheme_uses_psycopg3_driver():
    url = normalize_database_url("postgres://user:secret@localhost/app")

    assert url.startswith("postgresql+psycopg://")


def test_sqlite_url_is_unchanged():
    url = normalize_database_url("sqlite:///./test.db")

    assert url == "sqlite:///./test.db"

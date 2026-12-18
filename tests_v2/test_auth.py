from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from v2_backend.database import Base, get_db
from v2_backend.main import app


def make_client(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'auth.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    def override_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()
    app.dependency_overrides[get_db] = override_db
    return TestClient(app)


def test_register_login_me_logout(tmp_path):
    client = make_client(tmp_path)
    payload = {"email": "student@example.test", "password": "Correct-Horse-Battery-42!"}
    response = client.post("/api/auth/register", json=payload)
    assert response.status_code == 201
    assert response.json()["role"] == "user"
    assert client.get("/api/auth/me").status_code == 200
    csrf = client.cookies.get("algo_csrf")
    assert csrf
    logout = client.post("/api/auth/logout", headers={"x-csrf-token": csrf})
    assert logout.status_code == 200
    assert client.get("/api/auth/me").status_code == 401
    login = client.post("/api/auth/login", json=payload)
    assert login.status_code == 200
    assert client.get("/api/auth/me").status_code == 200
    app.dependency_overrides.clear()


def test_register_rejects_short_password(tmp_path):
    client = make_client(tmp_path)
    response = client.post("/api/auth/register", json={"email": "x@example.test", "password": "short"})
    assert response.status_code == 422
    app.dependency_overrides.clear()


def test_logout_requires_csrf_token(tmp_path):
    client = make_client(tmp_path)
    client.post("/api/auth/register", json={"email": "csrf@example.test", "password": "Correct-Horse-Battery-42!"})
    response = client.post("/api/auth/logout")
    assert response.status_code == 403
    app.dependency_overrides.clear()

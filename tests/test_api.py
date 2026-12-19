import os
import uuid

os.environ["JWT_SECRET"] = "test-secret"
os.environ["DB_PATH"] = "test.db"
if os.path.exists("test.db"):
    os.remove("test.db")

from fastapi.testclient import TestClient

from main import app

client = TestClient(app)


def auth_headers():
    username = "user_" + uuid.uuid4().hex[:8]
    client.post("/auth/register", json={"username": username, "password": "secret123"})
    login = client.post("/auth/login", json={"username": username, "password": "secret123"})
    return {"Authorization": "Bearer " + login.json()["access_token"]}


def test_create_category():
    response = client.post("/api/categories", json={"name": "Еда", "monthly_limit": 1000}, headers=auth_headers())
    assert response.status_code == 201
    assert "id" in response.json()


def test_unknown_category_returns_404():
    assert client.get("/api/categories/999999").status_code == 404


def test_create_without_login_returns_401():
    response = client.post("/api/categories", json={"name": "Еда", "monthly_limit": 1000})
    assert response.status_code == 401
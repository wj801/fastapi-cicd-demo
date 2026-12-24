import pytest
from fastapi.testclient import TestClient

from wl814_fastapi_demo.main import app

client = TestClient(app)


def test_home():
    response = client.get("/")
    assert response.status_code == 200
    assert response.json()["docs"] == "/docs"
    assert response.json()["message"]


def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_version_in_development(monkeypatch):
    monkeypatch.delenv("APP_COMMIT", raising=False)
    assert client.get("/version").json() == {"version": "0.5.0", "commit": "development"}


def test_version_reports_deployed_commit(monkeypatch):
    monkeypatch.setenv("APP_COMMIT", "a" * 40)
    assert client.get("/version").json()["commit"] == "a" * 40


def test_hello():
    response = client.get("/hello/Jeremy")
    assert response.status_code == 200
    assert response.json() == {"message": "Hello, Jeremy!"}


@pytest.mark.parametrize("a,b,expected", [(1, 2, 3), (-3, 2, -1), (0, 0, 0)])
def test_add(a, b, expected):
    response = client.post("/add", json={"a": a, "b": b})
    assert response.status_code == 200
    assert response.json() == {"result": expected}


@pytest.mark.parametrize(
    "body",
    [{"a": 1}, {"a": "one", "b": 2}, {"a": True, "b": 2}, {"a": 1, "b": 2, "c": 3}],
)
def test_invalid_add_is_rejected(body):
    assert client.post("/add", json=body).status_code == 422


def test_api_documentation():
    assert client.get("/docs").status_code == 200
    assert "/add" in client.get("/openapi.json").json()["paths"]

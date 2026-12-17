import pytest

from app.app import app


@pytest.fixture
def client():
    app.config["TESTING"] = True
    with app.test_client() as test_client:
        yield test_client


def test_index(client):
    response = client.get("/")

    assert response.status_code == 200
    assert "message" in response.get_json()
    assert "hostname" in response.get_json()


def test_healthz(client):
    response = client.get("/healthz")

    assert response.status_code == 200
    assert response.get_json()["status"] == "ok"


def test_info(client):
    response = client.get("/info")

    assert response.status_code == 200
    data = response.get_json()
    assert "greeting" in data
    assert "port" in data
    assert "hostname" in data

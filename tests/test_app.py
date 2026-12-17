"""Tests for the sample Flask application."""

import pytest
from app.app import app


@pytest.fixture
def test_client():
    """Provide a configured Flask test client."""
    app.config["TESTING"] = True
    with app.test_client() as test_client:
        yield test_client


def test_index(test_client):
    """Test the index endpoint."""
    response = test_client.get("/")

    assert response.status_code == 200
    assert "message" in response.get_json()
    assert "hostname" in response.get_json()


def test_healthz(test_client):
    """Test the health endpoint."""
    response = test_client.get("/healthz")

    assert response.status_code == 200
    assert response.get_json()["status"] == "ok"


def test_info(test_client):
    """Test the application information endpoint."""
    response = test_client.get("/info")

    assert response.status_code == 200
    data = response.get_json()
    assert "greeting" in data
    assert "port" in data
    assert "hostname" in data

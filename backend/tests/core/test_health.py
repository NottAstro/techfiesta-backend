"""GET /api/health: liveness of the database and the Celery broker (assumption A6; exposes no data)."""

from __future__ import annotations

import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from apps.core import views

pytestmark = pytest.mark.django_db


@pytest.mark.srs("FR-API-1")
def test_health_is_public_json_under_api_and_reports_each_dependency(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response["Content-Type"].startswith("application/json")
    assert response.json() == {"ok": True, "checks": {"database": "ok", "broker": "ok"}}


def test_health_reports_503_with_the_envelope_when_a_dependency_is_down(client, monkeypatch):
    def broker_down():
        raise RedisConnectionError("down")

    monkeypatch.setattr(views, "_ping_broker", broker_down)
    response = client.get("/api/health")
    assert response.status_code == 503
    body = response.json()
    assert body["ok"] is False
    assert body["code"] == "SERVER_ERROR"
    assert body["checks"] == {"database": "ok", "broker": "unavailable"}

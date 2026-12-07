"""Live metrics and the quality report endpoint."""
from fastapi.testclient import TestClient

from finmate.api import create_app
from finmate.auth import DEMO_PASSWORD, Auth
from finmate.metrics import Metrics, percentile


def signed_in():
    client = TestClient(create_app(llm=None, auth=Auth(), dev_tokens=False))
    token = client.post("/api/auth/login", json={"username": "rahul", "password": DEMO_PASSWORD}).json()["token"]
    return client, {"Authorization": f"Bearer {token}"}


def test_percentiles():
    assert percentile([], 50) is None
    assert percentile([10, 20, 30, 40, 50, 60, 70, 80, 90, 100], 50) == 50
    assert percentile([5], 99) == 5
    assert percentile(list(range(1, 101)), 95) == 95


def test_requests_and_copilot_are_counted_without_personal_data():
    client, head = signed_in()
    client.get("/api/dashboard", headers=head)
    client.get("/api/transactions", headers=head)
    client.get("/api/transactions", headers=head)
    client.get("/api/health")                      # not counted
    client.post("/api/copilot/stream", headers=head, json={"message": "Create a monthly budget of 40000"})
    client.post("/api/copilot/stream", headers=head, json={"message": "Explain XIRR"})
    snap = client.get("/api/metrics", headers=head).json()
    routes = {r["route"]: r["count"] for r in snap["routes"]}
    assert routes["/api/transactions"] == 2 and "/api/health" not in routes and "/api/metrics" not in routes
    assert snap["requests"]["total"] >= 5 and snap["requests"]["errors_5xx"] == 0
    kinds = snap["copilot"]["by_kind"]
    assert kinds["card"]["count"] == 1 and kinds["model"]["count"] == 1
    assert kinds["card"]["first_response_p50_ms"] is not None
    assert snap["copilot"]["intents"].get("budget") == 1
    assert len(snap["timeline"]) == 30
    text = str(snap)
    assert "budget of 40000" not in text and "rahul" not in text      # no messages or user ids


def test_metrics_need_sign_in_and_quality_report_is_served():
    client, head = signed_in()
    assert client.get("/api/metrics").status_code == 401
    assert client.get("/api/metrics/quality").status_code == 401
    report = client.get("/api/metrics/quality", headers=head)
    assert report.status_code == 200 and report.json()["total"] > 50


def test_failed_requests_are_counted():
    metrics = Metrics()
    metrics.request("/api/x", 500, 12.0)
    metrics.request("/api/x", 200, 8.0)
    snap = metrics.snapshot()
    assert snap["requests"]["error_rate_pct"] == 50.0

import os
import uuid

import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver

from finmate import persistence
from finmate.api import create_app
from finmate.persistence import open_checkpointer

URL = os.getenv("TEST_DATABASE_URL", "")
AUTH = {"Authorization": "Bearer demo-rahul"}


def test_no_url_means_memory():
    saver, close = open_checkpointer("  ")
    assert isinstance(saver, InMemorySaver)
    close()


def test_unreachable_database_fails_without_leaking_the_url(monkeypatch):
    monkeypatch.setattr(persistence, "CONNECT_TIMEOUT_SECONDS", 1)
    with pytest.raises(RuntimeError) as err:
        open_checkpointer("postgresql://someone:s3cret@127.0.0.1:1/nothing")
    assert "s3cret" not in str(err.value)


def test_state_outlives_the_app_and_shutdown_hook_runs(store):
    saver, closed = InMemorySaver(), []
    body = {"message": "Can I buy a house in 10 years?", "conversation_id": "c1"}
    with TestClient(create_app(store, None, saver, lambda: closed.append(True))) as first:
        first.post("/api/copilot/chat", json=body, headers=AUTH)
    second = TestClient(create_app(store, None, saver))
    assert len(second.get("/api/copilot/history?conversation_id=c1", headers=AUTH).json()) == 2
    assert closed == [True]


@pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL not set")
def test_conversation_and_pending_import_survive_a_restart(store):
    conversation = uuid.uuid4().hex
    csv = "Date,Description,Debit,Credit\n01/12/2026,Test shop,100,\n"

    saver, close = open_checkpointer(URL)
    with TestClient(create_app(store, None, saver, close)) as first:
        assert first.get("/api/health").json()["checkpointer"] == "postgres"
        streamed = first.post("/api/copilot/stream", headers=AUTH,
                              json={"message": "Can I buy a house in 10 years?", "conversation_id": conversation})
        assert "event: answer" in streamed.text and "event: error" not in streamed.text
        import_id = first.post("/api/imports", headers=AUTH,
                               json={"filename": "a.csv", "content": csv}).json()["import_id"]

    saver, close = open_checkpointer(URL)   # a new pool, as after a restart
    with TestClient(create_app(store, None, saver, close)) as second:
        history = second.get(f"/api/copilot/history?conversation_id={conversation}", headers=AUTH).json()
        assert [m["role"] for m in history] == ["user", "assistant"]
        assert second.get(f"/api/imports/{import_id}", headers=AUTH).json()["status"] == "pending_review"
        done = second.post(f"/api/imports/{import_id}/commit", headers=AUTH, json={"rows": []})
        assert done.status_code == 200


def test_unencoded_at_sign_is_refused_before_connecting():
    with pytest.raises(RuntimeError) as err:
        open_checkpointer("postgresql://someone:ab@cd@127.0.0.1:1/nothing")
    assert "ab@cd" not in str(err.value)

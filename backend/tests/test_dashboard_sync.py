"""Tests for dashboard synchronization through the persistent mailbox."""

from uuid import uuid4

from fastapi import BackgroundTasks

from backend import web
from backend import runtime


def test_dashboard_sync_returns_saved_database_emails(monkeypatch):
    user_id = str(uuid4())
    emails = [{
        "id": "mail-1",
        "connection_id": "connection-1",
        "from": "sender@example.com",
        "subject": "Update",
        "received": "2026-10-15T10:00:00+00:00",
        "preview": "A short preview",
        "labels": ["Updates"],
    }]
    sync_calls = []
    background = BackgroundTasks()

    def fake_connections(request_user_id):
        return [{"id": "connection-1", "gmail_email": "person@example.com"}]

    def fake_sync(request_user_id, user_email):
        sync_calls.append((request_user_id, user_email))
        return {
            "status": "success",
            "changed_email_ids_by_connection": {"connection-1": ["mail-1"]},
        }

    monkeypatch.setattr(web, "sync_persistent_mailbox", fake_sync)
    monkeypatch.setattr(web, "list_user_gmail_connections", fake_connections)
    monkeypatch.setattr(web, "get_persistent_emails", lambda request_user_id: emails)

    result = web.sync_dashboard_emails(background, {"id": user_id, "email": "person@example.com"})

    assert sync_calls == [(user_id, "person@example.com")]
    assert result["sync_status"] == "success"
    assert result["emails"][0]["account_email"] == "person@example.com"
    assert result["emails"][0]["connection_id"] == "connection-1"
    assert len(background.tasks) == 1
    assert background.tasks[0].func is web.enrich_saved_mailbox
    assert background.tasks[0].args == (user_id, "connection-1", ["mail-1"])


def test_dashboard_sync_runs_each_connected_gmail_account(monkeypatch):
    user_id = str(uuid4())
    connections = [
        {"id": "connection-1", "gmail_email": "first@example.com"},
        {"id": "connection-2", "gmail_email": "second@example.com"},
    ]
    sync_calls = []

    monkeypatch.setattr(runtime, "list_user_gmail_connections", lambda _user_id: connections)

    def fake_sync_one(request_user_id, connection_id):
        sync_calls.append((request_user_id, connection_id))
        return {"status": "success", "checked": 2, "classified": 1, "failed": 0}

    monkeypatch.setattr(runtime, "_sync_one_persistent_mailbox", fake_sync_one)

    result = runtime.sync_persistent_mailbox(user_id)

    assert sync_calls == [(user_id, "connection-1"), (user_id, "connection-2")]
    assert result == {
        "status": "success",
        "checked": 4,
        "classified": 2,
        "failed": 0,
        "accounts_processed": 2,
    }


def test_dashboard_sync_can_target_one_connected_gmail_account(monkeypatch):
    user_id = str(uuid4())
    connections = [
        {"id": "connection-1", "gmail_email": "first@example.com"},
        {"id": "connection-2", "gmail_email": "second@example.com"},
    ]
    sync_calls = []

    monkeypatch.setattr(runtime, "list_user_gmail_connections", lambda _user_id: connections)
    monkeypatch.setattr(
        runtime,
        "_sync_one_persistent_mailbox",
        lambda request_user_id, connection_id: sync_calls.append(connection_id)
        or {"status": "success", "checked": 0, "classified": 0, "failed": 0},
    )

    result = runtime.sync_persistent_mailbox(user_id, connection_id="connection-2")

    assert sync_calls == ["connection-2"]
    assert result["accounts_processed"] == 1


def test_foreground_saves_mail_without_waiting_for_scheduled_ai(monkeypatch):
    events = []
    state = {"initial_sync_complete": True, "last_history_id": "old"}
    monkeypatch.setattr(runtime, "list_user_gmail_connections", lambda _: [{"id": "account"}])
    monkeypatch.setattr(runtime, "get_mailbox_sync_state", lambda *_: state)
    monkeypatch.setattr(runtime, "acquire_mailbox_sync_lock", lambda *_, **__: events.append("lock") or True)
    monkeypatch.setattr(runtime, "prepare_incremental_mailbox_sync", lambda *_: object())
    monkeypatch.setattr(
        runtime, "fetch_gmail_history_changes",
        lambda *_: {"history_id": "new", "emails": [{"id": "gmail-1", "internal_date": 1}], "deleted_ids": []},
    )
    monkeypatch.setattr(
        runtime, "upsert_mailbox_emails",
        lambda *_: events.append("emails") or {"gmail-1": {"id": "db-1"}},
    )
    monkeypatch.setattr(runtime, "upsert_mailbox_email_bodies", lambda *_: events.append("bodies"))
    monkeypatch.setattr(runtime, "update_mailbox_sync_state", lambda *_: events.append("cursor"))
    monkeypatch.setattr(runtime, "release_mailbox_sync_lock", lambda *_, **__: events.append("unlock"))
    monkeypatch.setattr(runtime, "_index_recent_email_bodies", lambda *_, **__: events.append("index"))
    monkeypatch.setattr(runtime, "get_unlabeled_mailbox_emails", lambda *_, **__: [])
    monkeypatch.setattr(runtime, "_classify_persistent_emails", lambda *_: events.append("classify") or (1, 0))

    foreground = runtime.sync_persistent_mailbox("user")
    assert foreground["checked"] == 1
    assert events == ["lock", "emails", "bodies", "cursor", "unlock"]

    events.clear()
    scheduled = runtime.sync_persistent_mailbox("user", enrich=True)
    assert scheduled["classified"] == 1
    assert events == ["lock", "emails", "bodies", "cursor", "unlock", "index", "classify"]


def test_disconnect_endpoint_only_disconnects_the_signed_in_users_account(monkeypatch):
    calls = []
    monkeypatch.setattr(
        web,
        "delete_gmail_connection",
        lambda user_id, connection_id: calls.append((user_id, connection_id)) or True,
    )

    result = web.disconnect_gmail_account(
        "connection-1", {"id": "user-1"}
    )

    assert calls == [("user-1", "connection-1")]
    assert result["status"] == "disconnected"

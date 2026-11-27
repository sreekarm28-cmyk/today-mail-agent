"""Regression coverage for efficient Gmail history reads."""

from types import SimpleNamespace

import pytest

from backend import email_tool


def test_history_without_changes_skips_labels_and_messages():
    history = SimpleNamespace(list=lambda **_: SimpleNamespace(execute=lambda: {"historyId": "42"}))
    service = SimpleNamespace(users=lambda: SimpleNamespace(history=lambda: history))
    assert email_tool.fetch_gmail_history_changes(service, "41") == {
        "history_id": "42", "emails": [], "deleted_ids": [],
    }


@pytest.mark.parametrize("error_status", [404, 503])
def test_changed_messages_are_batched_with_per_message_errors(monkeypatch, error_status):
    monkeypatch.setattr(email_tool, "GMAIL_RAW_BATCH_SIZE", 2)
    submitted = []
    rejected = RuntimeError("Gmail request failed")
    rejected.resp = SimpleNamespace(status=error_status)

    class Batch:
        def __init__(self, callback):
            self.callback = callback
            self.ids = []

        def add(self, request, request_id):
            self.ids.append(request_id)

        def execute(self):
            submitted.append(self.ids)
            for message_id in self.ids:
                error = rejected if message_id == "b" else None
                self.callback(message_id, {"id": message_id}, error)

    messages = SimpleNamespace(get=lambda **kwargs: kwargs["id"])
    service = SimpleNamespace(
        users=lambda: SimpleNamespace(messages=lambda: messages),
        new_batch_http_request=Batch,
    )
    results = email_tool._iter_changed_gmail_messages(service, ["a", "b", "c"])
    if error_status == 503:
        with pytest.raises(RuntimeError, match="Gmail request failed"):
            list(results)
        assert submitted == [["a", "b"]]
    else:
        assert list(results) == [("a", {"id": "a"}), ("b", None), ("c", {"id": "c"})]
        assert submitted == [["a", "b"], ["c"]]

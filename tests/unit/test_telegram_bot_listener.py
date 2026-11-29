"""Unit tests for TelegramBotListener, 409 Conflict detection, and remote panic lock."""

import logging
from unittest.mock import MagicMock

from src.adapters.system.telegram_bot_listener import TelegramBotListener


def test_telegram_listener_triggers_on_lock_command():
    on_panic = MagicMock()
    notifier = MagicMock()

    listener = TelegramBotListener(
        bot_token="test_token_123",
        allowed_chat_id="999888",
        on_panic_lock=on_panic,
        notifier=notifier,
        poll_timeout=1,
    )

    poll_resp = MagicMock()
    poll_resp.status_code = 200
    poll_resp.json.return_value = {
        "ok": True,
        "result": [
            {
                "update_id": 101,
                "message": {
                    "chat": {"id": 999888},
                    "text": "/lock",
                },
            }
        ],
    }

    def fake_get(url, params=None, **kwargs):
        if params and params.get("offset") == -1:
            empty = MagicMock()
            empty.status_code = 200
            empty.json.return_value = {"ok": True, "result": []}
            return empty
        listener._stop_event.set()
        return poll_resp

    listener._session.get = fake_get
    listener.run()

    on_panic.assert_called_once()
    notifier.send_telegram.assert_called()
    assert listener.last_update_id == 102


def test_telegram_listener_rejects_unauthorized_chat_id():
    on_panic = MagicMock()
    notifier = MagicMock()

    listener = TelegramBotListener(
        bot_token="test_token_123",
        allowed_chat_id="999888",
        on_panic_lock=on_panic,
        notifier=notifier,
        poll_timeout=1,
    )

    poll_resp = MagicMock()
    poll_resp.status_code = 200
    poll_resp.json.return_value = {
        "ok": True,
        "result": [
            {
                "update_id": 105,
                "message": {
                    "chat": {"id": 111222},  # Unauthorized
                    "text": "/lock",
                },
            }
        ],
    }

    def fake_get(url, params=None, **kwargs):
        if params and params.get("offset") == -1:
            empty = MagicMock()
            empty.status_code = 200
            empty.json.return_value = {"ok": True, "result": []}
            return empty
        listener._stop_event.set()
        return poll_resp

    listener._session.get = fake_get
    listener.run()

    on_panic.assert_not_called()
    notifier.send_telegram.assert_not_called()
    assert listener.last_update_id == 106


def test_telegram_listener_handles_status_and_help():
    on_panic = MagicMock()
    notifier = MagicMock()

    listener = TelegramBotListener(
        bot_token="test_token_123",
        allowed_chat_id="999888",
        on_panic_lock=on_panic,
        notifier=notifier,
        poll_timeout=1,
    )

    poll_resp = MagicMock()
    poll_resp.status_code = 200
    poll_resp.json.return_value = {
        "ok": True,
        "result": [
            {
                "update_id": 110,
                "message": {
                    "chat": {"id": 999888},
                    "text": "/status",
                },
            }
        ],
    }

    def fake_get(url, params=None, **kwargs):
        if params and params.get("offset") == -1:
            empty = MagicMock()
            empty.status_code = 200
            empty.json.return_value = {"ok": True, "result": []}
            return empty
        listener._stop_event.set()
        return poll_resp

    listener._session.get = fake_get
    listener.run()

    on_panic.assert_not_called()
    notifier.send_telegram.assert_called_once()
    assert "TRẠNG THÁI" in notifier.send_telegram.call_args[1]["message"]


def test_telegram_listener_detects_409_conflict_and_invokes_callback(caplog):
    on_panic = MagicMock()
    on_conflict = MagicMock()
    notifier = MagicMock()

    listener = TelegramBotListener(
        bot_token="test_token_123",
        allowed_chat_id="999888",
        on_panic_lock=on_panic,
        notifier=notifier,
        poll_timeout=1,
        on_conflict=on_conflict,
    )

    conflict_resp = MagicMock()
    conflict_resp.status_code = 409

    def fake_get(url, params=None, **kwargs):
        if params and params.get("offset") == -1:
            empty = MagicMock()
            empty.status_code = 200
            empty.json.return_value = {"ok": True, "result": []}
            return empty
        listener._stop_event.set()
        return conflict_resp

    listener._session.get = fake_get
    with caplog.at_level(logging.WARNING):
        listener.run()

    assert listener.conflict_detected is True
    assert "Cloud Relay" in listener.conflict_message
    on_conflict.assert_called_once()
    assert "409 Conflict" in caplog.text
    on_panic.assert_not_called()

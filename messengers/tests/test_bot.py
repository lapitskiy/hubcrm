import asyncio
import os
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("DATABASE_URL", "postgresql://test:test@localhost/test")
os.environ.setdefault("MESSENGERS_PIN_SECRET", "x" * 32)

from app import bot  # noqa: E402
from app import storage  # noqa: E402


class ParseUpdatesTests(unittest.TestCase):
    def test_telegram_private_text_is_parsed(self):
        update = {"message": {"chat": {"id": 7, "type": "private"}, "from": {"id": 7}, "text": " /orders "}}
        self.assertEqual(bot.parse_telegram(update), ("7", "/orders"))

    def test_telegram_group_messages_are_ignored(self):
        update = {"message": {"chat": {"id": -1, "type": "group"}, "from": {"id": 7}, "text": "/orders"}}
        self.assertIsNone(bot.parse_telegram(update))

    def test_telegram_bot_sender_is_ignored(self):
        update = {"message": {"chat": {"id": 7, "type": "private"}, "from": {"id": 7, "is_bot": True}, "text": "/orders"}}
        self.assertIsNone(bot.parse_telegram(update))

    def test_max_dialog_message_is_parsed(self):
        update = {
            "update_type": "message_created",
            "message": {"recipient": {"chat_type": "dialog"}, "sender": {"user_id": 42}, "body": {"text": "/link 12345678"}},
        }
        self.assertEqual(bot.parse_max(update), ("42", "/link 12345678"))

    def test_max_chat_message_is_ignored(self):
        update = {
            "update_type": "message_created",
            "message": {"recipient": {"chat_type": "chat"}, "sender": {"user_id": 42}, "body": {"text": "/orders"}},
        }
        self.assertIsNone(bot.parse_max(update))

    def test_max_bot_started_maps_to_start(self):
        update = {"update_type": "bot_started", "user": {"user_id": 42}}
        self.assertEqual(bot.parse_max(update), ("42", "/start"))


class OrderTextTests(unittest.TestCase):
    def test_order_text_contains_warehouse_name(self):
        text = bot.order_text(
            {"order_number": 15, "status": "В работе", "serial_model": "Модель", "warehouse_id": "w1", "created_at": "2024-05-01T10:00:00"},
            {"w1": "Склад 1"},
        )
        self.assertIn("№15", text)
        self.assertIn("Склад 1", text)
        self.assertIn("2024-05-01", text)


class RespondTests(unittest.IsolatedAsyncioTestCase):
    async def test_unlinked_user_gets_instructions(self):
        with patch.object(bot.storage, "get_link", return_value=None):
            reply = await bot.respond(MagicMock(), "telegram", "7", "/orders")
        self.assertIn("/link", reply)

    async def test_denied_access_returns_message(self):
        with patch.object(bot.storage, "get_link", return_value=("u", "t")), patch.object(
            bot, "answer", AsyncMock(side_effect=PermissionError("denied"))
        ):
            reply = await bot.respond(MagicMock(), "max", "7", "/orders")
        self.assertIn("Доступ", reply)

    async def test_logout_unlinks(self):
        with patch.object(bot.storage, "get_link", return_value=("u", "t")), patch.object(bot.storage, "unlink") as unlink:
            reply = await bot.respond(MagicMock(), "telegram", "7", "/logout")
        unlink.assert_called_once_with("telegram", "u", "t")
        self.assertIn("отключён", reply)

    async def test_failed_delivery_does_not_raise(self):
        with patch.object(bot, "respond", AsyncMock(return_value="ok")), patch.object(bot, "send", AsyncMock(side_effect=RuntimeError("down"))):
            await bot.handle("telegram", "7", "/orders")


class StorageHelpersTests(unittest.TestCase):
    def test_pin_digest_is_keyed_and_stable(self):
        self.assertEqual(storage.pin_digest("12345678"), storage.pin_digest("12345678"))
        self.assertNotEqual(storage.pin_digest("12345678"), storage.pin_digest("12345679"))

    def test_consume_pin_rejects_malformed_pin_without_db(self):
        with patch.object(storage, "db") as db:
            self.assertEqual(storage.consume_pin("max", "1", "abc"), "invalid")
            self.assertEqual(storage.consume_pin("max", "1", "1234"), "invalid")
        db.assert_not_called()


if __name__ == "__main__":
    unittest.main()

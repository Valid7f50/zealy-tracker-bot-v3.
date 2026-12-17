import unittest
from datetime import datetime, timedelta, timezone

from src.telegram_delivery import (
    TelegramSendError,
    deliver_pending_notifications,
    retry_delay,
)


class TelegramDeliveryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
        self.item = {
            "key": "sample:quest-1:new",
            "message": "Sample Project | New quest",
            "attempts": 0,
            "next_attempt_at": self.now.isoformat(),
            "status": "pending",
        }
        self.pending = {self.item["key"]: self.item}

    async def test_success_marks_sent_only_after_sender_confirms(self):
        async def sender(token, chat_id, message):
            self.assertEqual((token, chat_id), ("secret-token", "12345"))
            self.assertEqual(message, self.item["message"])
            return 987

        counts = await deliver_pending_notifications(
            self.pending, "secret-token", "12345", self.now, sender
        )
        self.assertEqual(counts["sent"], 1)
        self.assertEqual(self.item["status"], "sent")
        self.assertEqual(self.item["telegram_message_id"], 987)
        self.assertIn("sent_at", self.item)

    async def test_failed_send_stays_pending_and_gets_retry_time(self):
        async def sender(*args):
            raise TelegramSendError("temporary failure")

        counts = await deliver_pending_notifications(
            self.pending, "secret-token", "12345", self.now, sender
        )
        self.assertEqual(counts["failed"], 1)
        self.assertEqual(self.item["status"], "pending")
        self.assertEqual(self.item["attempts"], 1)
        self.assertEqual(
            datetime.fromisoformat(self.item["next_attempt_at"]),
            self.now + timedelta(seconds=30),
        )
        self.assertNotIn("sent_at", self.item)

    async def test_telegram_retry_after_is_respected(self):
        async def sender(*args):
            raise TelegramSendError("rate limited", retry_after=75)

        await deliver_pending_notifications(
            self.pending, "secret-token", "12345", self.now, sender
        )
        self.assertEqual(
            datetime.fromisoformat(self.item["next_attempt_at"]),
            self.now + timedelta(seconds=75),
        )

    async def test_not_yet_due_message_is_not_sent(self):
        self.item["next_attempt_at"] = (
            self.now + timedelta(minutes=2)
        ).isoformat()

        async def sender(*args):
            self.fail("sender should not be called")

        counts = await deliver_pending_notifications(
            self.pending, "secret-token", "12345", self.now, sender
        )
        self.assertEqual(counts["skipped"], 1)
        self.assertEqual(self.item["status"], "pending")
        self.assertEqual(self.item["attempts"], 0)

    async def test_sent_and_failed_records_are_not_retried(self):
        self.item["status"] = "sent"

        async def sender(*args):
            self.fail("sender should not be called")

        counts = await deliver_pending_notifications(
            self.pending, "secret-token", "12345", self.now, sender
        )
        self.assertEqual(counts["skipped"], 1)

    async def test_malformed_retry_time_is_retried_instead_of_stranded(self):
        self.item["next_attempt_at"] = "not-a-date"

        async def sender(*args):
            return 42

        counts = await deliver_pending_notifications(
            self.pending, "secret-token", "12345", self.now, sender
        )
        self.assertEqual(counts["sent"], 1)

    def test_exponential_backoff_is_bounded(self):
        self.assertEqual(retry_delay(1), 30)
        self.assertEqual(retry_delay(2), 60)
        self.assertEqual(retry_delay(3), 120)
        self.assertEqual(retry_delay(20), 3600)

    def test_retry_after_is_bounded(self):
        self.assertEqual(retry_delay(1, retry_after=90), 90)
        self.assertEqual(retry_delay(1, retry_after=999999), 86400)


if __name__ == "__main__":
    unittest.main()

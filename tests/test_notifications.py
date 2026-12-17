import unittest
from datetime import datetime, timedelta, timezone

from src.notifications import (
    build_message,
    detect_project_notifications,
    flatten_quests,
    timer_unlock_at,
)


class NotificationDetectionTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
        self.project = {"id": "sample", "name": "Sample Project"}
        self.quest = {
            "id": "quest-1",
            "name": "Example quest",
            "category_id": "category-1",
            "category_title": "General",
            "locked": False,
            "conditions": [],
            "condition_operator": "AND",
            "rewards": [{"type": "xp", "value": 50}],
        }

    def test_flatten_quests_preserves_detection_fields(self):
        result = flatten_quests([{
            "id": "category-1",
            "title": "General",
            "quests": [{
                "id": "quest-1",
                "name": "Example quest",
                "locked": True,
                "conditions": [{"type": "quest", "fulfilled": False}],
                "conditionOperator": "OR",
                "rewards": [{"type": "xp", "value": 50}],
            }],
        }])
        self.assertEqual(result["quest-1"]["category_id"], "category-1")
        self.assertTrue(result["quest-1"]["locked"])
        self.assertEqual(result["quest-1"]["condition_operator"], "OR")

    def test_first_successful_scan_is_quiet_baseline(self):
        state, pending = {}, {}
        enqueued = detect_project_notifications(
            self.project, {"quest-1": self.quest}, state, pending, self.now
        )
        self.assertEqual(enqueued, [])
        self.assertEqual(pending, {})
        self.assertTrue(state["initialized"])
        self.assertIn("quest-1", state["quests"])

    def test_new_quest_is_enqueued_after_baseline(self):
        state = {"initialized": True, "quests": {}}
        pending = {}
        enqueued = detect_project_notifications(
            self.project, {"quest-1": self.quest}, state, pending, self.now
        )
        self.assertEqual(len(enqueued), 1)
        item = pending[enqueued[0]]
        self.assertEqual(item["kind"], "new")
        self.assertEqual(item["status"], "pending")
        self.assertTrue(item["message"].startswith("<b>Sample Project | V3 | 🆕"))

    def test_failed_delivery_can_remain_pending_without_losing_event(self):
        state = {"initialized": True, "quests": {}}
        pending = {}
        detect_project_notifications(
            self.project, {"quest-1": self.quest}, state, pending, self.now
        )
        item = next(iter(pending.values()))
        self.assertEqual(item["status"], "pending")
        self.assertEqual(item["attempts"], 0)

    def test_timer_reminder_is_queued_inside_eleven_minute_window(self):
        unlock_at = self.now + timedelta(minutes=8)
        quest = dict(self.quest)
        quest.update({
            "locked": True,
            "conditions": [{
                "type": "date",
                "value": unlock_at.isoformat(),
                "fulfilled": False,
            }],
        })
        state = {
            "initialized": True,
            "quests": {
                "quest-1": {
                    "locked": True,
                    "timer_reminded": False,
                    "unlock_notified": False,
                }
            },
        }
        pending = {}
        enqueued = detect_project_notifications(
            self.project, {"quest-1": quest}, state, pending, self.now
        )
        self.assertEqual(len(enqueued), 1)
        self.assertEqual(pending[enqueued[0]]["kind"], "reminder")

    def test_and_timer_waits_for_non_date_conditions(self):
        quest = {
            "conditions": [
                {"type": "date", "value": (self.now + timedelta(minutes=5)).isoformat(), "fulfilled": False},
                {"type": "quest", "fulfilled": False},
            ],
            "condition_operator": "AND",
        }
        self.assertIsNone(timer_unlock_at(quest, self.now))

    def test_or_timer_can_unlock_through_date_condition(self):
        unlock_at = self.now + timedelta(minutes=5)
        quest = {
            "conditions": [
                {"type": "date", "value": unlock_at.isoformat(), "fulfilled": False},
                {"type": "quest", "fulfilled": False},
            ],
            "condition_operator": "OR",
        }
        self.assertEqual(timer_unlock_at(quest, self.now), unlock_at)

    def test_unlocked_transition_is_queued(self):
        state = {
            "initialized": True,
            "quests": {
                "quest-1": {
                    "locked": True,
                    "timer_reminded": False,
                    "unlock_notified": False,
                }
            },
        }
        pending = {}
        enqueued = detect_project_notifications(
            self.project, {"quest-1": self.quest}, state, pending, self.now
        )
        self.assertEqual(len(enqueued), 1)
        self.assertEqual(pending[enqueued[0]]["kind"], "unlocked")
        self.assertTrue(pending[enqueued[0]]["message"].startswith("<b>Sample Project | V3 | 🔓"))

    def test_reminder_message_starts_with_project_and_v3_label(self):
        message = build_message("reminder", self.project, self.quest, self.now)
        self.assertTrue(message.startswith("<b>Sample Project | V3 | ⏳"))

    def test_every_message_starts_with_project_and_includes_detected_time(self):
        message = build_message("new", self.project, self.quest, self.now)
        self.assertTrue(message.startswith("<b>Sample Project | V3 | 🆕"))
        self.assertIn("<b>Detected:</b>", message)
        self.assertIn("WAT", message)
        self.assertIn("https://zealy.io/cw/sample/questboard/category-1/quest-1", message)


if __name__ == "__main__":
    unittest.main()

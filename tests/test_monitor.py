import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from src.monitor import run_monitor
from src.state import empty_state, save_state


class MonitorIntegrationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
        self.project = {
            "id": "sample",
            "name": "Sample Project",
            "url": "https://zealy.io/cw/sample/questboard",
            "enabled": True,
        }
        self.categories = [{
            "id": "general",
            "title": "General",
            "totalQuestCount": 1,
            "quests": [{
                "id": "quest-1",
                "name": "Example quest",
                "locked": False,
                "conditions": [],
                "rewards": [{"type": "xp", "value": 25}],
            }],
        }]

    def write_config(self, directory):
        config_path = Path(directory) / "projects.json"
        config_path.write_text(
            json.dumps({"projects": [self.project]}), encoding="utf-8"
        )
        return config_path

    async def test_first_scan_sets_quiet_baseline_and_persists_state(self):
        with tempfile.TemporaryDirectory() as directory:
            config = self.write_config(directory)
            state_path = Path(directory) / "state.json"

            async def scanner(projects):
                return [self.categories]

            async def sender(*args):
                self.fail("baseline must not send a notification")

            result = await run_monitor(
                "token", "chat", config, state_path, scanner, sender, self.now
            )

            state = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(result["scans"]["successful"], 1)
            self.assertEqual(result["scans"]["queued"], 0)
            self.assertTrue(state["projects"]["sample"]["initialized"])
            self.assertEqual(state["pending_notifications"], {})

    async def test_failed_project_scan_does_not_overwrite_previous_state(self):
        with tempfile.TemporaryDirectory() as directory:
            config = self.write_config(directory)
            state_path = Path(directory) / "state.json"
            original = empty_state()
            original["projects"]["sample"] = {
                "initialized": True,
                "quests": {"old-quest": {"locked": True}},
                "marker": "preserve-me",
            }
            save_state(state_path, original)

            async def scanner(projects):
                return [RuntimeError("temporary scan failure")]

            async def sender(*args):
                return 100

            result = await run_monitor(
                "token", "chat", config, state_path, scanner, sender, self.now
            )
            state = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(result["scans"]["failed"], 1)
            self.assertEqual(state["projects"]["sample"], original["projects"]["sample"])

    async def test_new_quest_is_saved_before_delivery_attempt(self):
        with tempfile.TemporaryDirectory() as directory:
            config = self.write_config(directory)
            state_path = Path(directory) / "state.json"
            original = empty_state()
            original["projects"]["sample"] = {"initialized": True, "quests": {}}
            save_state(state_path, original)

            async def scanner(projects):
                return [self.categories]

            async def sender(token, chat_id, message):
                saved = json.loads(state_path.read_text(encoding="utf-8"))
                self.assertEqual(len(saved["pending_notifications"]), 1)
                self.assertIn("Sample Project", message)
                raise RuntimeError("temporary Telegram failure")

            result = await run_monitor(
                "token", "chat", config, state_path, scanner, sender, self.now
            )
            state = json.loads(state_path.read_text(encoding="utf-8"))
            item = next(iter(state["pending_notifications"].values()))
            self.assertEqual(result["scans"]["queued"], 1)
            self.assertEqual(result["delivery"]["failed"], 1)
            self.assertEqual(item["status"], "pending")
            self.assertEqual(item["attempts"], 1)
            self.assertIn("next_attempt_at", item)

    async def test_confirmed_send_is_persisted_as_sent(self):
        with tempfile.TemporaryDirectory() as directory:
            config = self.write_config(directory)
            state_path = Path(directory) / "state.json"
            original = empty_state()
            original["projects"]["sample"] = {"initialized": True, "quests": {}}
            save_state(state_path, original)

            async def scanner(projects):
                return [self.categories]

            async def sender(*args):
                return 456

            await run_monitor(
                "token", "chat", config, state_path, scanner, sender, self.now
            )
            state = json.loads(state_path.read_text(encoding="utf-8"))
            item = next(iter(state["pending_notifications"].values()))
            self.assertEqual(item["status"], "sent")
            self.assertEqual(item["telegram_message_id"], 456)

    async def test_missing_telegram_configuration_fails_before_scanning(self):
        async def scanner(projects):
            self.fail("scanner must not run without Telegram configuration")

        with tempfile.TemporaryDirectory() as directory:
            config = self.write_config(directory)
            with self.assertRaises(RuntimeError):
                await run_monitor(None, None, config, Path(directory) / "state.json", scanner)


if __name__ == "__main__":
    unittest.main()

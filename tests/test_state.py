import json
import tempfile
import unittest
from pathlib import Path

from src.state import StateError, empty_state, load_state, save_state


class StateStorageTests(unittest.TestCase):
    def test_missing_file_returns_empty_state_without_creating_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "nested" / "state.json"
            self.assertEqual(load_state(path), empty_state())
            self.assertFalse(path.exists())

    def test_save_and_reload_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.json"
            state = empty_state()
            state["projects"]["sample"] = {
                "initialized": True,
                "quests": {"quest-1": {"locked": False}},
            }
            state["pending_notifications"]["sample:quest-1:new"] = {
                "status": "pending",
                "message": "Sample Project | New quest",
            }

            save_state(path, state)

            self.assertEqual(load_state(path), state)
            self.assertTrue(path.read_text(encoding="utf-8").endswith("\n"))

    def test_corrupt_json_raises_instead_of_resetting(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.json"
            path.write_text("{broken", encoding="utf-8")
            with self.assertRaises(StateError):
                load_state(path)

    def test_unknown_schema_version_raises(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.json"
            state = empty_state()
            state["schema_version"] = 999
            path.write_text(json.dumps(state), encoding="utf-8")
            with self.assertRaises(StateError):
                load_state(path)

    def test_invalid_state_sections_raise(self):
        state = empty_state()
        state["projects"] = []
        with self.assertRaises(StateError):
            save_state("unused.json", state)

        state = empty_state()
        state["pending_notifications"] = None
        with self.assertRaises(StateError):
            save_state("unused.json", state)

    def test_failed_validation_does_not_replace_existing_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.json"
            original = empty_state()
            save_state(path, original)
            invalid = dict(original, schema_version=2)
            with self.assertRaises(StateError):
                save_state(path, invalid)
            self.assertEqual(load_state(path), original)


if __name__ == "__main__":
    unittest.main()

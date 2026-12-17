import subprocess
import unittest
from unittest.mock import patch

from src.state_sync import StateSyncError, commit_and_push_state, pull_latest_state


class StateSyncTests(unittest.TestCase):
    @patch("src.state_sync.subprocess.run")
    def test_pull_uses_rebase_and_autostash(self, run):
        run.return_value = subprocess.CompletedProcess([], 0, "", "")
        pull_latest_state("state_store")
        self.assertEqual(
            run.call_args.args[0],
            ["git", "pull", "--rebase", "--autostash"],
        )

    @patch("src.state_sync.subprocess.run")
    def test_no_commit_when_state_file_has_no_changes(self, run):
        run.side_effect = [
            subprocess.CompletedProcess([], 0, "", ""),
            subprocess.CompletedProcess([], 0, "", ""),
        ]
        self.assertFalse(commit_and_push_state("state_store"))
        self.assertEqual(run.call_count, 2)

    @patch("src.state_sync.subprocess.run")
    def test_changed_state_is_committed_and_pushed(self, run):
        run.side_effect = [
            subprocess.CompletedProcess([], 0, "", ""),
            subprocess.CompletedProcess([], 0, " M state.json", ""),
            subprocess.CompletedProcess([], 0, "", ""),
            subprocess.CompletedProcess([], 0, "", ""),
        ]
        self.assertTrue(commit_and_push_state("state_store"))
        self.assertEqual(run.call_count, 4)
        self.assertEqual(run.call_args.args[0], ["git", "push"])

    @patch("src.state_sync.time.sleep")
    @patch("src.state_sync.subprocess.run")
    def test_push_conflict_pulls_and_retries(self, run, sleep):
        run.side_effect = [
            subprocess.CompletedProcess([], 0, "", ""),
            subprocess.CompletedProcess([], 0, " M state.json", ""),
            subprocess.CompletedProcess([], 0, "", ""),
            subprocess.CompletedProcess([], 1, "", "rejected"),
            subprocess.CompletedProcess([], 0, "", ""),
            subprocess.CompletedProcess([], 0, "", ""),
        ]
        self.assertTrue(commit_and_push_state("state_store", attempts=2))
        self.assertEqual(run.call_count, 6)
        sleep.assert_called_once_with(1)

    @patch("src.state_sync.subprocess.run")
    def test_failed_pull_raises(self, run):
        run.return_value = subprocess.CompletedProcess([], 1, "", "network failure")
        with self.assertRaises(StateSyncError):
            pull_latest_state("state_store")


if __name__ == "__main__":
    unittest.main()

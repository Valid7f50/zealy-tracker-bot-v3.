"""Git synchronization for durable state stored in a separate repository."""

import subprocess
import time
from pathlib import Path


class StateSyncError(RuntimeError):
    """The durable state repository could not be synchronized."""


def _git(repo_path, *args, timeout=30):
    try:
        result = subprocess.run(
            ["git", *args],
            cwd=Path(repo_path),
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise StateSyncError(f"Git {' '.join(args[:2])} failed: {type(exc).__name__}") from exc

    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "unknown git error").strip()
        raise StateSyncError(
            f"Git {' '.join(args[:2])} failed (exit {result.returncode}): {detail[-400:]}"
        )
    return result


def pull_latest_state(repo_path):
    """Fetch the newest committed state before each scan cycle."""
    _git(repo_path, "pull", "--rebase", "--autostash", timeout=30)


def commit_and_push_state(repo_path, state_file="state.json", attempts=3):
    """Commit state changes and push them, rebasing/retrying on a race."""
    repo_path = Path(repo_path)
    relative_state = str(Path(state_file))
    _git(repo_path, "add", "--", relative_state, timeout=15)

    status = _git(
        repo_path, "status", "--porcelain", "--", relative_state, timeout=15
    )
    if not status.stdout.strip():
        return False

    _git(
        repo_path,
        "-c", "user.name=Zealy Tracker Bot V3",
        "-c", "user.email=zealy-tracker-bot-v3@users.noreply.github.com",
        "commit", "-m", "Update V3 monitoring state",
        timeout=20,
    )

    last_error = None
    for attempt in range(max(1, attempts)):
        try:
            _git(repo_path, "push", timeout=30)
            return True
        except StateSyncError as exc:
            last_error = exc
            if attempt + 1 >= attempts:
                break
            _git(repo_path, "pull", "--rebase", "--autostash", timeout=30)
            time.sleep(1 + attempt)

    raise StateSyncError(
        f"Could not push monitoring state after {attempts} attempts: {last_error}"
    )

"""Validated, crash-safe JSON state storage."""

import json
import os
import tempfile
from pathlib import Path


SCHEMA_VERSION = 1


class StateError(RuntimeError):
    """State is corrupt, incompatible, or cannot be safely persisted."""


def empty_state():
    return {
        "schema_version": SCHEMA_VERSION,
        "projects": {},
        "pending_notifications": {},
    }


def validate_state(state):
    if not isinstance(state, dict):
        raise StateError("State root must be a JSON object")
    if state.get("schema_version") != SCHEMA_VERSION:
        raise StateError(
            f"Unsupported state schema version: {state.get('schema_version')!r}"
        )
    if not isinstance(state.get("projects"), dict):
        raise StateError("State 'projects' must be an object")
    if not isinstance(state.get("pending_notifications"), dict):
        raise StateError("State 'pending_notifications' must be an object")
    return state


def load_state(path):
    """Load state, creating an empty in-memory state only when the file is absent.

    Existing corrupt or incompatible state raises StateError. It is never
    silently replaced with an empty state.
    """
    state_path = Path(path)
    if not state_path.exists():
        return empty_state()

    try:
        with state_path.open("r", encoding="utf-8") as handle:
            state = json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        raise StateError(f"Could not read state file {state_path}: {exc}") from exc

    return validate_state(state)


def save_state(path, state):
    """Atomically replace the state file after validating and syncing contents."""
    validate_state(state)
    state_path = Path(path)
    parent = state_path.parent
    try:
        parent.mkdir(parents=True, exist_ok=True)
        fd, temporary_name = tempfile.mkstemp(
            prefix=f".{state_path.name}.", suffix=".tmp", dir=str(parent)
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(state, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary_name, state_path)
            try:
                directory_fd = os.open(parent, os.O_RDONLY)
                try:
                    os.fsync(directory_fd)
                finally:
                    os.close(directory_fd)
            except OSError:
                # Some platforms/filesystems do not support directory fsync.
                pass
        except Exception:
            try:
                os.unlink(temporary_name)
            except FileNotFoundError:
                pass
            raise
    except (OSError, TypeError, ValueError) as exc:
        raise StateError(f"Could not safely save state file {state_path}: {exc}") from exc

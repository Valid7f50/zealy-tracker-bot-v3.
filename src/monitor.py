"""Orchestrate Zealy scans, durable notification queuing, and Telegram delivery."""

import asyncio
import json
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from src.notifications import detect_project_notifications, flatten_quests
from src.state import load_state, save_state
from src.state_sync import commit_and_push_state, pull_latest_state
from src.telegram_delivery import deliver_pending_notifications, send_telegram_message
from playwright.async_api import async_playwright

from src.zealy import fetch_all_questboards, fetch_all_questboards_in_browser


LOGGER = logging.getLogger("zealy_tracker_v3")
ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = ROOT / "config" / "projects.json"
DEFAULT_STATE = ROOT / "data" / "state.json"


def load_projects(path=DEFAULT_CONFIG):
    try:
        with Path(path).open("r", encoding="utf-8") as handle:
            config = json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Could not load project configuration: {exc}") from exc

    projects = config.get("projects") if isinstance(config, dict) else None
    if not isinstance(projects, list):
        raise RuntimeError("Project configuration must contain a projects list")

    enabled = []
    seen = set()
    for project in projects:
        if not isinstance(project, dict):
            raise RuntimeError("Every project configuration entry must be an object")
        if not project.get("enabled", True):
            continue
        project_id = project.get("id")
        name = project.get("name")
        url = project.get("url")
        if not all(isinstance(value, str) and value.strip()
                   for value in (project_id, name, url)):
            raise RuntimeError("Enabled projects require non-empty id, name, and url")
        if project_id in seen:
            raise RuntimeError(f"Duplicate project ID in configuration: {project_id}")
        seen.add(project_id)
        enabled.append({"id": project_id, "name": name, "url": url})

    if not enabled:
        raise RuntimeError("No enabled projects are configured")
    return enabled


async def run_monitor(
    token,
    chat_id,
    config_path=DEFAULT_CONFIG,
    state_path=DEFAULT_STATE,
    scanner=fetch_all_questboards,
    sender=send_telegram_message,
    now=None,
    state_repo_path=None,
):
    """Run one scan cycle. Failed projects never overwrite their previous state."""
    if not token or not chat_id:
        raise RuntimeError(
            "Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in the environment"
        )

    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    now = now.astimezone(timezone.utc)

    projects = load_projects(config_path)
    if state_repo_path:
        pull_latest_state(state_repo_path)
    state = load_state(state_path)
    results = await scanner(projects)

    if len(results) != len(projects):
        raise RuntimeError(
            f"Scanner returned {len(results)} results for {len(projects)} projects"
        )

    scan_summary = {"successful": 0, "failed": 0, "queued": 0}
    for project, result in zip(projects, results):
        if isinstance(result, BaseException):
            scan_summary["failed"] += 1
            LOGGER.error("Scan failed for %s: %s", project["id"], result)
            continue

        try:
            quests = flatten_quests(result)
            project_state = state["projects"].setdefault(project["id"], {})
            queued = detect_project_notifications(
                project,
                quests,
                project_state,
                state["pending_notifications"],
                now,
            )
        except Exception as exc:
            scan_summary["failed"] += 1
            LOGGER.exception("Could not process scan for %s: %s", project["id"], exc)
            continue

        scan_summary["successful"] += 1
        scan_summary["queued"] += len(queued)

    # Persist detections before attempting network delivery. A failed send can
    # therefore be retried on a later run without losing the detected event.
    save_state(state_path, state)
    if state_repo_path:
        commit_and_push_state(
            state_repo_path,
            state_file=Path(state_path).resolve().relative_to(
                Path(state_repo_path).resolve()
            ),
        )

    delivery_summary = await deliver_pending_notifications(
        state["pending_notifications"], token, chat_id, now=now, sender=sender
    )
    # Persist attempt counters, retry deadlines, and confirmed Telegram message IDs.
    save_state(state_path, state)
    if state_repo_path:
        commit_and_push_state(
            state_repo_path,
            state_file=Path(state_path).resolve().relative_to(
                Path(state_repo_path).resolve()
            ),
        )

    LOGGER.info(
        "Scan summary: %s; Telegram delivery: %s",
        scan_summary,
        delivery_summary,
    )
    return {"scans": scan_summary, "delivery": delivery_summary}


async def run_monitor_loop(
    token,
    chat_id,
    config_path=DEFAULT_CONFIG,
    state_path=DEFAULT_STATE,
    loop_seconds=270,
    interval_seconds=10,
    state_repo_path=None,
):
    """Run repeated scan cycles with one shared Chromium browser.

    This follows Tega's low-overhead pattern: keep Chromium alive, scan projects
    concurrently, and begin another cycle every ten seconds where possible.
    """
    if interval_seconds <= 0 or loop_seconds <= 0:
        raise ValueError("Loop and interval durations must be positive")

    projects = load_projects(config_path)
    started = time.monotonic()
    total_cycles = 0

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        try:
            while True:
                cycle_started = time.monotonic()

                async def scanner(_projects):
                    return await fetch_all_questboards_in_browser(
                        browser, _projects, concurrency=4
                    )

                await run_monitor(
                    token=token,
                    chat_id=chat_id,
                    config_path=config_path,
                    state_path=state_path,
                    scanner=scanner,
                    state_repo_path=state_repo_path,
                )
                total_cycles += 1

                elapsed_total = time.monotonic() - started
                if elapsed_total + interval_seconds > loop_seconds:
                    break

                elapsed_cycle = time.monotonic() - cycle_started
                await asyncio.sleep(max(0, interval_seconds - elapsed_cycle))
        finally:
            await browser.close()

    LOGGER.info("Monitor session completed after %s scan cycles", total_cycles)
    return total_cycles


async def main():
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(message)s",
    )
    await run_monitor_loop(
        token=os.getenv("TELEGRAM_BOT_TOKEN"),
        chat_id=os.getenv("TELEGRAM_CHAT_ID"),
        state_path=Path(os.getenv("STATE_PATH", str(DEFAULT_STATE))),
        state_repo_path=Path(os.getenv("STATE_REPO_PATH")) if os.getenv("STATE_REPO_PATH") else None,
        loop_seconds=int(os.getenv("LOOP_SECONDS", "270")),
        interval_seconds=int(os.getenv("SCAN_INTERVAL_SECONDS", "10")),
    )


if __name__ == "__main__":
    asyncio.run(main())

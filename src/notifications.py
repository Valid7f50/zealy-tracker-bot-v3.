"""Quest detection and Telegram notification message construction."""

import html
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

LAGOS = ZoneInfo("Africa/Lagos")
REMINDER_MINUTES = 11


def flatten_quests(categories):
    """Convert validated Zealy categories into a quest-ID keyed mapping."""
    quests = {}
    for category in categories:
        category_id = category["id"]
        category_title = category.get("title") or "Uncategorized"
        for raw in category["quests"]:
            quest_id = raw["id"]
            quests[quest_id] = {
                "id": quest_id,
                "name": raw.get("name") or "Untitled quest",
                "category_id": category_id,
                "category_title": category_title,
                "locked": bool(raw.get("locked", False)),
                "conditions": raw.get("conditions") or [],
                "condition_operator": str(raw.get("conditionOperator", "AND")).upper(),
                "rewards": raw.get("rewards") or [],
            }
    return quests


def parse_datetime(value):
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def timer_unlock_at(quest, now):
    """Return a future date-condition unlock time when its logic permits it."""
    conditions = quest.get("conditions", [])
    date_conditions = [
        item for item in conditions
        if isinstance(item, dict)
        and item.get("type") == "date"
        and not item.get("fulfilled", False)
    ]
    future_dates = [
        parsed for item in date_conditions
        if (parsed := parse_datetime(item.get("value"))) and parsed > now
    ]
    if not future_dates:
        return None

    non_date = [
        item for item in conditions
        if not isinstance(item, dict) or item.get("type") != "date"
    ]
    operator = quest.get("condition_operator", "AND")
    if operator == "AND":
        if any(not item.get("fulfilled", False) for item in non_date):
            return None
        return max(future_dates)
    if operator == "OR":
        return min(future_dates)
    return None


def reward_label(quest):
    rewards = quest.get("rewards", [])
    return ", ".join(
        f'{reward.get("value", 0)} XP'
        for reward in rewards
        if isinstance(reward, dict) and reward.get("type") == "xp"
    )


def quest_link(project, quest):
    return (
        f'https://zealy.io/cw/{project["id"]}/questboard/'
        f'{quest["category_id"]}/{quest["id"]}'
    )


def detected_at_label(now):
    return now.astimezone(LAGOS).strftime("%d %b %Y, %I:%M:%S %p WAT")


def build_message(kind, project, quest, detected_at):
    """Build HTML Telegram text with the project name as the first banner text."""
    project_name = html.escape(project["name"])
    quest_name = html.escape(quest["name"])
    category = html.escape(quest["category_title"])
    link = html.escape(quest_link(project, quest), quote=True)
    reward = reward_label(quest)
    reward_line = f"\n<b>Reward:</b> {html.escape(reward)}" if reward else ""

    headings = {
        "new": f"<b>{project_name} | 🆕 New quest</b>",
        "reminder": f"<b>{project_name} | ⏳ Task unlocking soon</b>",
        "unlocked": f"<b>{project_name} | 🔓 Quest available</b>",
    }
    if kind not in headings:
        raise ValueError(f"Unknown notification kind: {kind}")

    return (
        f'{headings[kind]}\n'
        f'<b>Quest:</b> {quest_name}\n'
        f'<b>Category:</b> {category}'
        f'{reward_line}\n'
        f'<b>Detected:</b> {html.escape(detected_at_label(detected_at))}\n'
        f'<a href="{link}">Open exact quest</a>'
    )


def enqueue_notification(pending, key, kind, project, quest, detected_at):
    """Add a notification once; queued items remain available for delivery retries."""
    if key in pending:
        return False
    pending[key] = {
        "key": key,
        "kind": kind,
        "project_id": project["id"],
        "quest_id": quest["id"],
        "message": build_message(kind, project, quest, detected_at),
        "detected_at": detected_at.isoformat(),
        "attempts": 0,
        "next_attempt_at": detected_at.isoformat(),
        "status": "pending",
    }
    return True


def detect_project_notifications(project, current_quests, project_state,
                                 pending_notifications, now,
                                 reminder_minutes=REMINDER_MINUTES):
    """Update one successfully scanned project and enqueue newly detected events.

    The first successful scan is a quiet baseline. This function must only be
    called after the questboard has passed completeness validation.
    """
    was_initialized = project_state.get("initialized", False)
    old_quests = project_state.get("quests", {})
    next_quests = {}
    enqueued = []

    for quest_id, quest in current_quests.items():
        previous = old_quests.get(quest_id)
        record = dict(previous or {})
        was_locked = previous.get("locked", quest["locked"]) if previous else quest["locked"]

        if previous is None:
            if was_initialized:
                key = f'{project["id"]}:{quest_id}:new'
                if enqueue_notification(
                    pending_notifications, key, "new", project, quest, now
                ):
                    enqueued.append(key)
            record.setdefault("timer_reminded", False)
            record.setdefault("unlock_notified", False)

        unlock_at = timer_unlock_at(quest, now) if quest["locked"] else None
        if (
            unlock_at
            and not record.get("timer_reminded", False)
            and now >= unlock_at - timedelta(minutes=reminder_minutes)
            and now < unlock_at
        ):
            key = f'{project["id"]}:{quest_id}:reminder:{unlock_at.isoformat()}'
            if enqueue_notification(
                pending_notifications, key, "reminder", project, quest, now
            ):
                enqueued.append(key)
                record["timer_reminder_key"] = key

        if previous and was_locked and not quest["locked"]:
            reminder_key = record.get("timer_reminder_key")
            reminder = pending_notifications.get(reminder_key, {}) if reminder_key else {}
            if reminder.get("status") != "sent" and not record.get("unlock_notified", False):
                key = f'{project["id"]}:{quest_id}:unlocked'
                if enqueue_notification(
                    pending_notifications, key, "unlocked", project, quest, now
                ):
                    enqueued.append(key)
            record["unlock_notified"] = True

        record.update({
            "name": quest["name"],
            "category_id": quest["category_id"],
            "category_title": quest["category_title"],
            "locked": quest["locked"],
        })
        next_quests[quest_id] = record

    project_state["initialized"] = True
    project_state["quests"] = next_quests
    project_state["last_successful_scan"] = now.isoformat()
    return enqueued

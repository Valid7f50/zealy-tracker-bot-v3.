# Zealy Tracker Bot V3

A GitHub Actions-based Zealy quest monitor with Telegram notifications.

## Goals

- Detect quests by unique Zealy quest ID, not title.
- Track newly added quests, locked quests, timer reminders, and unlocks.
- Retry failed Telegram deliveries instead of silently losing notifications.
- Persist monitoring state safely and reject incomplete or invalid scan results.
- Put the project name first in every Telegram notification.
- Include the detection timestamp in the Africa/Lagos time zone.

## Planned monitoring flow

1. GitHub Actions starts the monitor on a five-minute schedule or manual dispatch.
2. The monitor fetches each configured Zealy questboard.
3. It validates the response before changing tracked state.
4. It compares quest IDs and evaluates locked-task conditions.
5. It queues notifications and retries failed Telegram deliveries.
6. It safely saves the updated state.

## Configuration

Project URLs and Telegram credentials will be supplied through configuration and GitHub Actions secrets. No credentials should be committed to this repository.

## Reliability principles

- A failed or incomplete scan must not be treated as an empty questboard.
- Invalid state must not silently reset to an empty state.
- Notification delivery failures must remain retryable.
- State writes should be atomic where the runtime supports it.
- A project removed from configuration should not cause unrelated project state to be lost.

## Status

Initial repository setup. Implementation and tests have not yet been added.

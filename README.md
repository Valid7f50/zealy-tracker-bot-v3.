# Zealy Tracker Bot V3

A Python and Playwright Zealy quest monitor with Telegram notifications, designed to run through GitHub Actions. Its scan loop follows Tega's pattern: one Chromium browser stays open for a 270-second session, scans run concurrently every 10 seconds, and state is synchronized between cycles.

## Implemented behavior

- Tracks quests by unique Zealy quest ID.
- Uses the first successful scan of each project as a quiet baseline.
- Detects newly added quests, locked-to-unlocked transitions, and date-based unlock reminders.
- Validates category and quest data, including explicit per-category quest totals, before accepting a scan.
- Keeps a failed project's previous state while processing other successful projects.
- Queues notifications before attempting delivery.
- Retries failed Telegram sends with exponential backoff and Telegram's `retry_after` when supplied.
- Saves state through atomic file replacement and refuses to silently reset corrupt or incompatible state.
- Starts every notification with the project name and includes the detection time in Africa/Lagos time (WAT), down to seconds.

## Repository layout

- `config/projects.json`: enabled Zealy projects.
- `data/state.json`: local state file used by the monitor.
- `src/zealy.py`: Playwright questboard retrieval and completeness validation.
- `src/notifications.py`: quest change detection and message construction.
- `src/telegram_delivery.py`: Telegram API delivery and retry handling.
- `src/state.py`: validated atomic state persistence.
- `src/monitor.py`: scan and delivery orchestration.
- `tests/`: unit and integration tests.

## Local run

Python 3.12 is recommended.

```bash
python -m pip install -r requirements.txt
playwright install chromium
```

Set the Telegram credentials as environment variables. Do not put credentials in source files or commit them.

```bash
export TELEGRAM_BOT_TOKEN="your-bot-token"
export TELEGRAM_CHAT_ID="your-chat-id"
python -m src.monitor
```

On Windows PowerShell, use `$env:TELEGRAM_BOT_TOKEN` and `$env:TELEGRAM_CHAT_ID` to set the environment variables for the current terminal.

## GitHub Actions deployment

The unit-test workflow runs on pushes and pull requests. The scheduled monitor workflow uses a separate private state repository. Configure the following GitHub Actions secrets in the V3 code repository:
- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_CHAT_ID`
- `STATE_REPO_TOKEN`: a fine-grained personal access token with Contents read/write access to the private V3 state repository.

Create the private state repository with a `state.json` file at its root. The monitor workflow checks it out into `state_store/`; V3 never commits runtime state into this public code repository.

GitHub-hosted runners are temporary. A local state file alone does not preserve monitoring history between separate Actions runs. The production workflow must restore and save state in a persistent repository or another durable store.

## Reliability notes

- An HTTP error, invalid payload, missing total count, or partial questboard must not be interpreted as an empty board.
- A failed project scan does not overwrite that project's previous state.
- A notification is marked sent only after Telegram confirms it with a message ID.
- Delivery is retryable, but an ambiguous network timeout can still result in a duplicate if Telegram accepted the message and its response was lost. Telegram's send API does not provide an idempotency key.
- The monitor requires `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, and the private state repository token in GitHub Actions.

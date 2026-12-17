"""Zealy questboard retrieval and response validation."""

import asyncio

from playwright.async_api import async_playwright


class QuestboardFetchError(RuntimeError):
    """Raised when a questboard cannot be fetched or safely validated."""


def validate_categories(categories, slug):
    """Validate the API payload and reject partial or ambiguous questboards."""
    if not isinstance(categories, list):
        raise QuestboardFetchError(
            f"Questboard response for {slug} was not a category list"
        )

    # Zealy can return an empty list for a community with no quests yet.
    # Treat it as a valid empty baseline so later quests can be detected.
    if not categories:
        return []

    received_total = 0
    declared_total = 0
    seen_quest_ids = set()

    for category_index, category in enumerate(categories):
        if not isinstance(category, dict):
            raise QuestboardFetchError(
                f"Category {category_index} for {slug} was not an object"
            )

        category_id = category.get("id")
        if not isinstance(category_id, str) or not category_id.strip():
            raise QuestboardFetchError(
                f"Category {category_index} for {slug} has no valid ID"
            )

        quests = category.get("quests")
        if not isinstance(quests, list):
            raise QuestboardFetchError(
                f"Category {category_id} for {slug} has no valid quests list"
            )

        total = category.get("totalQuestCount")
        if isinstance(total, bool) or not isinstance(total, int) or total < 0:
            raise QuestboardFetchError(
                f"Category {category_id} for {slug} has an invalid totalQuestCount"
            )

        received_total += len(quests)
        declared_total += total

        for quest_index, quest in enumerate(quests):
            if not isinstance(quest, dict):
                raise QuestboardFetchError(
                    f"Quest {quest_index} in category {category_id} is not an object"
                )

            quest_id = quest.get("id")
            if not isinstance(quest_id, str) or not quest_id.strip():
                raise QuestboardFetchError(
                    f"Quest {quest_index} in category {category_id} has no valid ID"
                )

            if quest_id in seen_quest_ids:
                raise QuestboardFetchError(
                    f"Duplicate quest ID {quest_id} found in questboard {slug}"
                )
            seen_quest_ids.add(quest_id)

    if received_total != declared_total:
        raise QuestboardFetchError(
            f"Incomplete questboard for {slug}: received "
            f"{received_total} of {declared_total} quests"
        )

    return categories


async def fetch_questboard(browser, project, semaphore):
    """Fetch and validate one project's questboard using a shared browser."""
    slug = project["id"]
    expected_path = f"/communities/{slug}/questboard/v2"

    def is_questboard_response(response):
        return (
            expected_path in response.url
            and "api-v1.zealy.io" in response.url
            and response.status == 200
        )

    async with semaphore:
        page = await browser.new_page()
        try:
            try:
                async with page.expect_response(
                    is_questboard_response, timeout=30_000
                ) as response_info:
                    page_response = await page.goto(
                        project["url"],
                        wait_until="domcontentloaded",
                        timeout=60_000,
                    )
                    if page_response is None or page_response.status >= 400:
                        status = page_response.status if page_response else "no response"
                        raise QuestboardFetchError(
                            f"Questboard page for {slug} returned HTTP {status}"
                        )

                api_response = await response_info.value
            except QuestboardFetchError:
                raise
            except Exception as exc:
                raise QuestboardFetchError(
                    f"Could not capture Zealy questboard API response for {slug}: {exc}"
                ) from exc

            try:
                categories = await api_response.json()
            except Exception as exc:
                raise QuestboardFetchError(
                    f"Zealy returned invalid JSON for {slug}: {exc}"
                ) from exc

            return validate_categories(categories, slug)
        finally:
            await page.close()


async def fetch_all_questboards_in_browser(browser, projects, concurrency=4):
    """Scan configured projects concurrently using an already-running browser."""
    semaphore = asyncio.Semaphore(concurrency)
    return await asyncio.gather(
        *(
            fetch_questboard(browser, project, semaphore)
            for project in projects
        ),
        return_exceptions=True,
    )


async def fetch_all_questboards(projects, concurrency=4):
    """One-shot scanner retained for tests and standalone use."""
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        try:
            return await fetch_all_questboards_in_browser(
                browser, projects, concurrency=concurrency
            )
        finally:
            await browser.close()

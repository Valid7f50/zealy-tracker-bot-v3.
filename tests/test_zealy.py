import unittest

from src.zealy import QuestboardFetchError, validate_categories


class ValidateCategoriesTests(unittest.TestCase):
    def setUp(self):
        self.valid_categories = [
            {
                "id": "category-1",
                "title": "General",
                "totalQuestCount": 2,
                "quests": [
                    {"id": "quest-1", "name": "First"},
                    {"id": "quest-2", "name": "Second"},
                ],
            }
        ]

    def test_accepts_complete_questboard(self):
        result = validate_categories(self.valid_categories, "sample")
        self.assertEqual(result, self.valid_categories)

    def test_rejects_non_list_response(self):
        with self.assertRaises(QuestboardFetchError):
            validate_categories({}, "sample")

    def test_rejects_empty_categories_response(self):
        with self.assertRaises(QuestboardFetchError):
            validate_categories([], "sample")

    def test_rejects_incomplete_category(self):
        categories = [
            {
                "id": "category-1",
                "totalQuestCount": 3,
                "quests": [{"id": "quest-1"}],
            }
        ]
        with self.assertRaisesRegex(QuestboardFetchError, "received 1 of 3"):
            validate_categories(categories, "sample")

    def test_rejects_missing_category_id(self):
        categories = [{"quests": [{"id": "quest-1"}]}]
        with self.assertRaises(QuestboardFetchError):
            validate_categories(categories, "sample")

    def test_rejects_missing_quest_id(self):
        categories = [
            {
                "id": "category-1",
                "quests": [{"name": "No ID"}],
            }
        ]
        with self.assertRaises(QuestboardFetchError):
            validate_categories(categories, "sample")

    def test_rejects_duplicate_quest_ids(self):
        categories = [
            {
                "id": "category-1",
                "totalQuestCount": 1,
                "quests": [{"id": "same-id"}],
            },
            {
                "id": "category-2",
                "totalQuestCount": 1,
                "quests": [{"id": "same-id"}],
            },
        ]
        with self.assertRaisesRegex(QuestboardFetchError, "Duplicate quest ID"):
            validate_categories(categories, "sample")


    def test_rejects_missing_total_count(self):
        categories = [{
            "id": "category-1",
            "quests": [{"id": "quest-1"}],
        }]
        with self.assertRaisesRegex(QuestboardFetchError, "invalid totalQuestCount"):
            validate_categories(categories, "sample")

    def test_rejects_invalid_total_count(self):
        categories = [
            {
                "id": "category-1",
                "totalQuestCount": "two",
                "quests": [{"id": "quest-1"}],
            }
        ]
        with self.assertRaises(QuestboardFetchError):
            validate_categories(categories, "sample")


if __name__ == "__main__":
    unittest.main()

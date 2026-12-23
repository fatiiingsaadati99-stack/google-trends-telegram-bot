import unittest

import football_bot


class FootballPublisherProfileTests(unittest.TestCase):
    def test_searches_are_persian_and_football_specific(self):
        self.assertGreaterEqual(len(football_bot.SEARCHES), 7)
        for name, query, language, region, edition in football_bot.SEARCHES:
            self.assertIn("Football Sports", name)
            self.assertEqual(language, "fa")
            self.assertIn("فوتبال", query)
            self.assertIn("when:1d", query)

    def test_football_publisher_uses_separate_state_file(self):
        self.assertEqual(football_bot.FOOTBALL_STATE_PATH.name, "football_published.json")

    def test_football_publisher_has_its_own_channel_signature(self):
        self.assertEqual(
            football_bot.FOOTBALL_CHANNEL_FOOTER,
            "دنیای فوتبال | @donyay_e_football",
        )
        self.assertEqual(football_bot.FOOTBALL_CHANNEL_ID, "@donyay_e_football")

    def test_football_selection_does_not_apply_general_iran_mix(self):
        article = {"title": "فینال فوتبال اروپا", "date": None}
        ranked = [(9, article)]
        self.assertEqual(
            football_bot.select_football_articles(ranked, [], None),
            ranked,
        )

    def test_non_football_story_is_rejected(self):
        story = {"title": "قیمت دلار در بازار افزایش یافت", "description": ""}
        self.assertFalse(football_bot.is_football_story(story))

    def test_football_transfer_story_is_accepted(self):
        story = {"title": "انتقال مهاجم به رئال مادرید نهایی شد", "description": ""}
        self.assertTrue(football_bot.is_football_story(story))


if __name__ == "__main__":
    unittest.main()

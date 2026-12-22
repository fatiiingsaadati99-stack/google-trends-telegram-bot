import unittest

import football_bot


class FootballPublisherProfileTests(unittest.TestCase):
    def test_searches_are_persian_and_football_specific(self):
        self.assertGreaterEqual(len(football_bot.SEARCHES), 7)
        for name, query, language, region, edition in football_bot.SEARCHES:
            self.assertIn("Football Sports", name)
            self.assertEqual(language, "fa")
            self.assertIn("فوتبال", query)
            self.assertIn("when:24h", query)

    def test_football_publisher_uses_separate_state_file(self):
        self.assertEqual(football_bot.FOOTBALL_STATE_PATH.name, "football_published.json")

    def test_football_publisher_has_its_own_channel_signature(self):
        self.assertEqual(
            football_bot.FOOTBALL_CHANNEL_FOOTER,
            "دنیای فوتبال | @donyaye_e_football",
        )
        self.assertEqual(football_bot.FOOTBALL_CHANNEL_ID, "@donyaye_e_football")

    def test_football_selection_does_not_apply_general_iran_mix(self):
        article = {"title": "فینال فوتبال اروپا", "date": None}
        ranked = [(9, article)]
        self.assertEqual(
            football_bot.select_football_articles(ranked, [], 1),
            ranked,
        )


if __name__ == "__main__":
    unittest.main()

import unittest

import livelihood_bot


class LivelihoodPublisherTests(unittest.TestCase):
    def test_channel_identity_and_separate_state(self):
        self.assertEqual(livelihood_bot.CHANNEL_ID, "@akhbar_e_maishat")
        self.assertEqual(livelihood_bot.CHANNEL_FOOTER, "اخبار معیشت | @akhbar_e_maishat")
        self.assertEqual(livelihood_bot.STATE_PATH.name, "livelihood_published.json")

    def test_searches_are_persian_and_livelihood_focused(self):
        self.assertGreaterEqual(len(livelihood_bot.SEARCHES), 8)
        for name, query, language, region, edition in livelihood_bot.SEARCHES:
            self.assertEqual(language, "fa")
            self.assertTrue(query)

    def test_accepts_household_economy_topics(self):
        examples = [
            {"title": "جزئیات ثبت نام وام ودیعه مسکن اعلام شد", "description": ""},
            {"title": "قیمت برنج در بازار افزایش یافت", "description": ""},
            {"title": "زمان واریز یارانه نقدی اعلام شد", "description": ""},
            {"title": "حقوق بازنشستگان چه زمانی پرداخت می‌شود؟", "description": ""},
        ]
        for story in examples:
            self.assertTrue(livelihood_bot.is_livelihood_story(story))
            self.assertGreater(livelihood_bot.livelihood_score(story), 0)

    def test_topic_score_filter_is_disabled(self):
        unrelated = {"title": "فینال فوتبال اروپا", "description": ""}
        self.assertGreater(livelihood_bot.livelihood_score(unrelated), 0)

    def test_selection_publishes_entire_batch_without_cap(self):
        first = (10, {"title": "قیمت مرغ در بازار اعلام شد", "description": ""})
        second = (10, {"title": "فینال فوتبال اروپا", "description": ""})
        batch = [first, second]
        self.assertEqual(
            livelihood_bot.select_livelihood_articles(batch, [], 1),
            batch,
        )


if __name__ == "__main__":
    unittest.main()

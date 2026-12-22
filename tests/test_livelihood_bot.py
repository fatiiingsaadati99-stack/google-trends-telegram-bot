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
            self.assertIn("when:24h", query)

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

    def test_rejects_unrelated_topics(self):
        examples = [
            {"title": "نتیجه دیدار استقلال و پرسپولیس", "description": ""},
            {"title": "انتخابات ریاست جمهوری در کشور دیگری برگزار شد", "description": ""},
            {"title": "بازیگر مشهور در جشنواره فیلم حاضر شد", "description": ""},
        ]
        for story in examples:
            self.assertFalse(livelihood_bot.is_livelihood_story(story))
            self.assertLess(livelihood_bot.livelihood_score(story), 0)

    def test_selection_does_not_fill_with_unrelated_news(self):
        related = {"title": "قیمت مرغ در بازار اعلام شد", "description": ""}
        unrelated = {"title": "فینال فوتبال اروپا", "description": ""}
        ranked = [(9, related), (-100, unrelated)]
        self.assertEqual(
            livelihood_bot.select_livelihood_articles(ranked, [], 1),
            [ranked[0]],
        )


if __name__ == "__main__":
    unittest.main()

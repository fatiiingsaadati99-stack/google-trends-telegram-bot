import unittest

import bot


def article(title, group="World Major News", description=""):
    return {
        "title": title,
        "description": description,
        "group": group,
        "url": "https://example.com/story",
        "publisher": "Example News",
        "date": None,
        "image": None,
    }


class IranMixTests(unittest.TestCase):
    def test_livelihood_story_is_selected_before_world_news(self):
        history = [{"iran": False, "livelihood": False} for _ in range(5)]
        livelihood = article("قیمت برنج در ایران افزایش یافت", "Iran Economy")
        world = article("Major earthquake hits distant country")
        selected = bot.select_balanced_articles(
            [(10, world), (9, livelihood)], history, 2
        )
        self.assertEqual([item[1]["title"] for item in selected], [livelihood["title"]])

    def test_general_iran_story_is_fallback_when_livelihood_is_missing(self):
        history = [{"iran": False, "livelihood": False} for _ in range(5)]
        iran_general = article("Iran parliament discusses a new national law", "Iran Politics")
        world = article("Major earthquake hits distant country")
        selected = bot.select_balanced_articles(
            [(10, world), (9, iran_general)], history, 2
        )
        self.assertEqual([item[1]["title"] for item in selected], [iran_general["title"]])

    def test_world_news_stays_blocked_if_no_iran_story_exists(self):
        history = [{"iran": False, "livelihood": False} for _ in range(5)]
        world = article("Major earthquake hits distant country")
        selected = bot.select_balanced_articles([(10, world)], history, 2)
        self.assertEqual(selected, [])

    def test_world_news_is_allowed_when_rolling_targets_are_met(self):
        history = (
            [{"iran": False, "livelihood": False} for _ in range(4)]
            + [{"iran": True, "livelihood": True} for _ in range(8)]
            + [{"iran": True, "livelihood": False} for _ in range(8)]
        )
        world = article("Major earthquake hits distant country")
        selected = bot.select_balanced_articles([(10, world)], history, 1)
        self.assertEqual(len(selected), 1)
        self.assertEqual(selected[0][1]["title"], world["title"])

    def test_world_news_is_blocked_if_it_would_break_the_rolling_mix(self):
        history = (
            [{"iran": True, "livelihood": True} for _ in range(8)]
            + [{"iran": True, "livelihood": False} for _ in range(8)]
            + [{"iran": False, "livelihood": False} for _ in range(4)]
        )
        world = article("Major earthquake hits distant country")
        selected = bot.select_balanced_articles([(10, world)], history, 1)
        self.assertEqual(selected, [])


class IranCategoryTests(unittest.TestCase):
    def test_iran_general_feed_is_not_labeled_as_world_news(self):
        story = article("گزارش مهم از ایران", "Iran General")
        self.assertEqual(bot.category_for(story), "اخبار ایران")


class HashtagTests(unittest.TestCase):
    def test_tennis_does_not_get_football_hashtag(self):
        tags = bot.hashtags_for(article("Tennis champion wins final"), "ورزش و فرهنگ")
        self.assertIn("#تنیس", tags)
        self.assertNotIn("#فوتبال", tags)

    def test_cinema_does_not_get_football_hashtag(self):
        tags = bot.hashtags_for(article("New film wins international award"), "ورزش و فرهنگ")
        self.assertIn("#سینما", tags)
        self.assertNotIn("#فوتبال", tags)

    def test_iranian_food_prices_get_relevant_tags(self):
        story = article("Rice prices rise in Iran", "Iran Economy")
        tags = bot.hashtags_for(story, "اقتصاد و بازار")
        self.assertIn("#قیمت_مواد_غذایی", tags)
        self.assertIn("#ایران", tags)
        self.assertNotIn("#فوتبال", tags)

    def test_lebanon_war_story_gets_location_specific_tag(self):
        story = article("Israeli strike reported in Lebanon")
        tags = bot.hashtags_for(story, "جنگ و امنیت")
        self.assertIn("#جنگ_و_درگیری", tags)
        self.assertIn("#لبنان", tags)
        self.assertNotIn("#ایران", tags)

    def test_worker_benefit_gets_worker_related_tag(self):
        story = article("بن کارگری و حق مسکن کارگران افزایش یافت", "Iran Work and Society")
        tags = bot.hashtags_for(story, "حمایت‌های دولتی و معیشت")
        self.assertIn("#حقوق_کارگران", tags)
        self.assertIn("#ایران", tags)


    def test_known_iranian_publisher_is_trusted(self):
        story = article("Iranian household prices update")
        story["publisher"] = "Tehran Times"
        story["url"] = "https://news.google.com/rss/articles/example"
        self.assertTrue(bot.trusted_url(story["url"], story["publisher"]))

class MatchingTests(unittest.TestCase):
    def test_matching_uses_whole_terms(self):
        self.assertFalse(bot.contains_term("industrial production rises", "rial"))
        self.assertFalse(bot.contains_term("a golden award", "gold"))
        self.assertTrue(bot.contains_term("Iranian food prices rise", "food prices"))


class EditorialFormatTests(unittest.TestCase):
    def test_caption_has_editorial_kicker_and_bold_headline(self):
        story = article("قیمت برنج در ایران افزایش یافت", "Iran Economy")
        caption = bot.make_caption(
            "قیمت برنج افزایش یافت",
            "قیمت برنج در بازار افزایش پیدا کرده است.",
            story,
            9,
        )
        self.assertIn("🇮🇷 معیشت و اقتصاد</b>", caption)
        self.assertIn("<b>قیمت برنج افزایش یافت</b>", caption)
        self.assertIn("قیمت برنج در بازار افزایش پیدا کرده است.", caption)

    def test_caption_separates_only_an_existing_direct_quote(self):
        story = article("اظهارنظر مقام ایرانی", "Iran Politics")
        caption = bot.make_caption(
            "اظهارنظر مقام ایرانی",
            "او گفت: «این یک نقل قول دقیق و قابل استناد است» و توضیح داد.",
            story,
            9,
        )
        self.assertIn("<blockquote>", caption)
        self.assertIn("این یک نقل قول دقیق و قابل استناد است", caption)


if __name__ == "__main__":
    unittest.main()

import unittest
from unittest import mock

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


class TemporaryReviewModeTests(unittest.TestCase):
    def test_temporary_mode_allows_world_and_non_economic_topics(self):
        world = article("یک رویداد فرهنگی مهم در جهان", "World Society and Culture")
        sport = article("قهرمانی تیم در مسابقات جهانی", "World Sports and Culture")
        iran = article("قیمت برنج در ایران افزایش یافت", "Iran Economy")
        selected = bot.select_articles_for_run(
            [(12, world), (11, sport), (10, iran)],
            [{"iran": False, "livelihood": False} for _ in range(20)],
            3,
        )
        self.assertEqual(
            [item[1]["title"] for item in selected],
            [iran["title"], world["title"], sport["title"]],
        )

    def test_temporary_review_selects_distinct_topics_before_repeating(self):
        stories = [
            article("اظهارنظر وزیر درباره سیاست خارجی", "Iran Politics"),
            article("تیم ملی فوتبال به فینال رسید", "Iran Sports"),
            article("کشف علمی تازه در حوزه فضا", "World Science and Technology"),
            article("آلودگی هوای شهرها افزایش یافت", "World Environment and Society"),
            article("جشنواره سینمایی بین المللی آغاز شد", "World Arts and Entertainment"),
        ]
        selected = bot.select_articles_for_run(
            [(20 - i, story) for i, story in enumerate(stories)],
            [],
            4,
        )
        categories = [bot.category_for(item[1]) for item in selected]
        self.assertEqual(len(categories), len(set(categories)))
        self.assertIn("ورزش", categories)
        self.assertIn("علم و فضا", categories)
        self.assertIn("محیط زیست و طبیعت", categories)

    def test_livelihood_stories_get_priority_without_blocking_world_news(self):
        livelihood = article("ثبت نام وام ودیعه مسکن آغاز شد", "Iran Benefits")
        world = article("یک رویداد مهم در جهان", "World Major News")
        iran_general = article("یک خبر اجتماعی مهم در ایران", "Iran General")
        selected = bot.select_articles_for_run(
            [(12, world), (11, iran_general), (10, livelihood)], [], 3
        )
        self.assertEqual(selected[0][1]["title"], livelihood["title"])
        self.assertEqual(len(selected), 3)
        self.assertIn(world, [item[1] for item in selected])

    def test_unattributed_editorial_headlines_are_rejected_on_both_sides(self):
        pro = article("یادمان شهدای لامرد، روایتگر جنایت آمریکا و مقاومت ملت ایران است", "Iran Politics")
        anti = article("فروپاشی رژیم ایران نزدیک است", "Iran Politics")
        attributed = article("مقدم‌فر: دشمن به دنبال این بود که رهبر انتخاب نشود", "Iran Politics")
        self.assertTrue(bot.is_unattributed_editorial_headline(pro))
        self.assertTrue(bot.is_unattributed_editorial_headline(anti))
        self.assertFalse(bot.is_unattributed_editorial_headline(attributed))
        self.assertLess(bot.score(pro), 0)
        self.assertLess(bot.score(anti), 0)

    def test_persian_reporting_pool_includes_multiple_editorial_sources(self):
        publishers = {publisher for publisher, _, _ in bot.FEEDS}
        self.assertIn("Radio Farda", publishers)
        self.assertIn("VOA Persian", publishers)
        self.assertIn("Iran International", publishers)
        self.assertGreaterEqual(len(publishers), 10)

    def test_generic_colon_does_not_bypass_editorial_headline_filter(self):
        generic = article("گزارش: فروپاشی رژیم ایران نزدیک است", "Iran Politics")
        attributed = article("مقدم‌فر: دشمن به دنبال این بود که رهبر انتخاب نشود", "Iran Politics")
        self.assertTrue(bot.is_unattributed_editorial_headline(generic))
        self.assertFalse(bot.is_unattributed_editorial_headline(attributed))

    def test_recent_publisher_frequency_breaks_close_ranking_ties(self):
        frequently_used = article("گزارش اقتصادی تازه در ایران", "Iran Economy")
        frequently_used["publisher"] = "IRNA"
        less_used = article("گزارش اقتصادی دیگری در ایران", "Iran Economy")
        less_used["publisher"] = "BBC Persian"
        history = [{"publisher": "IRNA", "iran": True, "livelihood": False}] * 4
        selected = bot.select_articles_for_run(
            [(10, frequently_used), (9, less_used)], history, 1
        )
        self.assertEqual(selected[0][1]["publisher"], "BBC Persian")

    def test_livelihood_priority_uses_rolling_mix_not_every_single_post(self):
        livelihood = article("ثبت نام وام مسکن آغاز شد", "Iran Benefits")
        iran_general = article("یک خبر اجتماعی مهم در ایران", "Iran General")
        first = bot.select_articles_for_run(
            [(10, livelihood), (9, iran_general)], [], 1
        )
        self.assertEqual(first[0][1]["title"], livelihood["title"])
        history = [{"iran": True, "livelihood": True, "publisher": "Example News"}]
        second = bot.select_articles_for_run(
            [(10, livelihood), (9, iran_general)], history, 1
        )
        self.assertEqual(second[0][1]["title"], iran_general["title"])

    def test_publisher_caps_each_five_minute_run_to_one_post(self):
        items = [(10, article(f"خبر آزمایشی شماره {i}")) for i in range(8)]
        limit = min(len(items), bot.MAX_POSTS_PER_RUN)
        selected = bot.select_articles_for_run(items, [], limit)
        self.assertEqual(len(selected), 1)
        self.assertEqual(bot.MAX_POSTS_PER_RUN, 1)


class IranCategoryTests(unittest.TestCase):
    def test_food_price_news_is_livelihood_and_futsal_is_sports(self):
        onion_prices = article("کاهش قیمت پیاز در مشهد", "Iran Economy")
        futsal = article("پیروزی فولاد هرمزگان در لیگ برتر فوتسال", "Iran Sports")
        self.assertTrue(bot.is_livelihood_article(onion_prices))
        self.assertEqual(bot.category_for(futsal), "ورزش")

    def test_headline_category_is_not_overridden_by_description_mentions(self):
        story = article(
            "قهرمانی در مسابقات تنیس جهانی",
            description="این خبر در حالی منتشر شده که دولت درباره اقتصاد نیز جلسه داشت.",
        )
        self.assertEqual(bot.category_for(story), "ورزش")

    def test_iran_general_feed_is_not_labeled_as_world_news(self):
        story = article("گزارش مهم از ایران", "Iran General")
        self.assertEqual(bot.category_for(story), "اخبار ایران")


class HashtagTests(unittest.TestCase):
    def test_hashtags_are_disabled_for_every_topic(self):
        stories = [
            article("قیمت دلار افزایش یافت", "Iran Economy"),
            article("تیم فوتبال به فینال رسید", "Iran Sports"),
            article("درگیری تازه در لبنان", "World Security"),
            article("کشف علمی تازه در حوزه فضا", "World Science"),
        ]
        for story in stories:
            self.assertEqual(bot.hashtags_for(story, "هر دسته‌ای"), "")


class DuplicatePreventionTests(unittest.TestCase):
    def test_same_story_is_blocked_when_headline_is_reworded(self):
        history = [{"title": "قیمت دلار در بازار تهران افزایش یافت", "at": "2026-12-20T10:00:00+00:00"}]
        self.assertTrue(bot.same_story("افزایش قیمت دلار در بازار تهران", history))

    def test_same_source_url_is_blocked_even_if_headline_changes(self):
        history = [{"title": "عنوان قبلی", "url_key": bot.article_url_key("https://news.example/story?id=1"), "at": "2026-12-20T10:00:00+00:00"}]
        self.assertTrue(bot.same_story("عنوان کاملاً متفاوت", history, "https://news.example/story?id=1&utm_source=rss"))

    def test_unrelated_story_is_not_blocked(self):
        history = [{"title": "قیمت دلار در بازار تهران افزایش یافت", "at": "2026-12-20T10:00:00+00:00"}]
        self.assertFalse(bot.same_story("تیم ملی والیبال به فینال رسید", history))

    def test_image_url_tracking_parameters_do_not_bypass_duplicate_check(self):
        first = bot.image_key("https://cdn.example.com/news/photo.jpg?width=800&utm_source=rss")
        second = bot.image_key("https://cdn.example.com/news/photo.jpg?width=1200&ref=feed")
        self.assertEqual(first, second)

    def test_different_image_files_have_different_keys(self):
        first = bot.image_key("https://cdn.example.com/news/photo-one.jpg")
        second = bot.image_key("https://cdn.example.com/news/photo-two.jpg")
        self.assertNotEqual(first, second)


class MatchingTests(unittest.TestCase):
    def test_matching_uses_whole_terms(self):
        self.assertFalse(bot.contains_term("industrial production rises", "rial"))
        self.assertFalse(bot.contains_term("a golden award", "gold"))
        self.assertTrue(bot.contains_term("Iranian food prices rise", "food prices"))


class EditorialFormatTests(unittest.TestCase):
    def test_caption_starts_with_headline_without_category_kicker(self):
        story = article("قیمت برنج در ایران افزایش یافت", "Iran Economy")
        caption = bot.make_caption(
            "قیمت برنج افزایش یافت",
            "قیمت برنج در بازار افزایش پیدا کرده است.",
            story,
            9,
        )
        self.assertTrue(caption.startswith("<b>قیمت برنج افزایش یافت</b>"))
        self.assertNotIn("معیشت و اقتصاد", caption)
        self.assertNotIn("خبر فوری", caption)
        self.assertIn("قیمت برنج در بازار افزایش پیدا کرده است.", caption)

    def test_caption_keeps_headline_body_under_photo_limit_without_hashtags(self):
        story = article("گزارش تازه درباره قیمت مواد غذایی", "Iran Economy")
        caption = bot.make_caption(
            "گزارش تازه درباره قیمت مواد غذایی",
            ("قیمت کالاهای اساسی در بازار تغییر کرده است. " * 80),
            story,
            9,
        )
        self.assertLessEqual(len(caption), 950)
        self.assertIn("<b>گزارش تازه درباره قیمت مواد غذایی</b>", caption)
        self.assertIn("نبض ترند | @TrendPulseFarsi", caption)

    def test_video_and_complete_caption_are_sent_in_one_request(self):
        caption = "<b>تیتر خبر</b>\\n\\nمتن توضیحی خبر"
        response = mock.Mock()
        response.ok = True
        response.json.return_value = {"ok": True}
        with mock.patch.object(bot.SESSION, "post", return_value=response) as post:
            self.assertTrue(bot.telegram_send(
                "token", "@channel", caption,
                video_url="https://cdn.example/clip.mp4",
            ))
        post.assert_called_once()
        self.assertTrue(post.call_args.args[0].endswith("/sendVideo"))
        self.assertEqual(post.call_args.kwargs["data"]["caption"], caption)

    def test_video_failure_falls_back_to_photo_in_one_post(self):
        failed = mock.Mock()
        failed.ok = False
        failed.text = "video unavailable"
        ok = mock.Mock()
        ok.ok = True
        ok.json.return_value = {"ok": True}
        with mock.patch.object(bot.SESSION, "post", side_effect=[failed, ok]) as post:
            self.assertTrue(bot.telegram_send(
                "token", "@channel", "caption",
                image_url="https://cdn.example/photo.jpg",
                video_url="https://cdn.example/clip.mp4",
            ))
        self.assertEqual(post.call_count, 2)
        self.assertTrue(post.call_args.args[0].endswith("/sendPhoto"))

    def test_rss_video_extraction_accepts_only_direct_mp4(self):
        import xml.etree.ElementTree as ET
        item = ET.fromstring(
            '<item><enclosure url="https://cdn.example/clip.mp4" type="video/mp4"/></item>'
        )
        self.assertEqual(bot.video_from_rss(item), "https://cdn.example/clip.mp4")
        player = ET.fromstring(
            '<item><enclosure url="https://example.com/player" type="text/html"/></item>'
        )
        self.assertIsNone(bot.video_from_rss(player))

    def test_photo_and_complete_caption_are_sent_in_one_request(self):
        caption = "<b>تیتر خبر</b>\\n\\nمتن توضیحی خبر"
        response = mock.Mock()
        response.ok = True
        response.json.return_value = {"ok": True}
        with mock.patch.object(bot.SESSION, "post", return_value=response) as post:
            self.assertTrue(bot.telegram_send("token", "@channel", caption, "https://img.example/photo.jpg"))
        post.assert_called_once()
        self.assertTrue(post.call_args.args[0].endswith("/sendPhoto"))
        self.assertEqual(post.call_args.kwargs["data"]["caption"], caption)

    def test_caption_preserves_the_source_quote_without_adding_a_category_label(self):
        story = article("اظهارنظر مقام ایرانی", "Iran Politics")
        caption = bot.make_caption(
            "اظهارنظر مقام ایرانی",
            "او گفت: «این یک نقل قول دقیق و قابل استناد است» و توضیح داد.",
            story,
            9,
        )
        self.assertIn("«این یک نقل قول دقیق و قابل استناد است»", caption)
        self.assertTrue(caption.startswith("<b>اظهارنظر مقام ایرانی</b>"))


if __name__ == "__main__":
    unittest.main()

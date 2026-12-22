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


class StrictEditorialPolicyTests(unittest.TestCase):
    def test_strict_editorial_gate_stays_on_during_temporary_mix_review(self):
        self.assertTrue(bot.TEMPORARY_REVIEW_MODE)
        self.assertEqual(bot.MIN_PUBLISH_SCORE, 8)

    def test_only_high_impact_stories_pass_the_impact_filter(self):
        important = article("دولت جزئیات تازه اجرای طرح کالابرگ را اعلام کرد", "Iran Benefits")
        minor = article("قیمت پیاز در یک بازار محلی کاهش یافت", "Iran Economy")
        world = article("زلزله شدید چند منطقه را تحت تأثیر قرار داد", "World Major News")
        self.assertTrue(bot.is_high_impact_article(important))
        self.assertFalse(bot.is_high_impact_article(minor))
        self.assertTrue(bot.is_high_impact_article(world))

    def test_loaded_wording_is_blocked_unless_attributed_in_same_sentence(self):
        biased = article(
            "دولت تصمیم مهمی گرفت",
            "Iran Politics",
            "این اقدام افتخارآمیز، پیروزی بزرگ ملت توصیف شد.",
        )
        attributed = article(
            "دولت تصمیم مهمی گرفت",
            "Iran Politics",
            "وزیر گفت این اقدام افتخارآمیز است.",
        )
        self.assertTrue(bot.is_unattributed_editorial_copy(biased))
        self.assertFalse(bot.is_unattributed_editorial_copy(attributed))

    def test_both_pro_and_anti_government_slogans_are_rejected(self):
        pro = article("پیروزی تاریخی و اقتدار بی نظیر دولت اعلام شد", "Iran Politics")
        anti = article("فروپاشی رژیم ایران نزدیک است", "Iran Politics")
        self.assertTrue(bot.is_unattributed_editorial_copy(pro))
        self.assertTrue(bot.is_unattributed_editorial_copy(anti))

    def test_state_aligned_publishers_do_not_count_as_two_independent_sources(self):
        first = article("دولت نرخ بنزین را افزایش داد", "Iran Economy")
        first["publisher"] = "IRNA"
        second = article("دولت نرخ بنزین در ایران را افزایش داد", "Iran Economy")
        second["publisher"] = "Tasnim"
        self.assertEqual(len(bot.corroborating_publishers(first, [first, second])), 1)

    def test_independent_publisher_confirms_same_high_impact_story(self):
        first = article("دولت نرخ بنزین را افزایش داد", "Iran Economy")
        first["publisher"] = "IRNA"
        second = article("دولت نرخ بنزین در ایران را افزایش داد", "Iran Economy")
        second["publisher"] = "BBC Persian"
        second["url"] = "https://bbc.com/persian/story"
        sources = bot.corroborating_publishers(first, [first, second])
        self.assertEqual(len(sources), 2)
        self.assertTrue(bot.passes_editorial_gate(first, [first, second])[0])

    def test_same_event_can_be_correlated_across_different_feed_categories(self):
        first = article("زلزله شدید در چند شهر ترکیه گزارش شد", "World Disasters")
        first["publisher"] = "Reuters"
        second = article("گزارش زلزله شدید در چند شهر ترکیه", "World General")
        second["publisher"] = "BBC"
        second["url"] = "https://bbc.com/world/story"
        self.assertEqual(len(bot.corroborating_publishers(first, [first, second])), 2)

    def test_expanded_public_impact_terms_include_major_strikes_and_outages(self):
        iran_strike = article("اعتصاب سراسری کارکنان حمل و نقل آغاز شد", "Iran Work and Society")
        world_outage = article("قطعی برق گسترده چند منطقه را درگیر کرد", "World General")
        self.assertTrue(bot.is_high_impact_article(iran_strike))
        self.assertTrue(bot.is_high_impact_article(world_outage))

    def test_single_source_routine_livelihood_story_is_allowed(self):
        story = article("دولت جزئیات تازه اجرای طرح کالابرگ را اعلام کرد", "Iran Benefits")
        self.assertTrue(bot.passes_editorial_gate(story, [story])[0])

    def test_single_source_sensitive_conflict_story_is_still_held(self):
        story = article("حمله موشکی تازه در منطقه چند قربانی گرفت", "World Security")
        self.assertEqual(
            bot.passes_editorial_gate(story, [story]),
            (False, "sensitive story needs a second independent publisher"),
        )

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

    def test_expanded_topic_searches_cover_health_justice_transport_and_consumer_news(self):
        names = {group[0] for group in bot.SEARCHES}
        self.assertTrue({
            "Iran Health and Education",
            "Iran Courts and Public Safety",
            "Iran Transport Weather and Tourism",
            "Iran Digital and Consumer Affairs",
            "World Health and Education",
            "World Courts and Consumer Affairs",
            "World Transport and Travel",
            "World Sports and Culture Persian",
        }.issubset(names))

    def test_expanded_high_impact_topics_are_eligible(self):
        iran_health = article("شیوع بیماری تازه در چند استان گزارش شد", "Iran Health and Education")
        iran_cyber = article("حمله سایبری به سامانه‌های خدماتی ایران", "Iran Digital and Consumer Affairs")
        world_sport = article("تیم ملی با پیروزی به جام جهانی صعود کرد", "World Sports and Culture Persian")
        world_health = article("هشدار بهداشتی درباره شیوع بیماری در چند کشور", "World Health and Education")
        self.assertTrue(bot.is_high_impact_article(iran_health))
        self.assertTrue(bot.is_high_impact_article(iran_cyber))
        self.assertTrue(bot.is_high_impact_article(world_sport))
        self.assertTrue(bot.is_high_impact_article(world_health))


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

    def test_same_event_is_blocked_when_duplicate_candidates_arrive_in_one_run(self):
        first = article("سیل ناگهانی در جنوب افغانستان قربانی گرفت", "Iran General")
        duplicate = article("سیل ناگهانی در جنوب افغانستان قربانی گرفت + فیلم", "World Major News")
        self.assertTrue(bot.is_duplicate_in_batch(duplicate, [first]))

    def test_unrelated_same_run_candidate_is_not_blocked(self):
        first = article("سیل ناگهانی در جنوب افغانستان قربانی گرفت", "Iran General")
        unrelated = article("تیم ملی والیبال به فینال رسید", "World Sports")
        first["url"] = "https://news.example/flood"
        unrelated["url"] = "https://sports.example/volleyball"
        self.assertFalse(bot.is_duplicate_in_batch(unrelated, [first]))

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

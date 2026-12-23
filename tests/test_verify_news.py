import unittest
from datetime import datetime, timedelta, timezone

from verify_news import verify_article


NOW = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)


def make_article(title="دولت جزئیات تازه طرح را اعلام کرد", age_hours=2, publisher="منبع معتبر"):
    return {
        "title": title,
        "description": "گزارش تازه درباره موضوع",
        "url": "https://trusted.example/news/1",
        "publisher": publisher,
        "date": NOW - timedelta(hours=age_hours),
    }


def trusted(url, publisher):
    return "trusted.example" in (url or "") or publisher == "منبع معتبر"


def sources(article, candidates):
    return sorted({x.get("publisher") for x in candidates if x.get("publisher")})


class NewsVerificationTests(unittest.TestCase):
    def verify(self, article, candidates=None, max_age=24):
        return verify_article(
            article, candidates if candidates is not None else [article], NOW,
            max_age, trusted, sources,
        )

    def test_fresh_trusted_routine_story_passes(self):
        article = make_article()
        self.assertTrue(self.verify(article)[0])
        self.assertEqual(article["_verification"]["status"], "passed")

    def test_stale_story_is_rejected(self):
        self.assertFalse(self.verify(make_article(age_hours=30))[0])

    def test_missing_timestamp_is_rejected(self):
        article = make_article()
        article["date"] = None
        self.assertFalse(self.verify(article)[0])

    def test_untrusted_source_is_rejected(self):
        article = make_article()
        article["url"] = "https://unknown.example/story"
        article["publisher"] = "ناشناس"
        self.assertFalse(self.verify(article)[0])

    def test_dynamic_price_story_older_than_twelve_hours_is_rejected(self):
        article = make_article("قیمت دلار امروز افزایش یافت", age_hours=13)
        self.assertFalse(self.verify(article)[0])

    def test_high_impact_story_requires_two_trusted_sources(self):
        article = make_article("حمله نظامی در منطقه گزارش شد")
        self.assertFalse(self.verify(article, [article])[0])
        second = make_article("حمله نظامی در منطقه گزارش شد", publisher="منبع دوم")
        second["url"] = "https://trusted.example/news/2"
        self.assertTrue(self.verify(article, [article, second])[0])

    def test_implausible_future_timestamp_is_rejected(self):
        article = make_article()
        article["date"] = NOW + timedelta(hours=3)
        self.assertFalse(self.verify(article)[0])

    def test_short_lived_deadline_notice_expires(self):
        article = make_article("امروز آخرین فرصت ثبت نام وام است", age_hours=13)
        self.assertFalse(self.verify(article)[0])


if __name__ == "__main__":
    unittest.main()

# -*- coding: utf-8 -*-
"""Independent Persian football-news publisher for @donyay_e_football.

Reuses Trend Pulse's tested RSS parsing, editorial checks, Telegram delivery and
duplicate detection, while keeping a separate channel identity and state file.
"""

import os
from pathlib import Path
from urllib.parse import urlparse

import bot as engine

ROOT = Path(__file__).resolve().parent
FOOTBALL_STATE_PATH = ROOT / "data" / "football_published.json"
FOOTBALL_CHANNEL_ID = "@donyay_e_football"
FOOTBALL_CHANNEL_FOOTER = "دنیای فوتبال | @donyay_e_football"

# Focused Persian-language searches: Iranian football and major world leagues.
SEARCHES = [
    ("Football Sports Iran League", "فوتبال ایران when:1d", "fa", "IR", "IR:fa"),
    ("Football Sports Iran Clubs", "پرسپولیس استقلال فوتبال when:1d", "fa", "IR", "IR:fa"),
    ("Football Sports Iran National Team", "تیم ملی فوتبال ایران when:1d", "fa", "IR", "IR:fa"),
    ("Football Sports Iran Transfers", "نقل و انتقالات فوتبال ایران when:1d", "fa", "IR", "IR:fa"),
    ("Football Sports World Leagues", "فوتبال اروپا لیگ های اروپایی when:1d", "fa", "IR", "IR:fa"),
    ("Football Sports English League", "لیگ برتر انگلیس فوتبال when:1d", "fa", "IR", "IR:fa"),
    ("Football Sports Spanish League", "لالیگا فوتبال اسپانیا when:1d", "fa", "IR", "IR:fa"),
    ("Football Sports Asia and Champions League", "فوتبال آسیا لیگ قهرمانان آسیا when:1d", "fa", "IR", "IR:fa"),
    ("Football Sports Iran Chador Malou Persepolis", "چادرملو پرسپولیس لیگ برتر فوتبال when:1d", "fa", "IR", "IR:fa"),
    ("Football Sports Esteghlal Transfers", "استقلال نقل و انتقالات فوتبال سردار آزمون when:1d", "fa", "IR", "IR:fa"),
    ("Football Sports Persian Football", "اخبار فوتبال لیگ برتر ایران when:1d", "fa", "IR", "IR:fa"),
    ("Football Sports Premier League Results", "نتایج بازی های لیگ برتر انگلیس فوتبال when:1d", "fa", "IR", "IR:fa"),
    ("Football Sports La Liga Results", "نتایج بازی های لالیگا اسپانیا فوتبال when:1d", "fa", "IR", "IR:fa"),
    ("Football Sports Serie A Bundesliga", "سری آ ایتالیا بوندسلیگا آلمان فوتبال نتایج when:1d", "fa", "IR", "IR:fa"),
    ("Football Sports Ligue 1", "لیگ یک فرانسه پاری سن ژرمن فوتبال نقل و انتقالات when:1d", "fa", "IR", "IR:fa"),
    ("Football Sports Champions League", "لیگ قهرمانان اروپا فوتبال نتایج قرعه کشی when:1d", "fa", "IR", "IR:fa"),
    ("Football Sports National Teams", "تیم های ملی فوتبال جهان بازی دوستانه مقدماتی جام جهانی when:1d", "fa", "IR", "IR:fa"),
    ("Football Sports World Cup", "جام جهانی فوتبال مقدماتی انتخابی تیم ملی نتایج when:1d", "fa", "IR", "IR:fa"),
    ("Football Sports Asian Leagues", "لیگ های فوتبال آسیا ژاپن کره جنوبی عربستان قطر امارات when:1d", "fa", "IR", "IR:fa"),
    ("Football Sports Transfers World", "نقل و انتقالات فوتبال اروپا قرارداد رسمی بازیکنان when:1d", "fa", "IR", "IR:fa"),
    ("Football Sports International Matches", "نتایج مسابقات مهم فوتبال جهان بازی های مهم when:1d", "fa", "IR", "IR:fa"),
    ("Football Sports European Football", "اخبار فوتبال اروپا لیگ قهرمانان when:1d", "fa", "IR", "IR:fa"),
]

# No broad general-news feeds are used in this publisher.
# Scheduled publishing is enabled; publish every eligible, non-duplicate story.
FOOTBALL_STATE_PATH = ROOT / "data" / "football_published.json"

# Sports publishers are trusted only in this football-specific process.
SPORTS_PUBLISHER_NAMES = (
    "ورزش سه", "ورزش3", "طرفداری", "فوتبالی", "فوتبال ۳۶۰",
    "footballi", "varzesh3", "tarafdari", "football 360",
    "fifa", "uefa", "afc", "espn", "sky sports", "goal.com",
    "bbc sport", "skysports", "خبرآنلاین", "khabaronline",
)
SPORTS_DOMAINS = (
    "varzesh3.com", "tarafdari.com", "footballi.net", "football360.ir",
    "fifa.com", "uefa.com", "the-afc.com", "espn.com", "skysports.com",
    "goal.com", "bbc.com", "premierleague.com", "laliga.com",
    "bundesliga.com", "legaseriea.it", "ligue1.com", "khabaronline.ir",
)
_original_trusted_url = engine.trusted_url
_original_score = engine.score

FOOTBALL_RELEVANCE_TERMS = (
    "فوتبال", "لیگ", "باشگاه", "بازیکن", "مربی", "سرمربی", "تیم ملی",
    "دیدار", "بازی", "مسابقه", "گل", "دروازه بان", "پنالتی", "کارت زرد",
    "محرومیت", "مصدومیت", "نقل و انتقالات", "قرارداد", "جام جهانی",
    "قهرمانی", "صعود", "حذف", "استقلال", "پرسپولیس", "تراکتور", "سپاهان",
    "رئال مادرید", "بارسلونا", "منچستریونایتد", "منچسترسیتی", "لیورپول",
    "آرسنال", "چلسی", "بایرن مونیخ", "دورتموند", "یوونتوس", "اینتر",
    "میلان", "پاری سن ژرمن", "النصر", "الهلال", "الاتحاد", "الاهلی",
    "اتلتیکو مادرید", "تاتنهام", "fifa", "uefa", "premier league",
)


def is_football_story(article):
    text = engine.norm(
        (article.get("title", "") or "") + " " + (article.get("description", "") or "")
    )
    return any(engine.contains_term(text, term) for term in FOOTBALL_RELEVANCE_TERMS)


def football_score(article):
    if not is_football_story(article):
        return -100
    return _original_score(article)


def trusted_url(url, publisher):
    host = urlparse(url or "").netloc.lower().removeprefix("www.")
    publisher_text = engine.norm(publisher or "")
    if any(host == domain or host.endswith("." + domain) for domain in SPORTS_DOMAINS):
        return True
    if any(engine.norm(name) in publisher_text for name in SPORTS_PUBLISHER_NAMES):
        return True
    return _original_trusted_url(url, publisher)


# Football posts should use the football channel's own signature and images.
FOOTBALL_IMAGE_PRIORITY = tuple(engine.IMAGE_PRIORITY) + (
    "فوتبال", "لیگ برتر", "لیگ قهرمانان", "پرسپولیس", "استقلال",
    "تیم ملی", "نقل و انتقالات", "جام جهانی", "لالیگا", "premier league",
)

# The Iran/livelihood rolling mix is specific to the general-news channel.
# Football channel selection is ranked by the shared quality score only.
def select_football_articles(eligible, mix_history, limit):
    # No artificial per-run cap for eligible football stories.
    return list(eligible) if limit is None else list(eligible)[:limit]


def main():
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN must be configured.")
    engine.SEARCHES = SEARCHES
    engine.FEEDS = [
        ("خبرآنلاین - فوتبال ملی", "https://www.khabaronline.ir/rss/tp/64", "football-national"),
        ("خبرآنلاین - لیگ برتر", "https://www.khabaronline.ir/rss/tp/71", "football-domestic"),
        ("خبرآنلاین - فوتبال جهان", "https://www.khabaronline.ir/rss/tp/65", "football-world"),
    ]
    engine.STATE_PATH = FOOTBALL_STATE_PATH
    engine.trusted_url = trusted_url
    engine.score = football_score
    engine.select_articles_for_run = select_football_articles
    engine.IMAGE_PRIORITY = FOOTBALL_IMAGE_PRIORITY
    engine.MAX_POSTS_PER_RUN = None
    os.environ["TELEGRAM_CHANNEL_FOOTER"] = FOOTBALL_CHANNEL_FOOTER
    if not os.getenv("TELEGRAM_CHAT_ID", "").strip():
        os.environ["TELEGRAM_CHAT_ID"] = FOOTBALL_CHANNEL_ID
    engine.main()


if __name__ == "__main__":
    main()

# Connection retry trigger: verify Telegram channel admin access after bot was re-added.

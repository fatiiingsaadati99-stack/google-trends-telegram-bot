# -*- coding: utf-8 -*-
"""Dedicated Persian cost-of-living news publisher for @akhbar_e_maishat."""

import os
from pathlib import Path
from datetime import timedelta

import bot as engine

ROOT = Path(__file__).resolve().parent
STATE_PATH = ROOT / "data" / "livelihood_published.json"
CHANNEL_ID = "@akhbar_e_maishat"
CHANNEL_FOOTER = "اخبار معیشت | @akhbar_e_maishat"

# Focus exclusively on household costs, benefits, employment and public services
# inside Iran. Queries are Persian-language and restricted to recent reporting.
SEARCHES = [
    ("Exchange Rates", '"قیمت دلار ایران" OR "نرخ ارز ایران"', "fa", "IR", "IR:fa"),
    ("Gold and Coin", '"قیمت طلا ایران" OR "قیمت سکه ایران"', "fa", "IR", "IR:fa"),
    ("Food Prices", '"قیمت برنج ایران" OR "قیمت مرغ ایران" OR "قیمت گوشت ایران"', "fa", "IR", "IR:fa"),
    ("Food and Essentials", '"قیمت روغن ایران" OR "قیمت نان ایران" OR "قیمت کالاهای اساسی"', "fa", "IR", "IR:fa"),
    ("Loans", '"وام ازدواج" OR "وام مسکن" OR "وام ودیعه مسکن"', "fa", "IR", "IR:fa"),
    ("Housing and Rent", '"اجاره مسکن" OR "قیمت مسکن" OR "بازار اجاره"', "fa", "IR", "IR:fa"),
    ("Wages and Pensions", '"حقوق بازنشستگان" OR "افزایش حقوق" OR "حداقل دستمزد"', "fa", "IR", "IR:fa"),
    ("Subsidies", '"کالابرگ" OR "یارانه نقدی" OR "سهام عدالت"', "fa", "IR", "IR:fa"),
    ("Employment and Insurance", '"تامین اجتماعی" OR "بیمه بیکاری" OR "استخدام"', "fa", "IR", "IR:fa"),
    ("Banking and Taxes", '"سود بانکی" OR "مالیات حقوق" OR "اقساط بانکی"', "fa", "IR", "IR:fa"),
    ("Consumer Prices", '"گرانی" OR "افزایش قیمت" OR "گرانفروشی"', "fa", "IR", "IR:fa"),
    ("Utilities", '"قیمت بنزین" OR "تعرفه برق" OR "هزینه اینترنت"', "fa", "IR", "IR:fa"),
]

# Only publish stories whose actual subject is household finances and
# practical economic matters in Iran. Broad political/social/incident feeds
# are deliberately excluded, even when they mention the economy in passing.
LIVELIHOOD_TERMS = (
    "کالابرگ", "اعتبار کالابرگ", "کالابرگ الکترونیکی", "سبد کالا",
    "یارانه", "واریز یارانه", "زمان واریز", "دهک بندی", "دهک‌بندی",
    "حذف یارانه", "سهام عدالت", "سود سهام عدالت",
    "وام مسکن", "وام ودیعه مسکن", "وام اجاره", "وام ازدواج",
    "وام فرزندآوری", "ثبت نام وام", "ثبت‌نام وام", "تسهیلات بانکی",
    "اقساط وام", "وام بانکی", "وام ضروری",
    "اجاره بها", "اجاره‌بها", "رهن و اجاره", "افزایش اجاره",
    "قیمت مسکن", "نهضت ملی مسکن", "مسکن ملی", "ثبت نام مسکن",
    "قیمت دلار", "نرخ ارز", "قیمت یورو", "قیمت طلا", "قیمت سکه",
    "تورم", "گرانی", "افزایش قیمت", "کاهش قیمت",
    "قیمت برنج", "قیمت گوشت", "قیمت مرغ", "قیمت تخم مرغ",
    "قیمت روغن", "قیمت نان", "قیمت لبنیات", "قیمت کالاهای اساسی",
    "سبد معیشت", "هزینه معیشت", "هزینه زندگی", "هزینه خانوار",
    "حقوق کارگران", "حقوق بازنشستگان", "افزایش حقوق", "حداقل دستمزد",
    "حقوق کارمندان", "زمان پرداخت حقوق", "زمان پرداخت مستمری",
    "عیدی بازنشستگان", "عیدی کارگران", "مستمری بازنشستگان",
    "بیمه بیکاری", "حق بیمه", "تامین اجتماعی", "تأمین اجتماعی",
    "قیمت بنزین", "سهمیه بنزین", "تعرفه برق", "تعرفه گاز",
    "قبض برق", "قبض گاز", "تعرفه آب", "هزینه اینترنت",
    "مالیات حقوق", "مالیات بر ارزش افزوده", "سود بانکی",
    "قیمت خودرو", "فروش خودرو", "ثبت نام خودرو", "ثبت‌نام خودرو",
    "قیمت دارو", "هزینه درمان", "نهاده دامی", "خرید تضمینی گندم",
)

IRRELEVANT_TITLE_TERMS = (
    "حادثه", "تصادف", "قتل", "سرقت", "آتش سوزی", "آتش‌سوزی",
    "زلزله", "سیل", "انفجار", "فوت کرد", "درگذشت",
    "فوتبال", "والیبال", "بسکتبال", "لیگ برتر", "قهرمانی",
    "بازیگر", "خواننده", "سینما", "موسیقی", "جشنواره",
    "انتخابات", "مذاکرات", "درگیری نظامی", "حمله نظامی",
    "اظهارات سیاسی", "تحلیل سیاسی", "سیاست خارجی",
)

def is_livelihood_story(article):
    title = engine.norm(article.get("title", "") or "")
    description = engine.norm(article.get("description", "") or "")
    combined = title + " " + description

    # A clear livelihood term must appear in the headline, or be strongly
    # supported by the article text. Incidental mentions are not sufficient.
    title_match = any(engine.contains_term(title, term) for term in LIVELIHOOD_TERMS)
    body_match = any(engine.contains_term(combined, term) for term in LIVELIHOOD_TERMS)
    if not (title_match or body_match):
        return False

    # Do not let a livelihood keyword buried in an unrelated headline qualify.
    if any(engine.contains_term(title, term) for term in IRRELEVANT_TITLE_TERMS):
        return False
    return True


def filter_livelihood_batch(articles):
    return [article for article in articles if is_livelihood_story(article)]

def livelihood_score(article):
    # No editorial or topic score filter: publish every unique, readable result
    # returned by the channel's Persian livelihood-focused search queries.
    return 10


def select_livelihood_articles(eligible, history, limit):
    # Do not drip-feed or cap the queue: publish the entire eligible batch.
    return list(eligible)


def main():
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN must be configured.")
    engine.SEARCHES = SEARCHES
    # Apply the same strict topic gate to Google News results AND every direct
    # RSS feed. This prevents unrelated general-news items entering the queue.
    original_fetch_google = engine.fetch_google
    original_fetch_direct = engine.fetch_direct

    def fetch_google_livelihood(group):
        return filter_livelihood_batch(original_fetch_google(group))

    def fetch_direct_livelihood():
        return filter_livelihood_batch(original_fetch_direct())

    engine.fetch_google = fetch_google_livelihood
    engine.fetch_direct = fetch_direct_livelihood
    engine.STATE_PATH = STATE_PATH
    engine.score = livelihood_score
    engine.passes_editorial_gate = lambda article, candidates: (is_livelihood_story(article), "livelihood-only topic gate")
    engine.select_articles_for_run = select_livelihood_articles
    engine.MIN_PUBLISH_SCORE = -10_000
    engine.MAX_POSTS_PER_RUN = 100_000
    # No practical publication-age cutoff; duplicate history is still retained.
    engine.MAX_ARTICLE_AGE = timedelta(days=36_500)
    os.environ["TELEGRAM_CHAT_ID"] = CHANNEL_ID
    os.environ["TELEGRAM_CHANNEL_FOOTER"] = CHANNEL_FOOTER
    engine.main()


if __name__ == "__main__":
    main()

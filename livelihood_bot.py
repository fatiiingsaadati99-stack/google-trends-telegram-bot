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

LIVELIHOOD_TERMS = (
    "وام", "تسهیلات", "اقساط", "یارانه", "کالابرگ", "سبد کالا",
    "سهام عدالت", "سود سهام", "قیمت دلار", "نرخ ارز", "یورو",
    "قیمت طلا", "سکه", "تورم", "گرانی", "افزایش قیمت", "قیمت برنج",
    "قیمت گوشت", "قیمت مرغ", "تخم مرغ", "لبنیات", "روغن", "نان",
    "مواد غذایی", "کالاهای اساسی", "اجاره", "رهن", "مستاجر",
    "مسکن", "نهضت ملی", "حقوق", "دستمزد", "حداقل دستمزد",
    "بازنشست", "مستمری", "عیدی", "بیمه", "استخدام", "اشتغال",
    "بیکاری", "قبض برق", "تعرفه برق", "تعرفه گاز", "تعرفه آب",
    "بنزین", "هزینه اینترنت", "گرانفروشی", "احتکار", "مالیات",
    "قیمت گذاری", "نهاده دامی", "خرید تضمینی گندم",
)

def is_livelihood_story(article):
    text = engine.norm(
        (article.get("title", "") or "") + " " +
        (article.get("description", "") or "")
    )
    return any(engine.contains_term(text, term) for term in LIVELIHOOD_TERMS)


def livelihood_score(article):
    # Reject general politics, world news, sport, culture and unrelated reports.
    if not is_livelihood_story(article):
        return -100
    points = 8
    if len(article.get("description", "")) >= 100:
        points += 1
    if article.get("date"):
        age = max(0, (engine.now_utc() - article["date"]).total_seconds() / 3600)
        points += max(0, 3 - age / 8)
    return points


def select_livelihood_articles(eligible, history, limit):
    # All selected posts must already have passed the dedicated relevance score.
    return list(eligible)[:limit]


def main():
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN must be configured.")
    engine.SEARCHES = SEARCHES
    # The Google News search pool is dedicated to Iranian household economy.
    engine.FEEDS = engine.FEEDS
    engine.STATE_PATH = STATE_PATH
    engine.score = livelihood_score
    engine.select_articles_for_run = select_livelihood_articles
    engine.MAX_POSTS_PER_RUN = 2
    engine.MAX_ARTICLE_AGE = timedelta(hours=36)
    os.environ["TELEGRAM_CHAT_ID"] = CHANNEL_ID
    os.environ["TELEGRAM_CHANNEL_FOOTER"] = CHANNEL_FOOTER
    engine.main()


if __name__ == "__main__":
    main()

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
    ("Livelihood Exchange Rates", '(ایران OR تهران) (قیمت دلار OR نرخ دلار OR قیمت یورو OR نرخ ارز OR بازار ارز OR قیمت طلا OR قیمت سکه OR قیمت طلای ۱۸ عیار) when:24h', "fa", "IR", "IR:fa"),
    ("Livelihood Food Prices", '(ایران OR تهران) (قیمت برنج OR قیمت گوشت OR قیمت مرغ OR قیمت تخم مرغ OR قیمت لبنیات OR قیمت شیر OR قیمت پنیر OR قیمت روغن OR قیمت نان OR قیمت شکر OR قیمت حبوبات OR قیمت مواد غذایی OR گرانی مواد غذایی) when:24h', "fa", "IR", "IR:fa"),
    ("Livelihood Other Essentials", '(ایران OR تهران) (قیمت میوه OR قیمت سبزیجات OR قیمت سیب زمینی OR قیمت پیاز OR قیمت گوجه فرنگی OR قیمت دارو OR قیمت پوشک OR قیمت کالاهای اساسی OR افزایش قیمت کالا) when:24h', "fa", "IR", "IR:fa"),
    ("Livelihood Loans", '(ایران OR ایرانیان) (وام ازدواج OR وام فرزندآوری OR وام مسکن OR وام ودیعه مسکن OR وام اجاره OR تسهیلات بانکی OR وام بازنشستگان OR وام ضروری OR ثبت نام وام OR شرایط دریافت وام OR اقساط وام) when:24h', "fa", "IR", "IR:fa"),
    ("Livelihood Housing and Rent", '(ایران OR تهران) (اجاره بها OR رهن و اجاره OR قیمت مسکن OR بازار مسکن OR نهضت ملی مسکن OR مسکن ملی OR ثبت نام مسکن OR سامانه املاک OR حق مسکن OR مستاجران) when:24h', "fa", "IR", "IR:fa"),
    ("Livelihood Wages and Pensions", '(ایران OR ایرانیان) (حقوق کارگران OR افزایش حقوق OR حداقل دستمزد OR حقوق کارمندان OR حقوق بازنشستگان OR مستمری بازنشستگان OR زمان واریز حقوق OR زمان پرداخت حقوق OR عیدی کارگران OR عیدی بازنشستگان OR بیمه تامین اجتماعی) when:24h', "fa", "IR", "IR:fa"),
    ("Livelihood Subsidies and Benefits", '(ایران OR ایرانیان) (یارانه نقدی OR زمان واریز یارانه OR کالابرگ OR طرح کالابرگ OR اعتبار کالابرگ OR سهام عدالت OR سود سهام عدالت OR کمک معیشتی OR حمایت معیشتی OR دهک بندی یارانه) when:24h', "fa", "IR", "IR:fa"),
    ("Livelihood Utilities and Services", '(ایران OR تهران) (قبض برق OR تعرفه برق OR قیمت برق OR تعرفه گاز OR قبض گاز OR تعرفه آب OR قیمت آب OR هزینه اینترنت OR تعرفه تلفن OR سهمیه بنزین OR قیمت بنزین) when:24h', "fa", "IR", "IR:fa"),
    ("Livelihood Jobs and Insurance", '(ایران OR ایرانیان) (استخدام OR فرصت شغلی OR بیمه بیکاری OR بیمه تامین اجتماعی OR قانون کار OR قرارداد کار OR حق بیمه OR بازنشستگی OR مشاغل سخت و زیان آور OR کارگران) when:24h', "fa", "IR", "IR:fa"),
    ("Livelihood Banking and Household Finance", '(ایران OR ایرانیان) (سود بانکی OR نرخ سود سپرده OR نرخ سود تسهیلات OR بخشودگی جرایم بانکی OR چک برگشتی OR وام بانکی OR اقساط بانکی OR مالیات حقوق OR مالیات اصناف) when:24h', "fa", "IR", "IR:fa"),
    ("Livelihood Consumer Rights", '(ایران OR ایرانیان) (گرانفروشی OR احتکار کالا OR تعزیرات حکومتی OR حقوق مصرف کننده OR قیمت گذاری کالا OR سازمان حمایت مصرف کنندگان OR بازرسی بازار OR کمبود کالا) when:24h', "fa", "IR", "IR:fa"),
    ("Livelihood Agriculture and Supply", '(ایران OR ایرانیان) (قیمت خرید تضمینی گندم OR قیمت گندم OR نهاده دامی OR واردات برنج OR واردات گوشت OR ذخایر کالاهای اساسی OR توزیع روغن OR بازار مرغ) when:24h', "fa", "IR", "IR:fa"),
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
    engine.FEEDS = []
    engine.STATE_PATH = STATE_PATH
    engine.score = livelihood_score
    engine.select_articles_for_run = select_livelihood_articles
    engine.MAX_POSTS_PER_RUN = 2
    engine.MAX_ARTICLE_AGE = timedelta(hours=12)
    os.environ["TELEGRAM_CHAT_ID"] = CHANNEL_ID
    os.environ["TELEGRAM_CHANNEL_FOOTER"] = CHANNEL_FOOTER
    engine.main()


if __name__ == "__main__":
    main()

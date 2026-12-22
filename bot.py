# -*- coding: utf-8 -*-
"""Trend Pulse: Persian news publisher using free RSS sources."""

import hashlib
from difflib import SequenceMatcher
import html
import json
from collections import Counter
import os
import re
import tempfile
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "config.json"
STATE_PATH = ROOT / "data" / "published.json"
GOOGLE_NEWS = "https://news.google.com/rss/search"

# Native Persian-language editorial feeds; English copy is never machine-translated.
FEEDS = [
    ("IRNA", "https://www.irna.ir/rss", "Persian News"),
    ("ISNA", "https://www.isna.ir/rss", "Persian News"),
    ("Mehr News", "https://www.mehrnews.com/rss", "Persian News"),
    ("Khabar Online", "https://www.khabaronline.ir/rss", "Persian News"),
    ("YJC", "https://www.yjc.ir/fa/rss/allnews", "Persian News"),
    ("Tabnak", "https://www.tabnak.ir/fa/rss/allnews", "Persian News"),
    ("Asr Iran", "https://www.asriran.com/fa/rss/allnews", "Persian News"),
    ("BBC Persian", "https://feeds.bbci.co.uk/persian/rss.xml", "Persian News"),
    # Broaden the reporting pool; no single outlet is treated as the arbiter.
    ("Radio Farda", "https://www.radiofarda.com/api/zrttpol-vomx-tpeoogpi", "Iran Persian Coverage"),
    ("VOA Persian", "https://ir.voanews.com/api/zbtpil-vomx-tpeqiyp", "Iran Persian Coverage"),
    ("Iran International", "https://www.iranintl.com/feed", "Iran Persian Coverage"),
]
SEARCHES = [
    # Iran first: household economy, public benefits and daily-life changes.
    ("Iran Economy", '(ایران OR تهران) (قیمت دلار OR نرخ ارز OR قیمت طلا OR سکه OR تورم OR گرانی OR قیمت کالا OR قیمت پیاز OR قیمت سیب زمینی OR قیمت گوجه فرنگی OR قیمت میوه OR قیمت سبزی OR قیمت مواد غذایی OR قیمت گوشت OR مرغ OR لبنیات OR نان OR تخم مرغ OR برنج OR روغن OR شکر OR حبوبات OR دارو OR مسکن OR اجاره OR اجاره بها OR رهن و اجاره OR خودرو OR بنزین OR بورس OR بانک مرکزی OR فولاد OR ذوب آهن) when:24h', "fa", "IR", "IR:fa"),
    ("Iran Benefits", '(ایران OR ایرانیان) (کالابرگ OR سبد کالا OR بسته معیشتی OR یارانه OR سهام عدالت OR سود سهام عدالت OR ثبت نام وام OR وام ازدواج OR وام فرزندآوری OR وام مسکن OR وام ودیعه مسکن OR نهضت ملی مسکن OR مسکن ملی OR حقوق OR دستمزد OR بازنشستگان OR عیدی OR بیمه) when:24h', "fa", "IR", "IR:fa"),
    ("Iran Daily Life", '(ایران OR تهران) (تعطیلی مدارس OR تعطیلی ادارات OR قطعی برق OR قطعی آب OR قطعی گاز OR قطعی اینترنت OR آلودگی هوا OR سهمیه بنزین OR خدمات عمومی) when:24h', "fa", "IR", "IR:fa"),
    ("Iran Work and Society", '(ایران OR کارگران OR بازنشستگان) (افزایش حقوق OR حداقل دستمزد OR حقوق کارگران OR بن کارگری OR حق مسکن OR حق اولاد OR پایه سنوات OR عیدی کارگران OR استخدام OR تعدیل نیرو OR اعتراض صنفی OR قانون کار OR بیمه تامین اجتماعی OR مستمری بازنشستگان) when:24h', "fa", "IR", "IR:fa"),
    ("Iran Politics and Public Affairs", '(ایران OR تهران) (دولت OR مجلس OR قانون OR تصمیم جدید OR انتخابات OR وزیر OR سیاست خارجی) when:24h', "fa", "IR", "IR:fa"),
    ("Iran General", '(ایران OR تهران) (حادثه OR زلزله OR سیل OR آتش سوزی OR سلامت OR آموزش OR اینترنت OR برق OR انرژی OR ذوب آهن OR فولاد مبارکه OR تولید فولاد) when:24h', "fa", "IR", "IR:fa"),
    ("Iran English Coverage", '(Iran OR Tehran) (economy OR currency OR inflation OR subsidy OR pension OR electricity OR internet OR conflict OR government) when:24h', "en-US", "US", "US:en"),
    # Persian-language coverage from outside Iran helps prevent one domestic
    # publisher ecosystem from defining the whole picture.
    ("Iran Persian International Coverage", '(ایران OR تهران OR ایرانیان) (دولت OR سیاست OR اقتصاد OR اعتراض OR جنگ OR مذاکرات OR جامعه OR حقوق بشر) when:24h', "fa", "US", "US:fa"),
    ("Iran Livelihood International Coverage", '(ایران OR ایرانیان) (کالابرگ OR یارانه OR وام OR اجاره OR مسکن OR قیمت دلار OR تورم OR حقوق OR بازنشستگان OR قیمت کالا) when:24h', "fa", "US", "US:fa"),
    ("Middle East and Security", '(Gaza OR Israel OR Lebanon OR Syria OR Iraq OR Yemen OR Iran) (war OR attack OR strike OR ceasefire OR explosion OR crisis OR negotiations) when:24h', "en", "AE", "AE:en"),
    ("World Major News", '(war OR attack OR explosion OR ceasefire OR earthquake OR flood OR election OR sanctions OR crisis OR disaster) when:24h', "en-US", "US", "US:en"),
    ("World Economy", '(dollar OR oil prices OR inflation OR interest rates OR central bank OR energy prices OR economy OR sanctions) when:24h', "en", "GB", "GB:en"),
    ("World Technology", '(artificial intelligence OR technology OR space OR science OR cybersecurity OR internet outage) (launch OR discovery OR announcement OR outage OR breach) when:24h', "en", "US", "US:en"),
    ("World Sports and Culture", '(football OR tennis OR NBA OR Formula 1 OR film OR cinema OR actor OR festival) (final OR champion OR transfer OR record OR award OR announced) when:24h', "en", "GB", "GB:en"),
    # Temporary visual-review coverage: deliberately broaden subject discovery.
    ("Iran Society, Culture and Sports", '(ایران OR ایرانیان) (فوتبال OR ورزش OR والیبال OR بسکتبال OR سینما OR موسیقی OR بازیگر OR هنرمند OR جشنواره OR آموزش OR دانشگاه OR محیط زیست OR حیوانات OR گردشگری OR کتاب OR اینترنت OR شبکه اجتماعی OR مد OR سبک زندگی) when:24h', "fa", "IR", "IR:fa"),
    ("Iran Technology and Science", '(ایران OR ایرانیان) (هوش مصنوعی OR فناوری OR تکنولوژی OR اینترنت OR موبایل OR گوشی OR بازی رایانه ای OR فضا OR ناسا OR کشف علمی OR پژوهش OR استارتاپ OR خودرو برقی) when:24h', "fa", "IR", "IR:fa"),
    ("World Society and Culture", '(ورزش OR فوتبال OR سینما OR موسیقی OR بازیگر OR هنرمند OR جشنواره OR شبکه اجتماعی OR ویدئوی پربازدید OR وایرال OR فرهنگ OR گردشگری OR کتاب OR مد) when:24h', "fa", "IR", "IR:fa"),
    ("World Science and Environment", '(علم OR کشف علمی OR فضا OR ناسا OR محیط زیست OR تغییرات اقلیمی OR آلودگی OR حیات وحش OR حیوانات OR سلامت عمومی OR پزشکی OR فناوری) when:24h', "fa", "IR", "IR:fa"),
    ("World Daily Life and Trends", '(اتفاق مهم OR خبر پربازدید OR موضوع داغ OR ترند OR شبکه های اجتماعی OR اینترنت OR حمل و نقل OR آموزش OR زندگی روزمره OR گردشگری OR مصرف کنندگان) when:24h', "fa", "IR", "IR:fa"),
    # Separate, focused Persian searches so non-political beats are not buried
    # inside broad mixed queries. Persian coverage is required for publication.
    ("Iran Sports", '(ورزش ایران OR فوتبال ایران OR تیم ملی OR لیگ برتر OR والیبال ایران OR بسکتبال ایران OR کشتی ایران OR مدال آور ایرانی) when:24h', "fa", "IR", "IR:fa"),
    ("Iran Arts and Entertainment", '(سینمای ایران OR فیلم ایرانی OR سریال ایرانی OR موسیقی ایران OR کنسرت OR خواننده ایرانی OR بازیگر ایرانی OR جشنواره فیلم OR تئاتر ایران) when:24h', "fa", "IR", "IR:fa"),
    ("Iran Science and Technology", '(دانشمندان ایرانی OR دستاورد علمی ایران OR فناوری ایران OR هوش مصنوعی ایران OR استارتاپ ایرانی OR اینترنت ایران OR فضانوردی ایران) when:24h', "fa", "IR", "IR:fa"),
    ("Iran Environment and Health", '(محیط زیست ایران OR آلودگی هوای ایران OR خشکسالی ایران OR حیات وحش ایران OR سلامت عمومی ایران OR کشف پزشکی ایران OR آموزش ایران) when:24h', "fa", "IR", "IR:fa"),
    ("World Sports", '(جام جهانی OR لیگ قهرمانان OR فوتبال اروپا OR تنیس جهان OR فرمول یک OR المپیک OR مسابقات جهانی OR قهرمانی جهان) when:24h', "fa", "IR", "IR:fa"),
    ("World Arts and Entertainment", '(سینمای جهان OR فیلم جدید OR اکران جهانی OR موسیقی جهان OR کنسرت جهانی OR بازیگر مشهور OR جشنواره بین المللی OR سریال پرمخاطب) when:24h', "fa", "IR", "IR:fa"),
    ("World Science and Technology", '(کشف علمی OR دستاورد علمی OR هوش مصنوعی OR فناوری جدید OR ناسا OR اکتشاف فضایی OR پژوهش پزشکی OR اختراع جدید) when:24h', "fa", "IR", "IR:fa"),
    ("World Environment and Society", '(تغییرات اقلیمی OR بلایای طبیعی OR زلزله جهان OR آتش سوزی جنگل OR حیات وحش OR بحران آب OR آلودگی هوا جهان OR حمل و نقل عمومی) when:24h', "fa", "IR", "IR:fa"),
    # Expanded high-value coverage across health, education, justice, transport,
    # consumer issues, tourism, and major sporting/cultural events.
    ("Iran Health and Education", '(سلامت ایران OR وزارت بهداشت OR شیوع بیماری OR واکسیناسیون OR کمبود دارو OR بیمارستان OR آموزش و پرورش OR تغییرات کنکور OR امتحانات نهایی OR دانشگاه) when:24h', "fa", "IR", "IR:fa"),
    ("Iran Courts and Public Safety", '(ایران OR ایرانیان) (حکم دادگاه OR پرونده قضایی مهم OR فساد مالی OR کلاهبرداری گسترده OR ایمنی عمومی OR حادثه مرگبار OR آتش سوزی بزرگ OR تصادف زنجیره ای) when:24h', "fa", "IR", "IR:fa"),
    ("Iran Transport Weather and Tourism", '(ایران OR تهران) (راه آهن OR قطار OR پرواز OR فرودگاه OR جاده ها OR حمل و نقل عمومی OR بارش شدید OR سیل OR طوفان OR گردشگری OR سفرهای نوروزی) when:24h', "fa", "IR", "IR:fa"),
    ("Iran Digital and Consumer Affairs", '(ایران OR ایرانیان) (اختلال سراسری اینترنت OR حمله سایبری OR نشت اطلاعات OR خدمات بانکی OR سامانه دولتی OR حقوق مصرف کننده OR فراخوان خودرو OR خدمات اپراتورها) when:24h', "fa", "IR", "IR:fa"),
    ("World Health and Education", '(جهان OR آمریکا OR اروپا) (همه گیری OR شیوع بیماری OR هشدار بهداشتی OR تأیید واکسن OR کشف پزشکی OR بحران بیمارستان OR تغییر مهم آموزشی OR دانشگاه) when:24h', "fa", "US", "US:fa"),
    ("World Courts and Consumer Affairs", '(جهان OR آمریکا OR اروپا) (حکم تاریخی دادگاه OR رأی دادگاه OR پرونده بزرگ قضایی OR حمله سایبری OR نشت اطلاعات OR فراخوان محصول OR بحران مصرف کنندگان OR ورشکستگی شرکت بزرگ) when:24h', "fa", "US", "US:fa"),
    ("World Transport and Travel", '(جهان OR اروپا OR آمریکا OR آسیا) (سانحه هوایی OR سقوط هواپیما OR تصادف قطار OR اختلال پروازها OR بحران حمل و نقل OR بسته شدن فرودگاه OR هشدار سفر OR طوفان شدید) when:24h', "fa", "US", "US:fa"),
    ("World Sports and Culture Persian", '(ورزش جهان OR رقابت های جهانی OR تیم ملی OR فینال جهانی OR صعود به جام جهانی OR رکورد جهانی OR مدال المپیک OR جشنواره بین المللی OR اکران جهانی) when:24h', "fa", "US", "US:fa"),
]
TRUSTED = (
    "reuters.com", "apnews.com", "bbc.com", "bbc.co.uk", "dw.com",
    "france24.com", "aljazeera.com", "theguardian.com", "npr.org",
    "pbs.org", "cnn.com", "nytimes.com", "washingtonpost.com",
    "abc.net.au", "thehindu.com", "indianexpress.com", "japantimes.co.jp",
    "cbc.ca", "euronews.com", "bloomberg.com", "ft.com",
    "irna.ir", "isna.ir", "mehrnews.com", "tasnimnews.com", "yjc.ir", "tabnak.ir", "asriran.com",
    "farsnews.ir", "ilna.ir", "iribnews.ir", "hamshahrionline.ir",
    "khabaronline.ir", "sharghdaily.com", "iranintl.com", "radiofarda.com",
    "voanews.com", "eghtesadnews.com", "tejaratnews.com",
    "eghtesadonline.com", "donya-e-eqtesad.com", "tahlilbazaar.com",
    "khabarfoori.com", "entekhab.ir", "asriran.com", "isna.ir",
)
LOW_VALUE = (
    "birthday", "horoscope", "gossip", "rumor", "rumour", "photo gallery",
    "lyrics", "بیوگرافی", "زندگی نامه", "تولد", "زادروز", "فال", "جوک",
    "دانلود آهنگ", "شایعه", "حواشی زرد",
)
IMAGE_PRIORITY = (
    "war", "attack", "explosion", "earthquake", "flood", "fire", "ceasefire",
    "election", "president", "government", "sanctions", "crisis", "championship",
    "final", "launch", "breakthrough", "جنگ", "حمله", "انفجار", "زلزله",
    "سیل", "آتش سوزی", "انتخابات", "رئیس جمهور", "بحران", "قهرمانی",
    "مذاکرات", "درگیری", "حمله هوایی", "زلزله", "آتش سوزی گسترده",
)

CATEGORY_TERMS = {
    "حمایت‌های دولتی و معیشت": (
        "کالابرگ", "یارانه", "سهام عدالت", "سود سهام", "وام", "عیدی",
        "بازنشستگان", "حقوق", "دستمزد", "کمک معیشتی", "بیمه تامین اجتماعی",
        "بن کارگری", "حق مسکن", "حق اولاد", "پایه سنوات", "عیدی کارگران",
        "loan", "subsidy", "pension", "minimum wage", "social security", "welfare",
    ),
    "اقتصاد و بازار": (
        "دلار", "نرخ ارز", "قیمت طلا", "سکه", "تورم", "گرانی", "مسکن",
        "اجاره", "خودرو", "بنزین", "بورس", "بانک مرکزی", "نفت", "نرخ بهره",
        "برنج", "روغن", "شکر", "حبوبات", "تخم مرغ", "قیمت مواد غذایی",
        "فولاد", "ذوب آهن", "قیمت پیاز", "پیاز", "سیب زمینی",
        "گوجه فرنگی", "قیمت میوه", "میوه", "سبزیجات", "شهریه",
        "کرایه تاکسی", "هزینه حمل و نقل", "بسته اینترنت", "قیمت لوازم خانگی",
        "inflation", "interest rates", "oil prices", "central bank",
        "food prices", "cost of living", "exchange rate", "gold price",
        "housing", "rent", "mortgage", "fuel price", "gasoline price",
        "stock market", "steel production",
    ),
    "جنگ و امنیت": (
        "جنگ", "حمله", "حمله هوایی", "موشک", "درگیری", "آتش بس",
        "انفجار", "مرز", "امنیت", "غزه", "اسرائیل", "لبنان", "اوکراین",
        "قایق", "کشتی", "دریای کارائیب", "ارتش آمریکا", "نیروی دریایی",
        "military", "airstrike", "air strike", "warship", "caribbean",
        "military strike", "vessel attacked", "boat",
    ),
    "جرم و قضایی": (
        "قتل", "محکوم", "حبس ابد", "دادگاه", "بازداشت", "قاضی", "متهم",
        "محاکمه", "پلیس", "جرم", "لوئیجی مانژیون", "برایان تامپسون",
        "murder", "sentenced", "life in prison", "court", "arrest",
        "detained", "judge", "police", "luigi mangione", "brian thompson",
    ),
    "زندگی روزمره": (
        "تعطیلی مدارس", "تعطیلی ادارات", "قطعی برق", "قطعی آب",
        "قطعی گاز", "قطعی اینترنت", "آلودگی هوا", "سهمیه بنزین",
        "دوچرخه سوار", "دوچرخه‌سوار", "چراغ قرمز", "ترافیک",
        "حمل و نقل", "ایمنی جاده", "cycling", "cyclist", "red light",
        "road safety", "traffic",
    ),
    "کار و جامعه": (
        "کارگران", "حداقل دستمزد", "افزایش حقوق", "استخدام", "تعدیل نیرو",
        "اعتراض صنفی", "قانون کار", "تامین اجتماعی",
    ),
    "سلامت و آموزش": (
        "بیماری", "سلامت", "دارو", "درمان", "بیمارستان", "مدارس",
        "دانشگاه", "کنکور", "آموزش", "health", "hospital", "medical",
        "school", "university", "education",
    ),
    "محیط زیست و طبیعت": (
        "محیط زیست", "تغییرات اقلیمی", "خشکسالی", "حیات وحش", "آلودگی هوا",
        "آلودگی هوای", "آلودگی شهرها",
        "آتش سوزی جنگل", "بحران آب", "environment", "climate change",
        "wildlife", "drought", "forest fire",
    ),
    "علم و فضا": (
        "کشف علمی", "دستاورد علمی", "پژوهش", "ناسا", "فضانوردی",
        "اکتشاف فضایی", "space", "nasa", "scientific discovery", "research",
    ),
    "فناوری و اینترنت": (
        "هوش مصنوعی", "فناوری", "تکنولوژی", "اینترنت", "ماهواره",
        "امنیت سایبری", "اختلال اینترنت", "artificial intelligence",
        "technology", "cybersecurity", "internet",
    ),
    "ورزش": (
        "فوتبال", "والیبال", "بسکتبال", "قهرمانی", "تنیس", "فرمول یک",
        "المپیک", "جام جهانی", "لیگ قهرمانان", "جام حذفی",
        "فوتسال", "لیگ برتر فوتسال", "فوتبال ساحلی", "فوتبال کارگری",
        "real madrid", "football", "soccer", "tennis", "nba",
        "championship", "formula 1", "olympics",
    ),
    "هنر و سرگرمی": (
        "سینما", "فیلم", "هنرمند", "بازیگر", "جشنواره", "موسیقی",
        "خواننده", "کنسرت", "تئاتر", "سریال", "اکران",
        "cinema", "film", "actor", "festival", "music", "concert", "series",
    ),
    "سیاست و جهان": (
        "ترامپ", "دونالد ترامپ", "کنگره", "رئیس جمهور", "نخست وزیر",
        "دولت", "پارلمان", "انتخابات", "وتو", "کوزوو", "سیاست",
        "trump", "congress", "president", "prime minister", "parliament",
        "election", "veto", "kosovo", "government",
    ),
}

PRIORITY_CATEGORIES = {
    "حمایت‌های دولتی و معیشت", "اقتصاد و بازار", "جنگ و امنیت",
    "زندگی روزمره", "کار و جامعه",
}

# Keep topic ranking neutral while the channel's presentation is being evaluated.
# Rolling selection still prioritizes 40% livelihood and 80% Iran coverage.
# Strict editorial mode: only high-impact, independently corroborated stories pass.
TEMPORARY_REVIEW_MODE = True
# During the publishing-pattern review, accept a much wider set of fresh stories.
# Trusted-source validation and duplicate prevention remain active.
MIN_PUBLISH_SCORE = 5
MAX_ARTICLE_AGE = timedelta(hours=12)
SEEN_RETENTION = timedelta(days=2)

SESSION = requests.Session()
retry = Retry(total=3, connect=3, read=2, backoff_factor=0.8,
              status_forcelist=(429, 500, 502, 503, 504),
              allowed_methods=frozenset(("GET",)))
SESSION.mount("https://", HTTPAdapter(max_retries=retry))
SESSION.headers.update({
    "User-Agent": "Mozilla/5.0 (compatible; TrendPulseFarsi/5.0; +https://t.me/TrendPulseFarsi)",
    "Accept-Language": "fa,en;q=0.8",
})


def now_utc():
    return datetime.now(timezone.utc)


def clean(value):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]*>", " ", value or ""))).strip()


def norm(value):
    value = clean(value).casefold().replace("ي", "ی").replace("ك", "ک")
    return re.sub(r"[\W_]+", " ", value, flags=re.UNICODE).strip()


def contains_term(text, term):
    """Match complete normalized terms to avoid accidental substring matches."""
    haystack = " " + norm(text) + " "
    needle = " " + norm(term) + " "
    return needle in haystack


def parse_date(value):
    try:
        dt = parsedate_to_datetime(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def xml_text(item, name):
    for child in list(item):
        if child.tag.rsplit("}", 1)[-1].lower() == name.lower():
            return child.text or ""
    return ""


def get_publisher(item, title, url):
    for node in item.iter():
        if node.tag.rsplit("}", 1)[-1].lower() == "source" and node.text:
            return clean(node.text)
    match = re.search(r"\s[-–|]\s([^–|]{2,60})$", title)
    if match:
        return match.group(1).strip()
    return urlparse(url).netloc.lower().removeprefix("www.")


def trusted_url(url, publisher):
    host = urlparse(url).netloc.lower().removeprefix("www.")
    if any(host == d or host.endswith("." + d) for d in TRUSTED):
        return True
    p = norm(publisher)
    aliases = (
        "bbc", "deutsche welle", "france 24", "al jazeera",
        "associated press", "ap news", "reuters", "cnn", "npr", "pbs",
        "the guardian", "bloomberg", "financial times", "euronews",
        "iran international", "irna", "خبرگزاری ایرنا", "isna",
        "خبرگزاری ایسنا", "mehr news", "خبرگزاری مهر", "tasnim",
        "خبرگزاری تسنیم", "fars news", "خبرگزاری فارس", "ilna",
        "خبرگزاری ایلنا", "irib", "صدا و سیما", "hamshahri",
        "همشهری", "khabar online", "خبرآنلاین", "shargh",
        "روزنامه شرق", "eghtesad news", "اقتصادنیوز",
        "tejarat news", "تجارت نیوز", "donya e eqtesad",
        "tehran times", "press tv", "iran wire", "iranwire",
        "iran front page", "financial tribune", "radio free europe",
        "rferl", "middle east eye", "middle east monitor",
        "the new arab", "the national", "خبرگزاری دانشجو",
        "خبرگزاری دانشجویان ایران", "تابناک", "فرارو",
        "اقتصاد آنلاین", "روزنامه هم میهن", "هم میهن",
    )
    return any(alias in p for alias in aliases)


def image_from_rss(item):
    for node in item.iter():
        tag = node.tag.rsplit("}", 1)[-1].lower()
        if tag in ("thumbnail", "content", "enclosure"):
            url = node.attrib.get("url") or node.attrib.get("href")
            mime = node.attrib.get("type", "")
            if (url and url.startswith("http") and not is_direct_mp4(url, mime)
                    and (not mime or mime.startswith("image/"))):
                return url
        if tag in ("description", "encoded") and node.text:
            match = re.search(r'<img[^>]+(?:src|data-src)=["\']([^"\']+)', node.text, re.I)
            if match and match.group(1).startswith("http"):
                return match.group(1)
    return None


def is_direct_mp4(url, mime=""):
    """Only hand Telegram direct MP4 media URLs, never player pages or embeds."""
    if not url or not url.startswith(("http://", "https://")):
        return False
    path = urlparse(url).path.lower()
    return mime.lower().split(";", 1)[0].strip() == "video/mp4" or path.endswith(".mp4")


def video_from_rss(item):
    """Extract a direct MP4 enclosure/media URL; ignore player and embed pages."""
    for node in item.iter():
        tag = node.tag.rsplit("}", 1)[-1].lower()
        if tag not in ("enclosure", "content"):
            continue
        url = node.attrib.get("url") or node.attrib.get("href")
        mime = node.attrib.get("type", "")
        medium = node.attrib.get("medium", "").lower()
        if url and (medium == "video" or is_direct_mp4(url, mime)):
            if is_direct_mp4(url, mime):
                return url
    return None


class PageParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.meta = {}
        self.paragraphs = []
        self.current = []
        self.in_p = False
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("script", "style", "nav", "footer", "header", "aside"):
            self.skip += 1
        if tag == "meta":
            key = (a.get("property") or a.get("name") or "").lower()
            if key and a.get("content"):
                self.meta[key] = a["content"]
        if tag == "p" and not self.skip:
            self.in_p = True
            self.current = []

    def handle_endtag(self, tag):
        if tag in ("script", "style", "nav", "footer", "header", "aside") and self.skip:
            self.skip -= 1
        if tag == "p" and self.in_p:
            p = clean(" ".join(self.current))
            if len(p) > 45:
                self.paragraphs.append(p)
            self.in_p = False
            self.current = []

    def handle_data(self, data):
        if self.in_p and not self.skip:
            self.current.append(data)



# Text copied from article pages can contain video-player notices, cookie prompts,
# advertising/analytics warnings and browser-extension errors. These are never news.
UI_NOISE = re.compile(
    r"(?:"
    r"برای نمایش این محتوا|برای تماشای این محتوا|ردیابی تبلیغات|سنجش مخاطب|"
    r"محتوای درخواستی شما وجود ندارد|محتوای درخواست.?شده شما وجود ندارد|"
    r"محتوای مورد.?نظر شما در دسترس نیست|محتوای درخواستی شما.*(?:در دسترس نیست|دیگر در دسترس نیست)|"
    r"این محتوا دیگر در دسترس نیست|این محتوا در دسترس نمی.?باشد|"
    r"محتوای مورد نظر شما وجود ندارد|ویدیو(?:ی)? مورد نظر شما در دسترس نیست|"
    r"افزونه.?های? مرورگر|بارگیری پخش.?کننده|پخش.?کننده ویدیو|"
    r"to view this content|to watch this content|enable advertising tracking|"
    r"audience measurement|ad tracking|browser extension|video player|"
    r"disable.*extension|content is blocked|allow.*cookies|"
    r"accept all cookies|subscribe to continue|sign in to continue"
    r")",
    re.I,
)


def sanitize_article_text(value):
    """Keep actual editorial sentences; discard page UI, ad and player notices."""
    value = clean(value)
    if not value:
        return ""
    # Split into sentence-sized units so a UI notice cannot contaminate the story
    # that follows it in the same RSS description.
    chunks = re.split(r"(?<=[.!?؟۔])\s+|\n+", value)
    kept = []
    for chunk in chunks:
        chunk = clean(chunk).strip(" \\t-–|")
        if not chunk or UI_NOISE.search(chunk):
            continue
        if re.search(r"https?://|www\.", chunk, re.I) and len(chunk) < 100:
            continue
        kept.append(chunk)
    result = " ".join(kept)
    # A final guard prevents accidental publication if a notice survived splitting.
    if UI_NOISE.search(result):
        return ""
    return result


def has_clear_story(title, detail):
    """A short item is acceptable when its subject and event are understandable."""
    text = norm((title or "") + " " + (detail or ""))
    if len(norm(title)) < 10:
        return False
    vague_titles = (
        "a very cultural christmas", "very cultural christmas",
        "کریسمس بسیار فرهنگی", "اخبار جدید", "خبر مهم", "latest news",
        "breaking news", "top stories",
    )
    title_norm = norm(title)
    if any(norm(v) == title_norm for v in vague_titles) and len(norm(detail)) < 25:
        return False
    return len(text) >= 18


def complete_detail(value):
    """Remove a truncated RSS tail and return only complete sentences."""
    value = sanitize_article_text(value)
    if not value:
        return ""
    # RSS snippets commonly end with an ellipsis because the feed cuts them off.
    value = re.sub(r"(?:\.{2,}|…+)\s*$", "", value).strip()
    if not value:
        return ""
    endings = list(re.finditer(r"[.!?؟۔](?:[\"'»)]*)?(?=\s|$)", value))
    if not endings:
        return ""
    return value[:endings[-1].end()].strip()


def article_details(url):
    try:
        response = SESSION.get(url, timeout=12)
        response.raise_for_status()
        parser = PageParser()
        parser.feed(response.text[:700000])
        description = clean(parser.meta.get("og:description") or parser.meta.get("description") or "")
        body = " ".join(parser.paragraphs[:6])
        body = sanitize_article_text(body)
        description = sanitize_article_text(description)
        text = body if len(body) > len(description) else description
        image = parser.meta.get("og:image") or parser.meta.get("twitter:image")
        if image and image.startswith("//"):
            image = "https:" + image
        if image and not image.startswith("http"):
            image = None
        video = (
            parser.meta.get("og:video:secure_url")
            or parser.meta.get("og:video")
            or parser.meta.get("twitter:player:stream")
        )
        if video and video.startswith("//"):
            video = "https:" + video
        video_type = parser.meta.get("og:video:type", "")
        if not is_direct_mp4(video, video_type):
            video = None
        return text[:3500], image, video
    except Exception as exc:
        print("INFO: article page unavailable:", exc)
        return "", None, None


def fetch_google(group):
    name, query, hl, gl, ceid = group
    response = SESSION.get(GOOGLE_NEWS, params={
        "q": query, "hl": hl, "gl": gl, "ceid": ceid
    }, timeout=20)
    response.raise_for_status()
    root = ET.fromstring(response.content)
    articles = []
    for item in root.findall(".//item")[:22]:
        raw = clean(xml_text(item, "title"))
        url = clean(xml_text(item, "link"))
        if not raw or not url:
            continue
        pubdate = parse_date(xml_text(item, "pubDate"))
        if pubdate and (now_utc() - pubdate > timedelta(hours=36) or pubdate > now_utc() + timedelta(hours=2)):
            continue
        publisher = get_publisher(item, raw, url)
        title = re.sub(r"\s[-–|]\s[^–|]{2,60}$", "", raw).strip()
        articles.append({
            "title": title, "description": clean(xml_text(item, "description")),
            "url": url, "date": pubdate, "publisher": publisher,
            "image": image_from_rss(item), "video": video_from_rss(item), "group": name,
        })
    return articles


def fetch_direct():
    articles = []
    for publisher, url, group in FEEDS:
        try:
            response = SESSION.get(url, timeout=15)
            response.raise_for_status()
            root = ET.fromstring(response.content)
            for item in root.findall(".//item")[:30]:
                title = clean(xml_text(item, "title"))
                link = clean(xml_text(item, "link"))
                if not title or not link:
                    continue
                pubdate = parse_date(xml_text(item, "pubDate"))
                if pubdate and now_utc() - pubdate > timedelta(hours=36):
                    continue
                description = sanitize_article_text(xml_text(item, "description"))
                if not is_readable_persian(title, min_persian=0.50):
                    continue
                articles.append({
                    "title": title, "description": description,
                    "url": link, "date": pubdate, "publisher": publisher,
                    "image": image_from_rss(item), "video": video_from_rss(item), "group": group,
                })
        except Exception as exc:
            print("INFO: Persian RSS unavailable", publisher, exc)
    print("PERSIAN RSS: accepted", len(articles), "native-Persian items")
    return articles


def is_readable_persian(value, min_persian=0.35):
    """Reject untranslated English or text with too little Persian script."""
    value = clean(value)
    letters = [ch for ch in value if ch.isalpha()]
    if len(letters) < 4:
        return False
    persian = sum(1 for ch in letters if "\u0600" <= ch <= "\u06FF")
    latin = sum(1 for ch in letters if ("a" <= ch.lower() <= "z"))
    return persian >= 4 and persian / len(letters) >= min_persian and persian > latin


def load_state():
    """Load both the current and legacy published.json formats without losing dedupe history."""
    try:
        data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            data = {}
    except (OSError, ValueError):
        data = {}

    published = {}
    legacy_records = {}
    nested = data.get("published", {})
    if isinstance(nested, dict):
        for key, value in nested.items():
            stamp = value.get("published_at") if isinstance(value, dict) else value
            if isinstance(stamp, str):
                published[key] = stamp

    for key, value in data.items():
        if key == "published":
            continue
        if isinstance(value, dict):
            stamp = value.get("published_at") or value.get("timestamp")
            if isinstance(stamp, str):
                published[key] = stamp
                legacy_records[key] = value
        elif isinstance(value, str):
            published[key] = value

    seen = data.get("seen", {})
    if not isinstance(seen, dict):
        seen = {}
    mix_history = data.get("mix_history", [])
    if not isinstance(mix_history, list):
        mix_history = []
    story_history = data.get("story_history", [])
    if not isinstance(story_history, list):
        story_history = []
    image_history = data.get("image_history", [])
    if not isinstance(image_history, list):
        image_history = []
    return {
        "published": published, "seen": seen,
        "_legacy_records": legacy_records, "mix_history": mix_history[-20:],
        "story_history": story_history, "image_history": image_history,
    }


def save_state(state):
    """Keep published dedupe history, recent seen-story decisions and legacy metadata."""
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "published": state.get("published", {}),
        "seen": state.get("seen", {}),
        "mix_history": state.get("mix_history", [])[-20:],
        "story_history": state.get("story_history", [])[-500:],
        "image_history": state.get("image_history", [])[-500:],
    }
    for key, value in state.get("_legacy_records", {}).items():
        if key in payload["published"]:
            payload[key] = value
    fd, temp = tempfile.mkstemp(dir=str(STATE_PATH.parent), prefix="state-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(temp, STATE_PATH)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def article_key(article):
    return hashlib.sha256(norm(article["title"]).encode("utf-8")).hexdigest()


def _history_is_recent(value, cutoff):
    try:
        stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        return stamp >= cutoff
    except (TypeError, ValueError):
        return False


def article_url_key(url):
    """Stable source-URL identity, ignoring tracking parameters and fragments."""
    if not url or not isinstance(url, str):
        return ""
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return ""
    canonical = (parsed.netloc.lower().removeprefix("www.") + parsed.path.rstrip("/")).casefold()
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def image_key(url):
    """Stable image identity, ignoring tracking parameters and fragments."""
    if not url or not isinstance(url, str):
        return ""
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return ""
    canonical = (parsed.netloc.lower().removeprefix("www.") + parsed.path.rstrip("/")).casefold()
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def same_story(title, history, url=None):
    """Catch headline rewrites, repeated source URLs and cross-publisher copies."""
    candidate = norm(title)
    candidate_url_key = article_url_key(url)
    if not candidate and not candidate_url_key:
        return False
    candidate_tokens = set(candidate.split())
    for record in history:
        if candidate_url_key and record.get("url_key") == candidate_url_key:
            return True
        previous = norm(record.get("title", "")) if isinstance(record, dict) else ""
        if not previous:
            continue
        if candidate == previous or SequenceMatcher(None, candidate, previous).ratio() >= 0.84:
            return True
        previous_tokens = set(previous.split())
        union = candidate_tokens | previous_tokens
        if union and len(candidate_tokens & previous_tokens) / len(union) >= 0.78:
            return True
    return False


def is_duplicate_in_batch(article, existing_articles):
    """Reject a story already represented by another candidate in this same run.

    Keep the original full candidate list intact for independent-source
    corroboration; this helper only prevents duplicate publication candidates.
    """
    for existing in existing_articles:
        history_record = {
            "title": existing.get("title", ""),
            "url_key": article_url_key(existing.get("url")),
        }
        if same_story(article.get("title", ""), [history_record], article.get("url")):
            return True
    return False


def category_for(article):
    # The headline defines the story beat. Use description text only as a
    # fallback, so a passing mention of politics/economy cannot hijack it.
    title = norm(article.get("title", ""))
    description = norm(article.get("description", ""))
    # Resolve explicit sports headlines before industrial/economic words such
    # as "فولاد" can misclassify a football/futsal result.
    if any(contains_term(title, term) for term in CATEGORY_TERMS["ورزش"]):
        return "ورزش"
    for source_text in (title, description):
        for category, terms in CATEGORY_TERMS.items():
            if any(contains_term(source_text, term) for term in terms):
                return category

    # Use the feed's editorial section as a fallback instead of labelling
    # every unclassified international story as politics.
    group = norm(article.get("group", ""))
    if group.startswith("iran"):
        if "politics" in group or "public affairs" in group:
            return "سیاست و جهان"
        if "work" in group or "society" in group:
            return "کار و جامعه"
        if "economy" in group or "benefits" in group:
            return "اقتصاد و بازار"
        return "اخبار ایران"
    if "sports" in group or "sport" in group or "culture" in group:
        return "ورزش و فرهنگ"
    if "business" in group or "economy" in group:
        return "اقتصاد و بازار"
    return "اخبار جهان"


LIVELIHOOD_TERMS = (
    "کالابرگ", "سبد کالا", "بسته معیشتی", "یارانه", "وام", "ثبت نام وام",
    "وام ازدواج", "وام فرزندآوری", "وام مسکن", "وام ودیعه", "ودیعه مسکن",
    "نهضت ملی مسکن", "مسکن ملی", "قیمت مسکن", "مسکن", "اجاره بها",
    "اجاره‌بها", "رهن و اجاره", "اجاره خانه", "قیمت اجاره", "تورم",
    "گرانی", "افزایش قیمت", "قیمت کالا", "قیمت مواد غذایی", "سبد معیشت",
    "هزینه زندگی", "هزینه خانوار", "قدرت خرید", "قیمت گوشت", "قیمت مرغ",
    "قیمت لبنیات", "قیمت نان", "قیمت دارو", "حقوق کارگران",
    "حداقل دستمزد", "افزایش حقوق", "حقوق بازنشستگان", "مستمری",
    "بیمه تامین اجتماعی", "قبض برق", "قبض گاز", "قیمت بنزین",
    "قیمت دلار", "نرخ ارز", "قیمت طلا", "قیمت تخم مرغ", "قیمت برنج",
    "قیمت روغن", "قیمت شکر", "قیمت حبوبات", "قیمت مواد غذایی",
    "قیمت پیاز", "پیاز", "قیمت سیب زمینی", "سیب زمینی",
    "قیمت گوجه فرنگی", "گوجه فرنگی", "قیمت میوه", "میوه",
    "سبزیجات", "شهریه", "کرایه تاکسی", "هزینه حمل و نقل",
    "بسته اینترنت", "قیمت لوازم خانگی", "کالاهای اساسی",
    "بن کارگری", "حق مسکن", "حق اولاد", "پایه سنوات", "عیدی کارگران",
    "هزینه درمان", "cost of living", "inflation", "food prices", "meat prices", "rent",
    "housing", "mortgage", "subsidy", "cash transfer", "welfare",
    "pension", "minimum wage", "workers wages", "marriage loan",
    "childbearing loan", "fuel price", "gasoline price", "iranian rial",
    "dollar price", "gold price", "social security",
    "electricity bill", "gas bill", "food basket", "household expenses",
)


def is_iran_article(article):
    """Classify Iran-related reporting using the search group and story text."""
    group = norm(article.get("group", ""))
    text = norm(article.get("title", "") + " " + article.get("description", ""))
    iran_markers = (
        "ایران", "ایرانی", "تهران", "iran", "tehran", "iranian",
        "islamic republic", "iranian rial", "iranian government",
        "iranian parliament", "iranian workers", "iranian pensioners",
        "iran economy", "iran benefits", "iran daily life",
        "iran work and society", "iran politics", "iran general",
        "iran english coverage", "irgc", "سپاه پاسداران",
        "مسعود پزشکیان", "pezeshkian", "علی خامنه ای", "خامنه ای", "khamenei",
        "اصفهان", "isfahan", "مشهد", "mashhad", "شیراز", "shiraz",
        "تبریز", "tabriz", "زنجان", "zanjan", "قم", "qom",
        "کرج", "karaj", "اهواز", "ahvaz", "کرمان", "kerman",
        "رشت", "rasht", "یزد", "yazd", "قزوین", "qazvin",
    )
    # A Persian/Iranian publisher or an Iran-focused search feed does not
    # turn every foreign event into an Iranian story (e.g. Yemen/Lebanon).
    foreign_focus = (
        "یمن", "یمنی", "صنعا", "الحدیده", "لبنان", "بیروت", "غزه",
        "فلسطین", "اسرائیل", "اوکراین", "روسیه", "سوریه", "عراق",
        "ترکیه", "آمریکا", "ایالات متحده", "اروپا",
        "yemen", "sanaa", "hodeidah", "lebanon", "beirut", "gaza",
        "palestine", "israel", "ukraine", "russia", "syria", "iraq",
        "turkey", "united states", "europe",
    )
    title = norm(article.get("title", ""))
    explicit_iran_in_title = any(contains_term(title, term) for term in iran_markers)
    explicit_iran_in_text = any(contains_term(text, term) for term in iran_markers)
    foreign_story = any(contains_term(title, term) for term in foreign_focus)
    if foreign_story and not explicit_iran_in_title:
        return False
    return explicit_iran_in_title or (
        group.startswith("iran") and not foreign_story
    ) or explicit_iran_in_text


def is_livelihood_article(article):
    if not is_iran_article(article):
        return False
    text = norm(article.get("title", "") + " " + article.get("description", ""))
    return any(contains_term(text, term) for term in LIVELIHOOD_TERMS)


def select_articles_for_run(eligible, history, limit):
    """Use rolling soft targets: 40% livelihoods, 80% Iran, with no hard news blackout."""
    if TEMPORARY_REVIEW_MODE:
        if limit <= 0:
            return []
        recent_publishers = Counter(
            norm(item.get("publisher", ""))
            for item in history[-12:]
            if item.get("publisher")
        )
        # Small source-frequency penalty breaks close ranking ties in favor
        # of publishers that have appeared less often recently.
        pool = sorted(
            eligible,
            key=lambda pair: (
                pair[0] - 0.45 * min(recent_publishers[norm(pair[1].get("publisher", ""))], 4),
                pair[0],
            ),
            reverse=True,
        )
        chosen = []
        projected_history = list(history[-19:])

        while pool and len(chosen) < limit:
            window = projected_history[-19:]
            window_size = min(20, len(window) + 1)
            target_livelihood = int(window_size * 0.40 + 0.999999)
            target_iran = int(window_size * 0.80 + 0.999999)
            livelihood_count = sum(1 for item in window if item.get("livelihood"))
            iran_count = sum(1 for item in window if item.get("iran"))
            need_livelihood = livelihood_count < target_livelihood
            need_iran = iran_count < target_iran

            livelihood_pool = [pair for pair in pool if is_livelihood_article(pair[1])]
            iran_pool = [pair for pair in pool if is_iran_article(pair[1])]
            non_livelihood_iran = [
                pair for pair in iran_pool if not is_livelihood_article(pair[1])
            ]

            if need_livelihood and livelihood_pool:
                selected = livelihood_pool[0]
            elif need_iran and (non_livelihood_iran or iran_pool):
                selected = (non_livelihood_iran or iran_pool)[0]
            else:
                used_categories = {category_for(pair[1]) for pair in chosen}
                distinct = [
                    pair for pair in pool
                    if category_for(pair[1]) not in used_categories
                ]
                selected = (distinct or pool)[0]

            chosen.append(selected)
            pool.remove(selected)
            article = selected[1]
            projected_history.append({
                "iran": is_iran_article(article),
                "livelihood": is_livelihood_article(article),
                "publisher": article.get("publisher", ""),
            })

        return chosen
    return select_balanced_articles(eligible, history, limit)


def select_balanced_articles(eligible, history, limit):
    """Enforce a rolling mix: at least 80% Iran and 40% Iranian livelihoods."""
    pool = list(eligible)
    chosen = []
    chosen_flags = []

    while pool and len(chosen) < limit:
        prior = (history[-20:] + chosen_flags)[-20:]
        window_size = min(20, len(prior) + 1)
        # Reserve the slot for the next post first: if the rolling window is
        # already full, the oldest record will leave before this post enters.
        base_window = prior[-19:] if len(prior) >= 20 else prior
        target_iran = int(window_size * 0.80 + 0.999999)
        target_livelihood = int(window_size * 0.40 + 0.999999)
        iran_count = sum(1 for item in base_window if item.get("iran"))
        livelihood_count = sum(1 for item in base_window if item.get("livelihood"))

        need_livelihood = livelihood_count < target_livelihood
        need_iran = iran_count < target_iran

        livelihood_pool = [pair for pair in pool if is_livelihood_article(pair[1])]
        iran_pool = [pair for pair in pool if is_iran_article(pair[1])]

        if need_livelihood and livelihood_pool:
            # Prefer a household-economy story whenever one is available.
            selected = livelihood_pool[0]
        elif need_iran and iran_pool:
            # A general Iranian public-interest story is a valid fallback
            # when no qualifying livelihood report is available. Never use
            # a world story to fill an Iran quota.
            selected = iran_pool[0]
            if need_livelihood:
                print("MIX NOTE: no qualifying livelihood story in this batch; using an eligible Iranian public-interest story.")
        elif need_iran:
            print("MIX HOLD: Iran share is below target and no eligible Iranian story is available; world stories remain blocked.")
            break
        else:
            selected = pool[0]

        chosen.append(selected)
        article = selected[1]
        chosen_flags.append({
            "iran": is_iran_article(article),
            "livelihood": is_livelihood_article(article),
        })
        pool.remove(selected)

    return chosen


def hashtags_for(article, category=None):
    """Hashtags are intentionally disabled to prevent irrelevant labels."""
    return ""

# Loaded political language from every side is treated equally. It is allowed
# only when the wording is clearly presented as somebody's attributed claim.
EDITORIALIZED_HEADLINE_TERMS = (
    "آمریکای جنایتکار", "جنایت آمریکا", "مقاومت ملت ایران", "دشمن به دنبال",
    "طرح آمریکا برای تصرف", "ناکام گذاشت", "شکست مفتضحانه", "پیروزی قاطع",
    "پاسخ کوبنده", "اقتدار بی نظیر", "رژیم کودک کش", "حکومت جنایتکار",
    "رژیم جنایتکار", "دیکتاتور خونخوار", "خائن", "وطن فروش",
    "فروپاشی رژیم", "سرنگونی رژیم", "سقوط حتمی", "دیکتاتوری آخوندی",
    "حکومت تروریستی", "رژیم سرکوبگر", "فتنه", "اغتشاشگر",
    "حماسه آفرینی", "حماسه سازی", "سیلی محکمی", "ضربه مهلک",
    "شکست سنگین دشمن", "پیروزی تاریخی", "دستاورد بی نظیر",
    "عامل بیگانه", "مزدور", "وعده پوشالی", "رسانه معاند",
    "تبلیغات دروغین", "پروژه تخریب", "خیانت آشکار", "جنایت وحشیانه",
    "حمله وحشیانه", "سرکوب خونین", "رژیم سفاک", "حکومت دیکتاتوری",
    "پایان کار حکومت", "روزهای پایانی رژیم", "نابودی قریب الوقوع",
)

EDITORIALIZED_COPY_TERMS = EDITORIALIZED_HEADLINE_TERMS + (
    "اقدام افتخارآمیز", "پیروزی بزرگ", "شکست تاریخی", "اقتدار پوشالی",
    "دروغ بزرگ", "رسوایی بزرگ", "حکومت فاسد", "دولت فاسد",
    "جنایتکارانه", "وحشیانه", "شرورانه", "خائنانه",
)
ATTRIBUTION_MARKERS = (
    "به گفته", "به ادعای", "گفت", "اعلام کرد", "ادعا کرد", "مدعی شد",
    "اظهار کرد", "اظهار داشت", "عنوان کرد", "در بیانیه", "بیانیه اعلام کرد",
    "گزارش داد", "نوشت", "به روایت", "بر اساس اعلام", "طبق اعلام",
    "از نگاه", "به باور", "این مقام گفت", "این رسانه نوشت",
)


def _has_clear_attribution(text):
    normalized = norm(text)
    return any(contains_term(normalized, marker) for marker in ATTRIBUTION_MARKERS)


def is_unattributed_editorial_headline(article):
    """Reject a slogan-like headline unless its claim has a clear speaker."""
    title = clean(article.get("title", ""))
    title_norm = norm(title)
    if not any(contains_term(title_norm, term) for term in EDITORIALIZED_HEADLINE_TERMS):
        return False
    if _has_clear_attribution(title):
        return False
    # A colon counts only when a real speaker or institution is named.
    if re.search(r"[:：]", title):
        prefix = clean(re.split(r"[:：]", title, maxsplit=1)[0])
        generic_prefixes = {
            "گزارش", "خبر", "تحلیل", "واکنش", "اظهارات", "روایت",
            "یادداشت", "گفتگو", "گفت و گو", "بیانیه", "ادامه خبر",
        }
        if 1 <= len(prefix.split()) <= 5 and norm(prefix) not in generic_prefixes:
            return False
    return True


def is_unattributed_editorial_copy(article):
    """Reject loaded wording in the outlet's own voice, including article text."""
    if is_unattributed_editorial_headline(article):
        return True
    body = clean(article.get("description", ""))
    if not body:
        return False
    sentences = re.split(r"(?<=[.!?؟۔])\s+|\n+", body)
    for sentence in sentences:
        if any(contains_term(sentence, term) for term in EDITORIALIZED_COPY_TERMS):
            if not _has_clear_attribution(sentence):
                return True
    return False


IRAN_HIGH_IMPACT_TERMS = (
    "کالابرگ", "یارانه", "سبد کالا", "حداقل دستمزد", "حداقل حقوق",
    "حقوق بازنشستگان", "حقوق کارگران", "افزایش حقوق", "افزایش مستمری",
    "مستمری بازنشستگان", "وام ازدواج", "وام فرزندآوری", "وام ودیعه مسکن",
    "وام مسکن", "اجاره بها", "افزایش اجاره", "افزایش قیمت مواد غذایی",
    "افزایش قیمت کالاهای اساسی", "افزایش قیمت نان", "افزایش قیمت گوشت",
    "افزایش قیمت دارو", "بودجه", "نرخ ارز", "قیمت دلار", "تورم",
    "افزایش قیمت بنزین", "قیمت بنزین", "نرخ بنزین", "سهمیه بنزین",
    "قیمت دارو", "کمبود دارو", "قطعی سراسری برق", "قطعی سراسری آب",
    "قطعی سراسری گاز", "قطعی اینترنت", "اختلال اینترنت", "تعطیلی سراسری",
    "قانون جدید", "مصوبه", "تصویب", "استیضاح", "استعفا", "تغییر وزیر",
    "تحریم", "مذاکرات", "جنگ", "حمله", "آتش بس", "زلزله", "سیل",
    "آتش سوزی گسترده", "حادثه مرگبار", "انفجار", "آلودگی شدید",
    "آلودگی هوای تهران", "بحران آب", "کمبود سوخت", "بانک مرکزی",
    "نفت", "صادرات گاز",
    # Major public-health, education, transport, technology and justice events.
    "شیوع بیماری", "همه گیری", "هشدار بهداشتی", "کمبود واکسن",
    "فراخوان دارو", "فراخوان محصول", "تعطیلی سراسری مدارس",
    "تغییر مهم کنکور", "تغییرات کنکور", "حادثه هوایی", "سقوط هواپیما",
    "سانحه قطار", "تصادف زنجیره ای", "حمله سایبری", "نشت اطلاعات",
    "اختلال سراسری اینترنت", "حکم تاریخی دادگاه", "فساد مالی گسترده",
    "تیم ملی", "صعود به جام جهانی", "مدال المپیک", "قهرمانی جهان",
    "فینال جام جهانی", "رکورد جهانی",
    # Broader public-impact events, while still requiring independent coverage.
    "اعتراضات گسترده", "اعتصاب سراسری", "تعطیلی مدارس", "تعطیلی دانشگاه",
    "تغییر ساعات کاری", "افزایش تعرفه", "تعرفه جدید", "محدودیت سراسری",
    "قطعی برق", "کمبود آب", "آلودگی هوا", "افزایش مالیات",
    "مصوبه جدید", "تغییر مقررات", "حادثه بزرگ", "فرود اضطراری",
)
WORLD_HIGH_IMPACT_TERMS = (
    "جنگ", "حمله نظامی", "آتش بس", "زلزله", "سیل", "طوفان", "سونامی",
    "انفجار بزرگ", "بحران جهانی", "انتخابات", "تحریم", "بحران اقتصادی",
    "بانک مرکزی", "نرخ بهره", "قیمت نفت", "بحران انرژی", "قطعی گسترده",
    "کودتا", "ترور", "توافق صلح", "مذاکرات هسته ای", "پناهجویان",
    "disaster", "earthquake", "tsunami", "hurricane", "war", "ceasefire",
    "military attack", "global crisis", "election", "sanctions",
    "central bank", "interest rate", "oil price", "energy crisis",
    "coup", "assassination", "peace deal", "nuclear talks",
    # Major world events beyond conflict and macroeconomics.
    "pandemic", "epidemic", "disease outbreak", "public health emergency",
    "vaccine approval", "major court ruling", "massive data breach",
    "cyberattack", "airline crash", "train derailment", "airport shutdown",
    "national team qualifies", "world championship", "olympic medal",
    "world record", "major product recall", "company bankruptcy",
    "school closure", "education reform",
    # Persian-language equivalents for the expanded world coverage.
    "همه گیری", "شیوع بیماری", "هشدار بهداشتی", "تأیید واکسن",
    "حکم مهم دادگاه", "نشت اطلاعات", "حمله سایبری", "سقوط هواپیما",
    "سانحه قطار", "تعطیلی فرودگاه", "فراخوان گسترده محصول",
    "صعود به جام جهانی", "جام جهانی", "قهرمانی جهان", "مدال المپیک", "رکورد جهانی",
    "اصلاحات آموزشی", "اعتراضات گسترده", "اعتصاب سراسری",
    "تعطیلی مدارس", "تعطیلی دانشگاه", "افزایش تعرفه", "تعرفه جدید",
    "محدودیت سراسری", "قطعی برق", "کمبود آب", "آلودگی هوا",
    "اعتصاب کارکنان", "اعتصاب کارگران", "تصمیم بانک مرکزی",
    "افزایش نرخ بهره", "کاهش نرخ بهره", "افزایش قیمت نفت",
)


def is_high_impact_article(article):
    """Keep only stories with a plausible, substantial public consequence."""
    text = norm(article.get("title", "") + " " + article.get("description", ""))
    terms = IRAN_HIGH_IMPACT_TERMS if is_iran_article(article) else WORLD_HIGH_IMPACT_TERMS
    return any(contains_term(text, term) for term in terms)


def _publisher_family(article):
    publisher = norm(article.get("publisher", ""))
    state_outlets = (
        "irna", "خبرگزاری ایرنا", "irib", "صدا و سیما", "yjc",
        "باشگاه خبرنگاران", "tasnim", "خبرگزاری تسنیم", "fars news",
        "خبرگزاری فارس", "press tv", "mehr news", "خبرگزاری مهر",
    )
    if any(alias in publisher for alias in state_outlets):
        return "iran_state_media"
    if publisher:
        return publisher
    host = urlparse(article.get("url", "")).netloc.lower().removeprefix("www.")
    return host


def _same_reported_event(left, right):
    # Publisher feeds often classify the same event under different sections.
    # Compare the actual headlines rather than requiring identical categories.
    left_title, right_title = norm(left.get("title", "")), norm(right.get("title", ""))
    if not left_title or not right_title:
        return False
    if SequenceMatcher(None, left_title, right_title).ratio() >= 0.70:
        return True
    left_tokens, right_tokens = set(left_title.split()), set(right_title.split())
    shared = left_tokens & right_tokens
    union = left_tokens | right_tokens
    return len(shared) >= 3 and bool(union) and len(shared) / len(union) >= 0.45


def corroborating_publishers(article, candidates):
    """Count distinct publisher families reporting the same event, not RSS copies."""
    publishers = {_publisher_family(article)}
    for other in candidates:
        if other is article or not _same_reported_event(article, other):
            continue
        left_date, right_date = article.get("date"), other.get("date")
        if left_date and right_date and abs((left_date - right_date).total_seconds()) > 36 * 3600:
            continue
        family = _publisher_family(other)
        if family:
            publishers.add(family)
    return sorted(publishers)


REQUIRES_CORROBORATION_TERMS = (
    "جنگ", "حمله نظامی", "حمله موشکی", "حمله پهپادی", "درگیری مسلحانه",
    "کشته", "قربانی", "تلفات", "ترور", "انفجار", "بمب گذاری",
    "زلزله", "سیل", "سونامی", "آتش سوزی گسترده", "سقوط هواپیما",
    "شیوع بیماری", "همه گیری", "اتهام", "بازداشت", "سرکوب",
    "کودتا", "تحریم جدید", "مذاکرات هسته ای",
    "war", "military attack", "missile strike", "drone strike",
    "armed clash", "killed", "casualties", "assassination", "explosion",
    "earthquake", "flood", "tsunami", "wildfire", "plane crash",
    "disease outbreak", "pandemic", "allegation", "arrest", "coup",
    "new sanctions", "nuclear talks",
)


def passes_editorial_gate(article, candidates):
    """Allow one trusted report for routine public-interest news; keep sensitive claims corroborated."""
    if not is_high_impact_article(article):
        return False, "low public impact"
    if is_unattributed_editorial_copy(article):
        return False, "unattributed editorial wording"
    sources = corroborating_publishers(article, candidates)
    text = norm(article.get("title", "") + " " + article.get("description", ""))
    needs_two_sources = any(contains_term(text, term) for term in REQUIRES_CORROBORATION_TERMS)
    if not sources:
        return False, "missing publisher identity"
    if needs_two_sources and len(sources) < 2:
        return False, "sensitive story needs a second independent publisher"
    article["_corroborating_publishers"] = sources
    article["_source_count"] = len(sources)
    if len(sources) < 2:
        print("EDITORIAL NOTE: single-source publication allowed for routine public-interest story:", article.get("title", "")[:120])
    return True, "passed"


def score(article):
    text = norm(article["title"] + " " + article["description"])
    title = norm(article["title"])
    if any(norm(term) in text for term in LOW_VALUE) or len(title) < 12:
        return -100
    if not trusted_url(article["url"], article["publisher"]):
        return -100
    if is_unattributed_editorial_copy(article):
        return -100

    category = category_for(article)
    if TEMPORARY_REVIEW_MODE:
        # Temporary visual review: no political, security, economic or Iran
        # category receives an artificial ranking advantage.
        points = 5
    else:
        points = 3
        if category in PRIORITY_CATEGORIES:
            points += 4
        elif category in ("سلامت و آموزش", "فناوری و علم", "علم و فضا",
                          "فناوری و اینترنت", "محیط زیست و طبیعت",
                          "ورزش", "هنر و سرگرمی"):
            points += 2
        else:
            points += 1
        if is_livelihood_article(article):
            points += 3
        elif is_iran_article(article):
            points += 2

    if len(article["description"]) >= 100:
        points += 1
    if article["date"]:
        age = max(0, (now_utc() - article["date"]).total_seconds() / 3600)
        points += max(0, 3 - age / 12)
    return points


def make_caption(title_fa, detail_fa, article, points):
    """Build one compact, neutral, self-contained Persian Telegram post."""
    title_fa = clean(title_fa).strip(" -|")
    title_fa = re.sub(r"(?:\.{2,}|…+)\s*$", "", title_fa).strip()
    detail_fa = sanitize_article_text(detail_fa)
    if not title_fa:
        title_fa = clean(article["title"])
    if len(title_fa) > 180:
        title_fa = title_fa[:180].rsplit(" ", 1)[0].rstrip(" ،؛:—-")

    if not detail_fa or norm(detail_fa) == norm(title_fa):
        detail_fa = ""
    if detail_fa:
        detail_fa = re.sub(
            r"^(جزئیات|خلاصه خبر|چه اتفاقی افتاده است)\s*[:：-]\s*",
            "", detail_fa, flags=re.I
        )
        detail_fa = re.sub(r"\s+", " ", detail_fa).strip()

    footer = "<i>نبض ترند | @TrendPulseFarsi</i>"

    def render(body):
        parts = [f"<b>{html.escape(title_fa)}</b>"]
        if body:
            parts.append(html.escape(body))
        parts.append(footer)
        return "\n\n".join(parts)

    # Telegram photo captions are limited to 1024 characters. Keep every
    # element in one message and leave a safety margin for HTML/entities.
    caption = render(detail_fa)
    limit = 950
    if len(caption) > limit and detail_fa:
        low, high = 0, len(detail_fa)
        while low < high:
            middle = (low + high + 1) // 2
            candidate = detail_fa[:middle].rsplit(" ", 1)[0].rstrip(" ،؛:—-")
            if candidate and len(render(candidate + "…")) <= limit:
                low = middle
            else:
                high = middle - 1

        clipped = detail_fa[:low].rsplit(" ", 1)[0].rstrip(" ،؛:—-")
        if clipped:
            # Prefer a complete sentence whenever one fits in the available space.
            boundaries = [
                match.end() for match in re.finditer(r"[.!?؟۔]\s+", clipped)
            ]
            if boundaries:
                clipped = clipped[:boundaries[-1]].strip()
            caption = render(clipped + ("…" if len(clipped) < len(detail_fa) else ""))
        else:
            caption = render("")

    return caption


def telegram_send(token, chat_id, caption, image_url=None, video_url=None):
    """Send video/photo and its complete caption as exactly one Telegram message."""
    base = f"https://api.telegram.org/bot{token}/"

    if video_url and is_direct_mp4(video_url):
        try:
            response = SESSION.post(base + "sendVideo", data={
                "chat_id": chat_id, "video": video_url,
                "caption": caption, "parse_mode": "HTML",
                "supports_streaming": "true",
            }, timeout=45)
            if response.ok and response.json().get("ok"):
                return True
            print("INFO: video send failed; trying photo/text fallback:", response.text[:250])
        except Exception as exc:
            print("INFO: video send exception; trying photo/text fallback:", exc)

    if image_url:
        try:
            response = SESSION.post(base + "sendPhoto", data={
                "chat_id": chat_id, "photo": image_url,
                "caption": caption, "parse_mode": "HTML",
            }, timeout=30)
            if response.ok and response.json().get("ok"):
                return True
            print("INFO: photo send failed; falling back to one text post:", response.text[:250])
        except Exception as exc:
            print("INFO: photo send exception; falling back to one text post:", exc)

    response = SESSION.post(base + "sendMessage", data={
        "chat_id": chat_id, "text": caption, "parse_mode": "HTML",
        "disable_web_page_preview": "true",
    }, timeout=30)
    response.raise_for_status()
    if not response.json().get("ok"):
        raise RuntimeError("Telegram rejected message: " + response.text[:250])
    return True


def main():
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        raise RuntimeError("TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID must be configured.")
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    state = load_state()
    published = state.setdefault("published", {})
    seen = state.setdefault("seen", {})
    current_time = now_utc()
    cutoff = current_time - timedelta(days=int(config.get("deduplication_days", 30)))
    retained = {}
    for key, value in published.items():
        try:
            stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            if stamp >= cutoff:
                retained[key] = value
        except Exception:
            continue
    published.clear()
    published.update(retained)
    state["_legacy_records"] = {
        key: value for key, value in state.get("_legacy_records", {}).items()
        if key in retained
    }
    history_cutoff = current_time - timedelta(days=int(config.get("deduplication_days", 30)))
    state["story_history"] = [
        item for item in state.get("story_history", [])
        if isinstance(item, dict) and item.get("title")
        and _history_is_recent(item.get("at"), history_cutoff)
    ][-500:]
    state["image_history"] = [
        item for item in state.get("image_history", [])
        if isinstance(item, dict) and item.get("key")
        and _history_is_recent(item.get("at"), history_cutoff)
    ][-500:]
    seen_cutoff = current_time - SEEN_RETENTION
    retained_seen = {}
    for key, stamp in seen.items():
        if not isinstance(stamp, str):
            continue
        try:
            seen_at = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
            if seen_at.tzinfo is None:
                seen_at = seen_at.replace(tzinfo=timezone.utc)
            if seen_at >= seen_cutoff:
                retained_seen[key] = stamp
        except ValueError:
            continue
    seen = retained_seen
    state["seen"] = seen

    candidates = []
    for group in SEARCHES:
        try:
            candidates.extend(fetch_google(group))
            print("Collected Google News group:", group[0])
        except Exception as exc:
            print("INFO: Google News group failed:", group[0], exc)
    candidates.extend(fetch_direct())

    unique = {}
    story_history = state.setdefault("story_history", [])
    image_history = state.setdefault("image_history", [])
    for article in candidates:
        key = article_key(article)
        if key in published or key in seen:
            continue
        if same_story(article.get("title", ""), story_history, article.get("url")):
            print("DUPLICATE STORY BLOCKED (published history):", article.get("title", "")[:120])
            continue
        article_date = article.get("date")
        # Require a verifiable publication date and ignore stale RSS backlog.
        if not article_date or current_time - article_date > MAX_ARTICLE_AGE:
            continue
        if article_date > current_time + timedelta(hours=2):
            continue
        if not is_readable_persian(article.get("title", ""), min_persian=0.50):
            continue
        if is_duplicate_in_batch(article, unique.values()):
            print("DUPLICATE STORY BLOCKED (same run):", article.get("title", "")[:120])
            continue
        old = unique.get(key)
        if old is None:
            unique[key] = article
        else:
            # Preserve corroboration evidence even when the fuller RSS copy wins.
            merged_sources = sorted(
                set(old.get("_corroborating_publishers", []))
                | set(article.get("_corroborating_publishers", []))
            )
            if len(article["description"]) > len(old["description"]):
                article["_corroborating_publishers"] = merged_sources
                article["_source_count"] = len(merged_sources)
                unique[key] = article
            else:
                old["_corroborating_publishers"] = merged_sources
                old["_source_count"] = len(merged_sources)

    editorial_eligible = []
    gate_reasons = Counter()
    for article in unique.values():
        passed, reason = passes_editorial_gate(article, candidates)
        if passed:
            editorial_eligible.append(article)
        else:
            gate_reasons[reason] += 1
    print(
        "EDITORIAL GATE: passed", len(editorial_eligible),
        "| rejected:", ", ".join(f"{reason}={count}" for reason, count in sorted(gate_reasons.items()))
    )

    ranked = sorted(
        ((score(article), article) for article in editorial_eligible),
        key=lambda pair: (pair[0], pair[1]["date"] or datetime.min.replace(tzinfo=timezone.utc)),
        reverse=True,
    )
    eligible = [(points, article) for points, article in ranked if points >= MIN_PUBLISH_SCORE]
    rejected = [article for points, article in ranked if points < MIN_PUBLISH_SCORE]
    reject_short = sum(1 for article in rejected if len(norm(article.get("title", ""))) < 12)
    reject_low_value = sum(
        1 for article in rejected
        if any(norm(term) in norm(article.get("title", "") + " " + article.get("description", ""))
               for term in LOW_VALUE)
    )
    reject_untrusted = sum(1 for article in rejected if not trusted_url(article["url"], article["publisher"]))
    print(
        f"SCORE FILTER: below threshold {len(rejected)} | "
        f"short title {reject_short} | low-value {reject_low_value} | "
        f"untrusted publisher {reject_untrusted}"
    )
    # Strict editorial mode is active: high-impact stories only, neutral copy,
    # and at least two distinct publisher families before selection.
    mix_history = state.setdefault("mix_history", [])
    # No artificial per-run post cap: publish every fresh story that passes
    # the editorial, quality, and rolling mix checks.
    selected = select_articles_for_run(
        eligible, mix_history, len(eligible)
    )
    recent_mix = mix_history[-20:]
    mix_total = len(recent_mix)
    iran_total = sum(1 for item in recent_mix if item.get("iran"))
    livelihood_total = sum(1 for item in recent_mix if item.get("livelihood"))
    print(
        f"MIX STATUS: Iran {iran_total}/{mix_total} | "
        f"livelihood {livelihood_total}/{mix_total}"
    )
    print(
        f"Candidates: {len(candidates)} | unique fresh: {len(unique)} | "
        f"eligible: {len(eligible)} | selected: {len(selected)}"
    )

    sent = 0
    for points, article in selected:
        body, page_image, page_video = article_details(article["url"])
        detail_source = complete_detail(body) or complete_detail(article["description"])
        if not has_clear_story(article["title"], detail_source):
            seen[article_key(article)] = current_time.isoformat()
            print("SKIPPED: headline and available detail do not explain a clear story:", article["title"][:120])
            continue
        # Use native Persian editorial copy only. Never publish machine translation.
        title_fa = clean(article["title"])
        if not is_readable_persian(title_fa, min_persian=0.50):
            seen[article_key(article)] = current_time.isoformat()
            print("SKIPPED: source headline is not readable Persian:", article["title"][:120])
            continue

        detail_fa = complete_detail(detail_source) if detail_source and is_readable_persian(
            detail_source, min_persian=0.50
        ) else ""
        if not has_clear_story(title_fa, detail_fa):
            # A clear translated headline can stand alone; never invent filler text.
            if not has_clear_story(title_fa, ""):
                seen[article_key(article)] = current_time.isoformat()
                print("SKIPPED: translated item remains ambiguous:", article["title"][:120])
                continue
            detail_fa = ""
        category = category_for(article)
        caption = make_caption(title_fa, detail_fa, article, points)
        text_for_image = norm(article["title"] + " " + article["description"])
        image = article["image"] or page_image
        candidate_image_key = image_key(image)
        if candidate_image_key and any(item.get("key") == candidate_image_key for item in image_history):
            print("REUSED IMAGE BLOCKED; publishing story without photo:", article["title"][:100])
            image = None
            candidate_image_key = ""
        video = article.get("video") or page_video
        image_worthy = (
            category == "جنگ و امنیت"
            or any(norm(term) in text_for_image for term in IMAGE_PRIORITY)
        )
        if not image_worthy:
            image = None
        try:
            telegram_send(token, chat_id, caption, image, video)
            published[article_key(article)] = now_utc().isoformat()
            published_at = now_utc().isoformat()
            story_history.append({
                "title": clean(title_fa),
                "url_key": article_url_key(article.get("url")),
                "at": published_at,
            })
            story_history = story_history[-500:]
            state["story_history"] = story_history
            if image and candidate_image_key:
                image_history.append({"key": candidate_image_key, "at": published_at})
                image_history = image_history[-500:]
                state["image_history"] = image_history
            mix_history.append({
                "at": now_utc().isoformat(),
                "iran": is_iran_article(article),
                "livelihood": is_livelihood_article(article),
                "publisher": article.get("publisher", ""),
            })
            mix_history = mix_history[-20:]
            state["mix_history"] = mix_history
            seen.pop(article_key(article), None)
            save_state(state)
            sent += 1
            print(
                "PUBLISHED:", clean(title_fa)[:100],
                "| Iran:", is_iran_article(article),
                "| livelihood:", is_livelihood_article(article),
                "| category:", category,
                "| publisher:", article["publisher"],
                "| corroborating sources:", ", ".join(article.get("_corroborating_publishers", [])),
                "| score:", round(points, 2),
                "| image:", bool(image),
                "| video:", bool(video),
            )
        except Exception as exc:
            print("ERROR: Telegram publish failed:", exc)
            break

    if sent == 0:
        print("No eligible fresh story this run; no filler post was sent.")
    save_state(state)
    print("Published this run:", sent)


if __name__ == "__main__":
    main()

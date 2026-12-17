# -*- coding: utf-8 -*-
"""Trend Pulse: multi-source Persian news monitor for Telegram.

Free RSS-based discovery. Google Trends is an optional popularity signal only.
The bot deliberately skips stories that lack fresh, corroborated, useful detail.
"""

import hashlib
import html
import io
import json
import os
import re
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote_plus, urlparse

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "config.json"
STATE_PATH = ROOT / "data" / "published.json"
TRENDS_URL = "https://trends.google.com/trending/rss"
GOOGLE_NEWS_RSS = "https://news.google.com/rss/search"
DIRECT_RSS_FEEDS = [
    ("BBC World", "https://feeds.bbci.co.uk/news/world/rss.xml"),
    ("BBC Business", "https://feeds.bbci.co.uk/news/business/rss.xml"),
    ("DW World", "https://rss.dw.com/rdf/rss-en-world"),
    ("France 24", "https://www.france24.com/en/rss"),
    ("Al Jazeera", "https://www.aljazeera.com/xml/rss/all.xml"),
    ("NPR News", "https://feeds.npr.org/1001/rss.xml"),
]
TRANSLATE_URL = "https://translate.googleapis.com/translate_a/single"

SESSION = requests.Session()
_RETRY = Retry(
    total=3, connect=3, read=2, backoff_factor=1,
    status_forcelist=(429, 500, 502, 503, 504),
    allowed_methods=frozenset(("GET",)),
)
SESSION.mount("https://", HTTPAdapter(max_retries=_RETRY))
SESSION.headers.update({
    "User-Agent": "Mozilla/5.0 (compatible; TrendPulseFarsi/4.0; +https://t.me/TrendPulseFarsi)",
    "Accept-Language": "fa,en;q=0.8",
})

# A source must be a real publisher, not Google News itself.
PUBLISHER_ALIASES = {
    "reuters": "reuters.com", "associated press": "apnews.com", "ap news": "apnews.com",
    "bbc": "bbc.co.uk", "bbc news": "bbc.co.uk", "bbc persian": "bbc.co.uk",
    "dw": "dw.com", "deutsche welle": "dw.com", "france 24": "france24.com",
    "al jazeera": "aljazeera.com", "the guardian": "theguardian.com",
    "npr": "npr.org", "cnn": "cnn.com", "bloomberg": "bloomberg.com",
    "financial times": "ft.com", "iran international": "iranintl.com",
    "radio farda": "radiofarda.com", "irna": "irna.ir", "isna": "isna.ir",
    "mehr news": "mehrnews.com", "tasnim": "tasnimnews.com", "fars": "farsnews.ir",
}

TRUSTED_DOMAINS = {
    "reuters.com", "apnews.com", "bbc.com", "bbc.co.uk", "dw.com",
    "france24.com", "aljazeera.com", "theguardian.com", "npr.org",
    "pbs.org", "cnn.com", "nytimes.com", "washingtonpost.com",
    "abc.net.au", "thehindu.com", "indianexpress.com", "japantimes.co.jp",
    "cbc.ca", "euronews.com", "bloomberg.com", "ft.com",
    "irna.ir", "isna.ir", "mehrnews.com", "tasnimnews.com",
    "farsnews.ir", "ilna.ir", "iribnews.ir", "hamshahrionline.ir",
    "khabaronline.ir", "sharghdaily.com", "bbc persian", "iranintl.com",
    "radiofarda.com", "voa.com", "voanews.com",
}

# Broad topic buckets: a candidate still needs corroboration, freshness and detail.
QUERY_GROUPS = [
    {
        "name": "ایران و تحولات داخلی",
        "query": '(ایران OR تهران) (دولت OR مجلس OR اقتصاد OR بحران OR حادثه OR تصمیم OR اعتراض OR حمله OR زلزله OR آتش سوزی) when:24h',
        "hl": "fa", "gl": "IR", "ceid": "IR:fa", "base": 2,
    },
    {
        "name": "جهان و امنیت به فارسی",
        "query": '(جنگ OR حمله OR انفجار OR آتش بس OR موشک OR درگیری OR زلزله OR سیل OR بحران OR تحریم) when:24h',
        "hl": "fa", "gl": "IR", "ceid": "IR:fa", "base": 3,
    },
    {
        "name": "اقتصاد و انرژی به فارسی",
        "query": '(اقتصاد OR تورم OR نفت OR گاز OR برق OR بازار OR تحریم OR بانک مرکزی) when:24h',
        "hl": "fa", "gl": "IR", "ceid": "IR:fa", "base": 2,
    },
    {
        "name": "خبرهای جهانی - نسخه بین‌المللی",
        "query": '(breaking news OR war OR attack OR strike OR ceasefire OR earthquake OR flood OR election OR government OR economy OR oil OR energy OR sanctions) when:24h',
        "hl": "en-US", "gl": "US", "ceid": "US:en", "base": 3,
    },
    {
        "name": "آسیا و اقیانوسیه",
        "query": '(China OR Taiwan OR Japan OR Korea OR India OR Pakistan OR Bangladesh OR Indonesia OR Australia) (attack OR conflict OR earthquake OR election OR government OR crisis OR economy OR disaster OR sanctions) when:24h',
        "hl": "en", "gl": "SG", "ceid": "SG:en", "base": 3,
    },
    {
        "name": "اروپا و اوراسیا",
        "query": '(Ukraine OR Russia OR Europe OR NATO OR Turkey OR Caucasus) (war OR attack OR strike OR ceasefire OR election OR government OR energy OR crisis OR sanctions) when:24h',
        "hl": "en", "gl": "GB", "ceid": "GB:en", "base": 3,
    },
    {
        "name": "خاورمیانه و شمال آفریقا",
        "query": '(Middle East OR Gaza OR Israel OR Palestine OR Lebanon OR Syria OR Iraq OR Yemen OR Iran OR Saudi Arabia) (war OR attack OR strike OR ceasefire OR explosion OR crisis OR oil OR election) when:24h',
        "hl": "en", "gl": "AE", "ceid": "AE:en", "base": 3,
    },
    {
        "name": "آفریقا",
        "query": '(Africa OR Sudan OR Ethiopia OR Nigeria OR Congo OR Somalia OR South Africa OR Sahel) (conflict OR attack OR coup OR election OR earthquake OR flood OR crisis OR government) when:24h',
        "hl": "en", "gl": "ZA", "ceid": "ZA:en", "base": 2,
    },
    {
        "name": "آمریکای لاتین",
        "query": '(Latin America OR Brazil OR Mexico OR Argentina OR Colombia OR Venezuela OR Chile) (election OR protest OR violence OR earthquake OR flood OR crisis OR economy OR government) when:24h',
        "hl": "en", "gl": "BR", "ceid": "BR:en", "base": 2,
    },
    {
        "name": "فناوری و علم",
        "query": '(هوش مصنوعی OR فناوری OR اینترنت OR ماهواره OR فضا OR ربات OR تراشه OR امنیت سایبری OR AI OR technology OR space OR science OR cybersecurity) (اعلام OR معرفی OR کشف OR پرتاب OR اختلال OR حمله OR launch OR discovery OR outage OR breach) when:24h',
        "hl": "fa", "gl": "IR", "ceid": "IR:fa", "base": 2,
    },
    {
        "name": "سینما، فرهنگ و چهره‌ها",
        "query": '(سینما OR فیلم OR سریال OR بازیگر OR جشنواره OR موسیقی OR Hollywood OR actor OR film OR movie OR series) (خبر OR اعلام OR انتخاب OR حضور OR قرارداد OR واکنش OR معرفی OR trailer OR cast OR announced) when:24h',
        "hl": "en", "gl": "US", "ceid": "US:en", "base": 1,
    },
    {
        "name": "ورزش و رویدادهای پرمخاطب",
        "query": '(فوتبال OR لیگ قهرمانان OR جام جهانی OR NBA OR tennis OR Formula 1) (فینال OR قهرمانی OR انتقال OR محرومیت OR نتیجه OR رکورد OR injury OR final) when:24h',
        "hl": "fa", "gl": "IR", "ceid": "IR:fa", "base": 1,
    },
]

IMPORTANT_TERMS = [
    "جنگ", "حمله", "موشک", "انفجار", "کشته", "مجروح", "زلزله", "سیل", "آتش سوزی",
    "آتش بس", "حمله هوایی", "تحریم", "قطع برق", "قطع گاز", "اینترنت", "بحران",
    "رئیس جمهور", "دولت", "مجلس", "بانک مرکزی", "تورم", "نفت", "گاز", "انتخابات",
    "war", "attack", "strike", "missile", "explosion", "killed", "injured", "earthquake",
    "flood", "fire", "ceasefire", "sanctions", "outage", "crisis", "president", "election",
    "central bank", "inflation", "oil", "gas", "emergency",
]
LOW_VALUE_TERMS = [
    "تولد", "زادروز", "بیوگرافی", "زندگی نامه", "عکس جدید", "استایل", "حواشی زرد",
    "فال", "جوک", "تبریک", "دانلود آهنگ", "ترانه", "گالری عکس", "شایعه", "شایعات",
    "birthday", "horoscope", "gossip", "rumor", "rumour", "photo gallery", "lyrics",
]

IMAGE_PRIORITY_TERMS = [
    "جنگ", "حمله", "انفجار", "زلزله", "سیل", "آتش سوزی", "آتش بس", "درگیری",
    "انتخابات", "رئیس جمهور", "دولت", "مجلس", "تصمیم مهم", "تحریم", "قطع برق",
    "قطع اینترنت", "بحران", "فاجعه", "قهرمانی", "فینال", "رکورد جهانی", "پرتاب",
    "کشف علمی", "هوش مصنوعی", "عرضه محصول", "war", "attack", "explosion", "earthquake",
    "flood", "fire", "ceasefire", "conflict", "election", "president", "government",
    "sanctions", "crisis", "championship", "final", "world record", "launch", "breakthrough",
]

PERSIAN_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")


def utcnow():
    return datetime.now(timezone.utc)


def clean_text(value):
    value = html.unescape(re.sub(r"<[^>]+>", " ", value or ""))
    return re.sub(r"\s+", " ", value).strip()


def normalize(value):
    value = (value or "").casefold().translate(PERSIAN_DIGITS)
    value = value.replace("ي", "ی").replace("ك", "ک").replace("ۀ", "ه")
    value = re.sub(r"[\u200c\s]+", " ", value)
    value = re.sub(r"[^\w\u0600-\u06ff ]", "", value)
    return value.strip()


def words(value):
    stop = {"برای", "درباره", "بعد", "قبل", "امروز", "دیروز", "اعلام", "کرد", "شد", "شود",
            "the", "and", "for", "with", "from", "after", "before", "that", "this", "has", "have"}
    return {w for w in normalize(value).split() if len(w) > 2 and w not in stop}


def stable_key(value):
    return hashlib.sha256(normalize(value).encode("utf-8")).hexdigest()


def parse_date(raw):
    try:
        dt = parsedate_to_datetime(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def load_json(path, default):
    try:
        with path.open("r", encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return default


def atomic_save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(dir=str(path.parent), prefix="state-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2, sort_keys=True)
            f.write("\n")
        os.replace(temp_name, path)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)


def xml_child(item, wanted):
    for child in list(item):
        if child.tag.rsplit("}", 1)[-1] == wanted:
            return child.text or ""
    return ""


def publisher_for(item, title, link):
    for node in item.iter():
        if node.tag.rsplit("}", 1)[-1] == "source":
            name = clean_text(node.text or "")
            if name:
                return name
    # Google News titles commonly end with " - Publisher".
    match = re.search(r"\s[-–|]\s([^\-–|]{2,65})$", title)
    if match:
        return match.group(1).strip()
    host = urlparse(link).netloc.lower().removeprefix("www.")
    return host or "منبع نامشخص"


def domain_for(link, publisher):
    host = urlparse(link or "").netloc.lower().removeprefix("www.")
    if host and "news.google." not in host:
        return host
    p = normalize(publisher)
    for alias, canonical in PUBLISHER_ALIASES.items():
        if normalize(alias) in p:
            return canonical
    # Keep an unknown publisher label distinct, but it will not pass trusted-source checks.
    return p


def is_trusted(publisher, domain):
    hay = (publisher + " " + domain).lower()
    return any(d in hay for d in TRUSTED_DOMAINS) or domain in PUBLISHER_ALIASES.values()


class ArticleTextParser(HTMLParser):
    """Small stdlib extractor; keeps paragraph text and ignores navigation/script."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip_depth = 0
        self.in_p = 0
        self.parts = []
        self.current = []
        self.meta = {}
        self.image_candidates = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in ("script", "style", "nav", "footer", "header", "aside", "noscript"):
            self.skip_depth += 1
        if tag == "meta":
            key = attrs.get("property") or attrs.get("name")
            if key and attrs.get("content"):
                self.meta[key.lower()] = attrs["content"]
                if key.lower() in ("og:image", "og:image:url", "twitter:image", "twitter:image:src"):
                    self.image_candidates.append(attrs["content"])
        if tag == "img" and self.skip_depth == 0:
            candidate = attrs.get("src") or attrs.get("data-src") or attrs.get("data-original")
            if candidate:
                self.image_candidates.append(candidate)
        if tag == "p" and self.skip_depth == 0:
            self.in_p += 1
            self.current = []

    def handle_endtag(self, tag):
        if tag in ("script", "style", "nav", "footer", "header", "aside", "noscript") and self.skip_depth:
            self.skip_depth -= 1
        if tag == "p" and self.in_p:
            text = clean_text(" ".join(self.current))
            if len(text) > 45:
                self.parts.append(text)
            self.in_p = 0
            self.current = []

    def handle_data(self, data):
        if self.skip_depth == 0 and self.in_p:
            self.current.append(data)


def usable_image_url(value):
    value = html.unescape((value or "").strip())
    if value.startswith("//"):
        value = "https:" + value
    if not value.startswith(("https://", "http://")):
        return None
    low = value.lower()
    if any(term in low for term in ("logo", "avatar", "icon", "sprite", "favicon", "tracking", "pixel")):
        return None
    if low.endswith((".svg", ".gif")):
        return None
    return value


def rss_image(item):
    """Read common RSS media/enclosure image fields without assuming a feed format."""
    candidates = []
    for node in item.iter():
        tag = node.tag.rsplit("}", 1)[-1].lower()
        if tag in ("content", "thumbnail", "enclosure"):
            url = node.attrib.get("url") or node.attrib.get("href")
            mime = (node.attrib.get("type") or "").lower()
            if url and (not mime or mime.startswith("image/")):
                candidates.append(url)
        if tag in ("description", "encoded") and node.text:
            candidates.extend(re.findall(r'<img[^>]+(?:src|data-src)=["\']([^"\']+)', node.text, re.I))
    for candidate in candidates:
        valid = usable_image_url(candidate)
        if valid:
            return valid
    return None


def article_details(url):
    if not url or not url.startswith("http"):
        return "", None
    try:
        response = SESSION.get(url, timeout=16, allow_redirects=True)
        response.raise_for_status()
        parser = ArticleTextParser()
        parser.feed(response.text[:1000000])
        description = clean_text(parser.meta.get("og:description") or parser.meta.get("description") or "")
        paragraphs = " ".join(parser.parts[:10])
        body = paragraphs if len(paragraphs) > len(description) else description
        candidates = list(parser.image_candidates)
        for key in ("og:image", "og:image:url", "twitter:image", "twitter:image:src"):
            if parser.meta.get(key):
                candidates.append(parser.meta[key])
        image = next((u for u in (usable_image_url(x) for x in candidates) if u), None)
        return body[:6500], image
    except Exception as exc:
        print(f"INFO: article extraction skipped: {exc}")
        return "", None


def fetch_google_news(group, limit=18):
    params = {
        "q": group["query"], "hl": group["hl"], "gl": group["gl"], "ceid": group["ceid"],
    }
    response = SESSION.get(GOOGLE_NEWS_RSS, params=params, timeout=24)
    response.raise_for_status()
    root = ET.fromstring(response.content)
    found = []
    now = utcnow()
    for item in root.findall(".//item")[:limit]:
        raw_title = clean_text(xml_child(item, "title"))
        link = clean_text(xml_child(item, "link"))
        description = clean_text(xml_child(item, "description"))
        pub = parse_date(xml_child(item, "pubDate"))
        if not raw_title or not link:
            continue
        if pub and (now - pub) > timedelta(hours=30):
            continue
        if pub and pub > now + timedelta(hours=2):
            continue
        publisher = publisher_for(item, raw_title, link)
        # Strip the trailing publisher label from headline, but preserve it as metadata.
        title = re.sub(r"\s[-–|]\s[^\-–|]{2,65}$", "", raw_title).strip()
        found.append({
            "title": title, "raw_title": raw_title, "description": description,
            "url": link, "date": pub, "publisher": publisher,
            "domain": domain_for(link, publisher), "group": group["name"],
            "base": group["base"], "image": rss_image(item), "full_text": "",
        })
    return found


def fetch_direct_rss():
    found = []
    now = utcnow()
    for publisher, feed_url in DIRECT_RSS_FEEDS:
        try:
            response = SESSION.get(feed_url, timeout=18)
            response.raise_for_status()
            root = ET.fromstring(response.content)
            for item in root.findall(".//item")[:25]:
                title = clean_text(xml_child(item, "title"))
                link = clean_text(xml_child(item, "link"))
                description = clean_text(xml_child(item, "description"))
                pub = parse_date(xml_child(item, "pubDate"))
                if not title or not link:
                    continue
                if pub and ((now - pub) > timedelta(hours=30) or pub > now + timedelta(hours=2)):
                    continue
                host = urlparse(link).netloc.lower().removeprefix("www.")
                found.append({
                    "title": title, "raw_title": title, "description": description,
                    "url": link, "date": pub, "publisher": publisher,
                    "domain": host or publisher.lower(), "group": "خبرگزاری‌های مستقیم",
                    "base": 2, "image": rss_image(item), "full_text": "",
                })
            print(f"Collected direct RSS: {publisher}")
        except Exception as exc:
            print(f"INFO: direct RSS unavailable ({publisher}): {exc}")
    return found


def fetch_trend_titles(countries):
    titles = []
    for country in countries:
        try:
            r = SESSION.get(TRENDS_URL, params={"geo": country.get("geo", "IR")}, timeout=15)
            r.raise_for_status()
            root = ET.fromstring(r.content)
            for item in root.findall(".//item")[:20]:
                title = clean_text(xml_child(item, "title"))
                if title:
                    titles.append(title)
        except Exception as exc:
            print(f"INFO: Trends signal unavailable for {country.get('geo')}: {exc}")
    return titles


def similar(a, b):
    wa, wb = words(a), words(b)
    if not wa or not wb:
        return 0.0
    return len(wa & wb) / max(1, len(wa | wb))


def cluster_articles(articles):
    clusters = []
    for article in sorted(articles, key=lambda x: x["date"] or datetime.min.replace(tzinfo=timezone.utc), reverse=True):
        match = None
        for cluster in clusters:
            if similar(article["title"], cluster[0]["title"]) >= 0.30:
                match = cluster
                break
        if match is None:
            clusters.append([article])
        else:
            # Keep one item per publisher/domain in a story cluster.
            if article["domain"] not in {x["domain"] for x in match}:
                match.append(article)
    return clusters


def score_cluster(cluster, trend_titles):
    title = cluster[0]["title"]
    joined = " ".join([x["title"] + " " + x["description"] for x in cluster])
    n = normalize(joined)
    if any(normalize(term) in n for term in LOW_VALUE_TERMS):
        return -100
    domains = {x["domain"] for x in cluster if x["domain"]}
    trusted = any(is_trusted(x["publisher"], x["domain"]) for x in cluster)
    # Two distinct publishers are mandatory. One publisher alone is never enough.
    if len(domains) < 2 or not trusted:
        return -100
    # Need usable reporting, not a title-only Google News result.
    useful_descriptions = [x for x in cluster if len(clean_text(x["description"])) >= 65]
    if len(useful_descripti

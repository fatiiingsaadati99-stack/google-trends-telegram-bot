# -*- coding: utf-8 -*-
"""Trend Pulse: Persian news publisher using free RSS sources."""

import hashlib
import html
import json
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
TRANSLATE = "https://translate.googleapis.com/translate_a/single"

FEEDS = [
    ("BBC World", "https://feeds.bbci.co.uk/news/world/rss.xml"),
    ("BBC Business", "https://feeds.bbci.co.uk/news/business/rss.xml"),
    ("DW World", "https://rss.dw.com/rdf/rss-en-world"),
    ("France 24", "https://www.france24.com/en/rss"),
    ("Al Jazeera", "https://www.aljazeera.com/xml/rss/all.xml"),
    ("NPR", "https://feeds.npr.org/1001/rss.xml"),
]
SEARCHES = [
    ("Iran", '(Iran OR Tehran) (government OR economy OR accident OR protest OR earthquake OR internet OR energy) when:24h', "en-US", "US", "US:en"),
    ("Iran Persian", '(ایران OR تهران) (دولت OR اقتصاد OR حادثه OR اعتراض OR زلزله OR اینترنت OR برق OR تورم) when:24h', "fa", "IR", "IR:fa"),
    ("World", '(war OR attack OR explosion OR ceasefire OR earthquake OR flood OR election OR sanctions OR crisis) when:24h', "en-US", "US", "US:en"),
    ("Middle East", '(Gaza OR Israel OR Lebanon OR Syria OR Iraq OR Yemen OR Iran) (war OR attack OR strike OR ceasefire OR explosion OR crisis) when:24h', "en", "AE", "AE:en"),
    ("Technology", '(artificial intelligence OR technology OR space OR science OR cybersecurity OR internet outage) (launch OR discovery OR announcement OR outage OR breach) when:24h', "en", "US", "US:en"),
    ("Economy", '(inflation OR oil OR gas OR electricity OR central bank OR economy OR sanctions) when:24h', "en", "GB", "GB:en"),
    ("Sports", '(football OR tennis OR NBA OR Formula 1) (final OR champion OR transfer OR record OR injury) when:24h', "en", "GB", "GB:en"),
    ("Culture", '(film OR cinema OR actor OR festival OR music) (announced OR selected OR award OR premiere OR controversy) when:24h', "en", "US", "US:en"),
]
TRUSTED = (
    "reuters.com", "apnews.com", "bbc.com", "bbc.co.uk", "dw.com",
    "france24.com", "aljazeera.com", "theguardian.com", "npr.org",
    "pbs.org", "cnn.com", "nytimes.com", "washingtonpost.com",
    "abc.net.au", "thehindu.com", "indianexpress.com", "japantimes.co.jp",
    "cbc.ca", "euronews.com", "bloomberg.com", "ft.com",
    "irna.ir", "isna.ir", "mehrnews.com", "tasnimnews.com",
    "farsnews.ir", "ilna.ir", "iribnews.ir", "hamshahrionline.ir",
    "khabaronline.ir", "sharghdaily.com", "iranintl.com", "radiofarda.com",
    "voanews.com",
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
)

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
    return re.sub(r"\\s+", " ", html.unescape(re.sub(r"<[^>]*>", " ", value or ""))).strip()


def norm(value):
    value = clean(value).casefold().replace("ي", "ی").replace("ك", "ک")
    return re.sub(r"[\\W_]+", " ", value, flags=re.UNICODE).strip()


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
    match = re.search(r"\\s[-–|]\\s([^–|]{2,60})$", title)
    if match:
        return match.group(1).strip()
    return urlparse(url).netloc.lower().removeprefix("www.")


def trusted_url(url, publisher):
    host = urlparse(url).netloc.lower().removeprefix("www.")
    if any(host == d or host.endswith("." + d) for d in TRUSTED):
        return True
    p = norm(publisher)
    aliases = ("bbc", "deutsche welle", "france 24", "al jazeera",
               "associated press", "reuters", "iran international")
    return any(alias in p for alias in aliases)


def image_from_rss(item):
    for node in item.iter():
        tag = node.tag.rsplit("}", 1)[-1].lower()
        if tag in ("thumbnail", "content", "enclosure"):
            url = node.attrib.get("url") or node.attrib.get("href")
            mime = node.attrib.get("type", "")
            if url and (not mime or mime.startswith("image/")) and url.startswith("http"):
                return url
        if tag in ("description", "encoded") and node.text:
            match = re.search(r'<img[^>]+(?:src|data-src)=["\']([^"\']+)', node.text, re.I)
            if match and match.group(1).startswith("http"):
                return match.group(1)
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


def article_details(url):
    try:
        response = SESSION.get(url, timeout=12)
        response.raise_for_status()
        parser = PageParser()
        parser.feed(response.text[:700000])
        description = clean(parser.meta.get("og:description") or parser.meta.get("description") or "")
        body = " ".join(parser.paragraphs[:6])
        text = body if len(body) > len(description) else description
        image = parser.meta.get("og:image") or parser.meta.get("twitter:image")
        if image and image.startswith("//"):
            image = "https:" + image
        if image and not image.startswith("http"):
            image = None
        return text[:3500], image
    except Exception as exc:
        print("INFO: article page unavailable:", exc)
        return "", None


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
        title = re.sub(r"\\s[-–|]\\s[^–|]{2,60}$", "", raw).strip()
        articles.append({
            "title": title, "description": clean(xml_text(item, "description")),
            "url": url, "date": pubdate, "publisher": publisher,
            "image": image_from_rss(item), "group": name,
        })
    return articles


def fetch_direct():
    articles = []
    for publisher, url in FEEDS:
        try:
            response = SESSION.get(url, timeout=15)
            response.raise_for_status()
            root = ET.fromstring(response.content)
            for item in root.findall(".//item")[:20]:
                title = clean(xml_text(item, "title"))
                link = clean(xml_text(item, "link"))
                if not title or not link:
                    continue
                pubdate = parse_date(xml_text(item, "pubDate"))
                if pubdate and now_utc() - pubdate > timedelta(hours=36):
                    continue
                articles.append({
                    "title": title, "description": clean(xml_text(item, "description")),
                    "url": link, "date": pubdate, "publisher": publisher,
                    "image": image_from_rss(item), "group": "خبرگزاری مستقیم",
                })
        except Exception as exc:
            print("INFO: RSS unavailable", publisher, exc)
    return articles


def translate(text):
    text = clean(text)
    if not text:
        return ""
    try:
        response = SESSION.get(TRANSLATE, params={
            "client": "gtx", "sl": "auto", "tl": "fa", "dt": "t", "q": text[:2800]
        }, timeout=15)
        response.raise_for_status()
        data = response.json()
        return "".join(part[0] for part in data[0] if part and part[0]).strip()
    except Exception as exc:
        print("INFO: translation unavailable:", exc)
        return text


def load_state():
    try:
        data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except (OSError, ValueError):
        pass
    return {"published": {}}


def save_state(state):
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=str(STATE_PATH.parent), prefix="state-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(state, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\\n")
        os.replace(temp, STATE_PATH)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def article_key(article):
    return hashlib.sha256(norm(article["title"]).encode("utf-8")).hexdigest()


def score(article):
    text = norm(article["title"] + " " + article["description"])
    if any(norm(term) in text for term in LOW_VALUE) or len(norm(article["title"])) < 12:
        return -100
    if not trusted_url(article["url"], article["publisher"]):
        return -100
    points = 3
    if any(norm(term) in text for term in IMAGE_PRIORITY):
        points += 2
    if len(article["description"]) >= 70:
        points += 2
    if article["date"]:
        age = max(0, (now_utc() - article["date"]).total_seconds() / 3600)
        points += max(0, 3 - age / 12)
    return points


def make_caption(title_fa, detail_fa):
    title_fa = clean(title_fa)
    detail_fa = clean(detail_fa)
    if len(detail_fa) > 700:
        detail_fa = detail_fa[:697].rsplit(" ", 1)[0] + "…"
    if not detail_fa or norm(detail_fa) == norm(title_fa):
        detail_fa = "این خبر در رسانه‌های خبری منتشر شده است؛ جزئیات بیشتر در حال پیگیری است."
    return (f"<b>{html.escape(title_fa)}</b>\\n\\n"
            f"{html.escape(detail_fa)}\\n\\n"
            f"<i>نبض ترند | @TrendPulseFarsi</i>")


def telegram_send(token, chat_id, caption, image_url=None):
    base = f"https://api.telegram.org/bot{token}/"
    if image_url:
        try:
            response = SESSION.post(base + "sendPhoto", data={
                "chat_id": chat_id, "photo": image_url, "caption": caption,
                "parse_mode": "HTML",
            }, timeout=30)
            if response.ok and response.json().get("ok"):
                return True
            print("INFO: photo send failed; trying text:", response.text[:250])
        except Exception as exc:
            print("INFO: photo send exception; trying text:", exc)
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
    max_posts = min(3, max(1, int(os.getenv("MAX_POSTS_PER_RUN", "3"))))
    state = load_state()
    published = state.setdefault("published", {})
    cutoff = now_utc() - timedelta(days=int(config.get("deduplication_days", 30)))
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

    candidates = []
    for group in SEARCHES:
        try:
            candidates.extend(fetch_google(group))
            print("Collected Google News group:", group[0])
        except Exception as exc:
            print("INFO: Google News group failed:", group[0], exc)
    candidates.extend(fetch_direct())

    unique = {}
    for article in candidates:
        key = article_key(article)
        if key in published:
            continue
        old = unique.get(key)
        if old is None or len(article["description"]) > len(old["description"]):
            unique[key] = article

    ranked = sorted(
        ((score(article), article) for article in unique.values()),
        key=lambda pair: (pair[0], pair[1]["date"] or datetime.min.replace(tzinfo=timezone.utc)),
        reverse=True,
    )
    selected = [(points, article) for points, article in ranked if points >= 3][:max_posts]
    print(f"Candidates: {len(candidates)} | unique: {len(unique)} | selected: {len(selected)}")

    sent = 0
    for points, article in selected:
        body, page_image = article_details(article["url"])
        detail_source = body or article["description"]
        translated = translate(article["title"] + ("\\n\\n" + detail_source if detail_source else ""))
        if "\\n\\n" in translated:
            title_fa, detail_fa = translated.split("\\n\\n", 1)
        else:
            title_fa, detail_fa = translated, ""
        caption = make_caption(title_fa, detail_fa)
        text_for_image = norm(article["title"] + " " + article["description"])
        image = article["image"] or page_image
        if not any(norm(term) in text_for_image for term in IMAGE_PRIORITY):
            image = None
        try:
            telegram_send(token, chat_id, caption, image)
            published[article_key(article)] = now_utc().isoformat()
            save_state(state)
            sent += 1
            print("PUBLISHED:", clean(title_fa)[:100], "| score:", round(points, 2), "| image:", bool(image))
            time.sleep(2)
        except Exception as exc:
            print("ERROR: Telegram publish failed:", exc)
            break

    if sent == 0:
        print("No eligible fresh story this run; no filler post was sent.")
    save_state(state)
    print("Published this run:", sent)


if __name__ == "__main__":
    main()

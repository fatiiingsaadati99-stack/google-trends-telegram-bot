import hashlib
import html
import json
import os
import re
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import quote_plus

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "config.json"
STATE_PATH = ROOT / "data" / "published.json"
QUEUE_PATH = ROOT / "data" / "pending.json"
TRENDS_URL = "https://trends.google.com/trending/rss"
NEWS_RSS = "https://news.google.com/rss/search"
WIKI_API = "https://fa.wikipedia.org/w/api.php"
SESSION = requests.Session()
retry = Retry(total=3, connect=3, read=2, backoff_factor=1,
              status_forcelist=(429, 500, 502, 503, 504),
              allowed_methods=frozenset(["GET", "POST"]))
SESSION.mount("https://", HTTPAdapter(max_retries=retry))
SESSION.headers.update({"User-Agent": "TrendPulseFarsi/3.0 (news aggregation bot)"})

# Educational concepts can be explained from an encyclopedia only when no fresh news exists.
EDUCATIONAL_TERMS = (
    "پدافند", "هوش مصنوعی", "ماهواره", "بلاکچین", "بیت کوین چیست", "تورم چیست",
    "انرژی هسته ای", "انرژی هسته‌ای", "هوش مصنوعی چیست", "اینترنت ماهواره ای",
    "اینترنت ماهواره‌ای", "نانو فناوری", "سلول بنیادی", "کسوف", "خسوف",
    "زلزله چیست", "اقلیم", "تغییرات آب و هوایی", "واکسن", "رباتیک"
)


def load_json(path, default):
    if not path.exists():
        return default
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def save_state(state, path=STATE_PATH):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(dir=str(path.parent), prefix="state-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2, sort_keys=True)
            f.write("\n")
        os.replace(temp_name, path)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)


def clean_text(value):
    value = re.sub(r"<[^>]+>", " ", value or "")
    value = html.unescape(value)
    return re.sub(r"\s+", " ", value).strip()


def child_text(element, wanted):
    for child in list(element):
        if child.tag.rsplit("}", 1)[-1] == wanted:
            return child.text or ""
    return ""


def normalize(value):
    value = (value or "").casefold()
    value = re.sub(r"[\u200c\s]+", " ", value)
    return re.sub(r"[^\w\u0600-\u06ff ]", "", value).strip()


def key_for(title):
    return hashlib.sha256(normalize(title).encode("utf-8")).hexdigest()


def translate(text):
    if not text:
        return ""
    try:
        r = SESSION.get("https://translate.googleapis.com/translate_a/single",
                        params={"client": "gtx", "sl": "auto", "tl": "fa", "dt": "t", "q": text[:4000]}, timeout=18)
        r.raise_for_status()
        data = r.json()
        return "".join(part[0] for part in data[0] if part and part[0]).strip()
    except Exception as exc:
        print(f"WARNING: translation failed: {exc}")
        return ""


def fetch_trends(geo, country_name):
    r = SESSION.get(TRENDS_URL, params={"geo": geo}, timeout=25)
    r.raise_for_status()
    root = ET.fromstring(r.content)
    result = []
    for item in root.findall(".//item"):
        title = clean_text(child_text(item, "title"))
        if title:
            result.append({"title": title, "geo": geo, "country": country_name})
    return result


def parse_date(raw):
    try:
        dt = parsedate_to_datetime(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def image_from_item(item):
    # Google News sometimes embeds a thumbnail in description or media:content.
    for node in item.iter():
        tag = node.tag.rsplit("}", 1)[-1]
        if tag in ("thumbnail", "content", "enclosure"):
            url = node.attrib.get("url", "")
            if url.startswith("http") and re.search(r"\.(jpg|jpeg|png|webp)(\?|$)", url, re.I):
                return url
    raw = child_text(item, "description")
    match = re.search(r'<img[^>]+src=["\']([^"\']+)', raw, re.I)
    if match and match.group(1).startswith("http"):
        return html.unescape(match.group(1))
    return None


def article_page_image(url):
    """Try the publisher page's Open Graph image when the RSS item has no thumbnail."""
    if not url or not url.startswith("http"):
        return None
    try:
        r = SESSION.get(url, timeout=18, allow_redirects=True)
        r.raise_for_status()
        head = r.text[:250000]
        patterns = [
            r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)',
            r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']',
            r'<meta[^>]+name=["\']twitter:image["\'][^>]+content=["\']([^"\']+)'
        ]
        for pattern in patterns:
            match = re.search(pattern, head, re.I)
            if match and match.group(1).startswith("http"):
                return html.unescape(match.group(1))
    except Exception as exc:
        print(f"WARNING: article image lookup failed: {exc}")
    return None


def news_search(query, geo, days=10):
    found = []
    # Exact matching first; broader matching only if the exact query has no results.
    for search_term in (f'"{query}" when:{days}d', f'{query} when:{days}d'):
        params = {"q": search_term, "hl": "fa", "gl": geo, "ceid": f"{geo}:fa"}
        r = SESSION.get(NEWS_RSS, params=params, timeout=25)
        r.raise_for_status()
        root = ET.fromstring(r.content)
        for item in root.findall(".//item"):
            title_raw = clean_text(child_text(item, "title"))
            desc_raw = clean_text(child_text(item, "description"))
            pub = parse_date(child_text(item, "pubDate"))
            if pub and datetime.now(timezone.utc) - pub > timedelta(days=days):
                continue
            title = re.sub(r"\s[-–|]\s[^-–|]{2,70}$", "", title_raw).strip()
            if title:
                found.append({"title": title, "description": desc_raw, "date": pub,
                              "image": image_from_item(item), "url": child_text(item, "link")})
        if found:
            break
    found.sort(key=lambda x: x["date"] or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    unique, seen = [], set()
    for item in found:
        k = normalize(item["title"])
        if k and k not in seen:
            seen.add(k)
            unique.append(item)
    for item in unique[:3]:
        if not item.get("image") and item.get("url"):
            item["image"] = article_page_image(item["url"])
        if any(x.get("image") for x in unique[:3]):
            break
    return unique[:5]


def is_educational(title):
    t = normalize(title)
    return any(normalize(term) in t for term in EDUCATIONAL_TERMS) or bool(
        re.search(r"(چیست|چطور کار می کند|چگونه کار می کند|تعریف|what is|how does)", t)
    )


def wikipedia_explainer(title):
    try:
        r = SESSION.get(WIKI_API, params={
            "action": "query", "generator": "search", "gsrsearch": title,
            "gsrlimit": 3, "prop": "extracts|pageimages", "exintro": 1,
            "explaintext": 1, "exchars": 1600, "pithumbsize": 900, "format": "json"
        }, timeout=20)
        r.raise_for_status()
        pages = r.json().get("query", {}).get("pages", {})
        if not pages:
            return None
        # Require a close title match; don't accidentally use a person's biography.
        target = normalize(title)
        ranked = sorted(pages.values(), key=lambda p: len(set(target.split()) & set(normalize(p.get("title", "")).split())), reverse=True)
        page = ranked[0]
        page_title = normalize(page.get("title", ""))
        overlap = set(target.split()) & set(page_title.split())
        if not overlap or len(page.get("extract", "")) < 100:
            return None
        summary = re.sub(r"\s+", " ", page.get("extract", "")).strip()
        # Avoid biographical extracts: these are not useful for a bare trending name.
        if re.search(r"(سیاستمدار|بازیکن فوتبال|خواننده|بازیگر|زادروز|متولد|زندگی‌نامه)", summary[:350]):
            return None
        return {"summary": summary, "image": page.get("thumbnail", {}).get("source")}
    except Exception as exc:
        print(f"WARNING: encyclopedia lookup failed: {exc}")
        return None


def shorten(text, limit=280):
    text = clean_text(text)
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0]
    return cut.rstrip("،؛: ") + "…"


def make_news_caption(trend_title, articles):
    title = html.escape(trend_title)
    lines = [f"<b>{title}</b>"]
    first = articles[0]
    desc = translate(first["description"]) if first.get("description") else ""
    headline = translate(first["title"]) or first["title"]
    if desc and normalize(desc) != normalize(headline):
        lines.append("▪️ <b>چه اتفاقی افتاده؟</b> " + html.escape(shorten(headline + "؛ " + desc, 430)))
    else:
        lines.append("▪️ <b>آخرین تحول:</b> " + html.escape(shorten(headline, 300)))
    if len(articles) > 1:
        second = translate(articles[1]["title"]) or articles[1]["title"]
        second_desc = translate(articles[1]["description"]) if articles[1].get("description") else ""
        detail = second + ("؛ " + second_desc if second_desc and normalize(second_desc) != normalize(second) else "")
        lines.append("▪️ <b>جزئیات تکمیلی:</b> " + html.escape(shorten(detail, 360)))
    return fit_caption("\n\n".join(lines))


def make_education_caption(title, info):
    summary = info.get("summary", "")
    # Build short, readable bullets from source text, not invented claims.
    sentences = re.split(r"(?<=[.!؟])\s+", summary)
    useful = [s.strip() for s in sentences if len(s.strip()) > 35][:3]
    translated = translate(" ".join(useful)) or ""
    if not translated:
        return None
    parts = [f"<b>{html.escape(title)}</b>", "▪️ <b>تعریف:</b> " + html.escape(shorten(translated, 620))]
    return fit_caption("\n\n".join(parts))


def fit_caption(caption):
    if len(caption) <= 1000:
        return caption
    return caption[:997].rsplit(" ", 1)[0] + "…"


def send_to_telegram(token, chat_id, caption, image_url=None):
    if image_url:
        try:
            r = SESSION.post(f"https://api.telegram.org/bot{token}/sendPhoto",
                             data={"chat_id": chat_id, "photo": image_url,
                                   "caption": caption, "parse_mode": "HTML"}, timeout=40)
            if r.ok and r.json().get("ok"):
                return
            print("WARNING: photo delivery failed; trying text post")
        except Exception as exc:
            print(f"WARNING: photo delivery error: {exc}; trying text post")
    r = SESSION.post(f"https://api.telegram.org/bot{token}/sendMessage",
                     json={"chat_id": chat_id, "text": caption, "parse_mode": "HTML",
                           "disable_web_page_preview": True}, timeout=40)
    r.raise_for_status()
    payload = r.json()
    if not payload.get("ok"):
        raise RuntimeError(f"Telegram API error: {payload}")


def prune_state(state, now, days):
    cutoff = now - timedelta(days=days)
    cleaned = {}
    for key, value in state.items():
        try:
            dt = datetime.fromisoformat(value["published_at"])
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            if dt >= cutoff:
                cleaned[key] = value
        except (KeyError, TypeError, ValueError):
            continue
    return cleaned


def run():
    config = load_json(CONFIG_PATH, {})
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        raise RuntimeError("TELEGRAM_BOT_TOKEN و TELEGRAM_CHAT_ID باید در GitHub Secrets تنظیم شوند.")

    countries = config.get("countries", [])
    dedup_days = int(config.get("deduplication_days", 30))
    now = datetime.now(timezone.utc)
    state = prune_state(load_json(STATE_PATH, {}), now, dedup_days)
    queue = load_json(QUEUE_PATH, [])
    if not isinstance(queue, list):
        queue = []

    # Collect new trends into a persistent queue instead of publishing them in a burst.
    queued_keys = {item.get("key") for item in queue if isinstance(item, dict)}
    known = set(state) | queued_keys
    feed_errors, successful = [], 0
    for country in countries:
        try:
            trends = fetch_trends(country["geo"], country["name_fa"])
            successful += 1
            for trend in trends:
                key = key_for(trend["title"])
                if key not in known:
                    queue.append({"key": key, "trend": trend, "queued_at": now.isoformat()})
                    known.add(key)
        except Exception as exc:
            feed_errors.append(f"{country.get('geo')}: {exc}")
            print(f"WARNING: trend feed failed: {exc}")

    if successful == 0 and not queue:
        raise RuntimeError("دریافت ترند از همه کشورها ناموفق بود. " + " | ".join(feed_errors))

    # Publish at most ONE item per scheduled run. Failed delivery stays at the head for retry.
    posted = 0
    while queue:
        item = queue[0]
        key = item.get("key")
        trend = item.get("trend", {})
        if not key or not trend.get("title"):
            queue.pop(0)
            continue
        if key in state:
            queue.pop(0)
            continue
        title = trend["title"]
        try:
            articles = news_search(title, trend.get("geo", "IR"), days=10)
            caption = None
            image = None
            content_type = "news"
            if articles:
                caption = make_news_caption(title, articles)
                image = next((a["image"] for a in articles if a.get("image")), None)
            elif is_educational(title):
                info = wikipedia_explainer(title)
                if info:
                    caption = make_education_caption(title, info)
                    image = info.get("image")
                    content_type = "education"
            if not caption:
                print(f'SKIPPED (no reliable context): {title}')
                queue.pop(0)
                save_state(state)
                save_state(queue, QUEUE_PATH)
                continue

            send_to_telegram(token, chat_id, caption, image)
            state[key] = {"title": title, "country": trend.get("country", ""),
                          "type": content_type, "published_at": now.isoformat()}
            queue.pop(0)
            save_state(state)
            save_state(queue, QUEUE_PATH)
            posted = 1
            print(f'Published ({content_type}): {title} ({trend.get("country", "")})')
        except Exception as exc:
            print(f'WARNING: could not process "{title}": {exc}')
            # Keep the item queued; the next scheduled run can retry it.
        break

    save_state(state)
    save_state(queue, QUEUE_PATH)
    print(f"Finished. New posts: {posted}; pending queue: {len(queue)}; feeds: {successful}/{len(countries)}")
    if feed_errors:
        print("Some feeds failed: " + " | ".join(feed_errors))


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise
    

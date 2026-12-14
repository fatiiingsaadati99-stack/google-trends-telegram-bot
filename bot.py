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
from pathlib import Path
from urllib.parse import urlencode

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "config.json"
STATE_PATH = ROOT / "data" / "published.json"
TRENDS_URL = "https://trends.google.com/trending/rss"
WIKI_API = "https://{lang}.wikipedia.org/w/api.php"
NEWS_RSS = "https://news.google.com/rss/search"

SESSION = requests.Session()
retry = Retry(
    total=3,
    connect=3,
    read=3,
    backoff_factor=1,
    status_forcelist=(429, 500, 502, 503, 504),
    allowed_methods=frozenset(["GET", "POST"]),
)
SESSION.mount("https://", HTTPAdapter(max_retries=retry))
SESSION.headers.update({
    "User-Agent": "TrendPulseFarsi/2.0 (educational Telegram channel)"
})


def load_config():
    with CONFIG_PATH.open("r", encoding="utf-8") as file:
        return json.load(file)


def load_state():
    if not STATE_PATH.exists():
        return {}
    with STATE_PATH.open("r", encoding="utf-8") as file:
        return json.load(file)


def save_state(state):
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(
        dir=str(STATE_PATH.parent), prefix="published-", suffix=".json"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(state, file, ensure_ascii=False, indent=2, sort_keys=True)
            file.write("\n")
        os.replace(temp_name, STATE_PATH)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)


def normalize_title(title):
    return re.sub(r"\s+", " ", title).strip().casefold()


def trend_key(title):
    return hashlib.sha256(normalize_title(title).encode("utf-8")).hexdigest()


def local_name(element, wanted):
    for child in list(element):
        if child.tag.rsplit("}", 1)[-1] == wanted:
            return child.text or ""
    return ""


def strip_html(value):
    value = re.sub(r"<[^>]+>", " ", value or "")
    value = html.unescape(value)
    return re.sub(r"\s+", " ", value).strip()


def fetch_trends(geo, country_name, timeout=25):
    response = SESSION.get(
        TRENDS_URL,
        params={"geo": geo},
        timeout=timeout,
    )
    response.raise_for_status()
    root = ET.fromstring(response.content)
    trends = []
    for item in root.findall(".//item"):
        title = local_name(item, "title").strip()
        if title:
            trends.append({
                "title": title,
                "description": strip_html(local_name(item, "description")),
                "country": country_name,
                "geo": geo,
            })
    return trends


def translate_to_persian(text):
    """Use Google's free public translation endpoint; no paid API key is required."""
    if not text:
        return ""
    try:
        response = SESSION.get(
            "https://translate.googleapis.com/translate_a/single",
            params={"client": "gtx", "sl": "auto", "tl": "fa", "dt": "t", "q": text[:4500]},
            timeout=20,
        )
        response.raise_for_status()
        data = response.json()
        translated = "".join(part[0] for part in data[0] if part and part[0])
        return translated.strip()
    except Exception as exc:
        print(f"WARNING: Translation failed: {exc}")
        return ""


def commons_image(title):
    """Find a possible topic image in Wikimedia Commons, without an API key."""
    try:
        response = SESSION.get(
            "https://commons.wikimedia.org/w/api.php",
            params={
                "action": "query",
                "generator": "search",
                "gsrsearch": title,
                "gsrnamespace": 6,
                "gsrlimit": 1,
                "prop": "imageinfo",
                "iiprop": "url",
                "iiurlwidth": 900,
                "format": "json",
            },
            timeout=20,
        )
        response.raise_for_status()
        pages = response.json().get("query", {}).get("pages", {})
        if pages:
            page = next(iter(pages.values()))
            image_info = page.get("imageinfo", [{}])[0]
            return image_info.get("thumburl") or image_info.get("url")
    except Exception as exc:
        print(f"WARNING: Commons image lookup failed: {exc}")
    return None


def wikipedia_info(title):
    """Get a short encyclopedic description and a relevant thumbnail, without an API key."""
    for lang in ("fa", "en"):
        try:
            response = SESSION.get(
                WIKI_API.format(lang=lang),
                params={
                    "action": "query",
                    "generator": "search",
                    "gsrsearch": title,
                    "gsrlimit": 1,
                    "prop": "pageimages|extracts",
                    "exintro": 1,
                    "explaintext": 1,
                    "pithumbsize": 900,
                    "format": "json",
                },
                timeout=20,
            )
            response.raise_for_status()
            pages = response.json().get("query", {}).get("pages", {})
            if not pages:
                continue
            page = next(iter(pages.values()))
            summary = re.sub(r"\s+", " ", page.get("extract", "")).strip()
            image_url = page.get("thumbnail", {}).get("source")
            if summary:
                if lang != "fa":
                    summary = translate_to_persian(summary) or ""
                if not image_url:
                    image_url = commons_image(title)
                return {"summary": summary, "image": image_url, "language": lang}
        except Exception as exc:
            print(f"WARNING: Wikipedia lookup failed ({lang}): {exc}")
    return {
        "summary": "",
        "image": commons_image(title),
        "language": None,
    }


def related_news(title, geo):
    """Find a recent news headline to establish context; no source URL is shown in the post."""
    try:
        response = SESSION.get(
            NEWS_RSS,
            params={
                "q": f'"{title}"',
                "hl": "fa",
                "gl": geo,
                "ceid": f"{geo}:fa",
            },
            timeout=20,
        )
        response.raise_for_status()
        root = ET.fromstring(response.content)
        for item in root.findall(".//item"):
            headline = strip_html(local_name(item, "title"))
            if headline:
                return translate_to_persian(headline) or ""
    except Exception as exc:
        print(f"WARNING: News lookup failed for {title}: {exc}")
    return ""


def make_caption(trend, info, news_headline):
    title = html.escape(trend["title"])
    summary = info.get("summary", "")
    if summary:
        # Keep the first useful sentences; avoid turning every post into an essay.
        sentences = re.split(r"(?<=[.!؟])\s+", summary)
        summary = " ".join(sentences[:3]).strip()
        if len(summary) > 560:
            summary = summary[:557].rsplit(" ", 1)[0] + "..."
        summary = html.escape(summary)
    else:
        summary = (
            "این موضوع در جست‌وجوهای اخیر مورد توجه قرار گرفته است؛ "
            "اما اطلاعات کافی و قابل‌تأییدی برای توضیح دقیق آن پیدا نشد."
        )

    parts = [f"<b>{title}</b>", summary]

    if news_headline:
        safe_headline = html.escape(news_headline)
        parts.append(f"📰 <b>خبر مرتبط:</b> {safe_headline}")

    # Country is kept as internal context; it is not shown to readers.
    caption = "\n\n".join(part for part in parts if part)
    if len(caption) > 1000:
        caption = caption[:997].rsplit(" ", 1)[0] + "..."
    return caption


def send_to_telegram(token, chat_id, caption, image_url=None, timeout=35):
    if image_url:
        url = f"https://api.telegram.org/bot{token}/sendPhoto"
        response = SESSION.post(
            url,
            data={
                "chat_id": chat_id,
                "photo": image_url,
                "caption": caption,
                "parse_mode": "HTML",
            },
            timeout=timeout,
        )
        # If Telegram cannot fetch the remote image, fall back to a text post.
        if response.ok:
            payload = response.json()
            if payload.get("ok"):
                return payload
        print("WARNING: Photo could not be sent; sending text instead.")

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    response = SESSION.post(
        url,
        json={
            "chat_id": chat_id,
            "text": caption,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        },
        timeout=timeout,
    )
    response.raise_for_status()
    payload = response.json()
    if not payload.get("ok"):
        raise RuntimeError(f"Telegram API error: {payload}")
    return payload


def prune_state(state, now, dedup_days):
    cutoff = now - timedelta(days=dedup_days)
    cleaned = {}
    for key, value in state.items():
        try:
            published_at = datetime.fromisoformat(value["published_at"])
            if published_at.tzinfo is None:
                published_at = published_at.replace(tzinfo=timezone.utc)
            if published_at >= cutoff:
                cleaned[key] = value
        except (KeyError, TypeError, ValueError):
            continue
    return cleaned


def run():
    config = load_config()
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        raise RuntimeError(
            "TELEGRAM_BOT_TOKEN و TELEGRAM_CHAT_ID باید در GitHub Secrets تنظیم شوند."
        )

    countries = config["countries"]
    max_posts = int(config.get("max_posts_per_run", 10))
    dedup_days = int(config.get("deduplication_days", 30))
    now = datetime.now(timezone.utc)
    state = prune_state(load_state(), now, dedup_days)
    known_keys = set(state)
    candidates = []
    successful_feeds = 0
    feed_errors = []

    for country in countries:
        try:
            trends = fetch_trends(country["geo"], country["name_fa"])
            successful_feeds += 1
            for trend in trends:
                key = trend_key(trend["title"])
                if key not in known_keys:
                    candidates.append((key, trend))
                    known_keys.add(key)
        except Exception as exc:
            feed_errors.append(f'{country["geo"]}: {exc}')
            print(f'WARNING: دریافت ترندهای {country["name_fa"]} ناموفق بود: {exc}')

    if successful_feeds == 0:
        raise RuntimeError(
            "دریافت RSS از تمام کشورها ناموفق بود. " + " | ".join(feed_errors)
        )

    posted = 0
    for key, trend in candidates:
        if posted >= max_posts:
            break
        try:
            info = wikipedia_info(trend["title"])
            news_headline = related_news(trend["title"], trend["geo"])
            caption = make_caption(trend, info, news_headline)
            send_to_telegram(token, chat_id, caption, info.get("image"))
            state[key] = {
                "title": trend["title"],
                "country": trend["country"],
                "published_at": now.isoformat(),
            }
            posted += 1
            print(f'Published: {trend["title"]} ({trend["country"]})')
            time.sleep(1)
        except Exception as exc:
            print(f'WARNING: Could not publish "{trend["title"]}": {exc}')

    save_state(state)
    print(f"Finished. New posts: {posted}; feeds: {successful_feeds}/{len(countries)}")
    if feed_errors:
        print("Some feeds failed: " + " | ".join(feed_errors))


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise
            

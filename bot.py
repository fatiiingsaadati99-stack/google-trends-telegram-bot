import hashlib
import html
import json
import os
import re
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode
import xml.etree.ElementTree as ET

import requests

ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "config.json"
STATE_PATH = ROOT / "data" / "published.json"
TRENDS_URL = "https://trends.google.com/trending/rss"


def load_config():
    with CONFIG_PATH.open("r", encoding="utf-8") as f:
        return json.load(f)


def load_state():
    if not STATE_PATH.exists():
        return {}
    with STATE_PATH.open("r", encoding="utf-8") as f:
        return json.load(f)


def save_state(state):
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(dir=str(STATE_PATH.parent), prefix="published-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2, sort_keys=True)
            f.write("\n")
        os.replace(temp_name, STATE_PATH)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)


def normalize_title(title):
    return re.sub(r"\s+", " ", title).strip().casefold()


def trend_key(title):
    return hashlib.sha256(normalize_title(title).encode("utf-8")).hexdigest()


def _child_text_by_local_name(element, wanted_name):
    for child in list(element):
        if child.tag.rsplit("}", 1)[-1] == wanted_name:
            return child.text or ""
    return ""


def fetch_trends(geo, country_name, timeout=20):
    params = urlencode({"geo": geo})
    response = requests.get(
        f"{TRENDS_URL}?{params}",
        headers={"User-Agent": "Mozilla/5.0 (compatible; TrendPulseBot/1.0)"},
        timeout=timeout,
    )
    response.raise_for_status()
    root = ET.fromstring(response.content)
    items = []
    for item in root.findall(".//item"):
        title = _child_text_by_local_name(item, "title").strip()
        if not title:
            continue
        # Google may namespace RSS extension fields (for example ht:approx_traffic).
        traffic = _child_text_by_local_name(item, "approx_traffic").strip()
        pub_date = _child_text_by_local_name(item, "pubDate").strip()
        description = _child_text_by_local_name(item, "description").strip()
        items.append({
            "title": title,
            "traffic": traffic,
            "pub_date": pub_date,
            "description": description,
            "country": country_name,
            "geo": geo,
        })
    return items


def make_message(trend):
    title = html.escape(trend["title"])
    country = html.escape(trend["country"])
    traffic = html.escape(trend["traffic"]) if trend["traffic"] else "اعلام نشده"
    # The source trend title is kept intact; no machine translation is claimed.
    return (
        "🔥 <b>ترند جدید</b>\n\n"
        f"📌 <b>{title}</b>\n"
        f"🌍 کشور: {country}\n"
        f"🔎 میزان جست‌وجو: {traffic}\n\n"
        "منبع: Google Trends"
    )


def send_to_telegram(token, chat_id, message, timeout=20):
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    response = requests.post(
        url,
        json={
            "chat_id": chat_id,
            "text": message,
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
        raise RuntimeError("TELEGRAM_BOT_TOKEN و TELEGRAM_CHAT_ID باید در GitHub Secrets تنظیم شوند.")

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
        raise RuntimeError("دریافت RSS از تمام کشورها ناموفق بود. " + " | ".join(feed_errors))

    # Feed order follows the country list; within each feed, Google order is preserved.
    posted = 0
    for key, trend in candidates:
        if posted >= max_posts:
            break
        send_to_telegram(token, chat_id, make_message(trend))
        state[key] = {
            "title": trend["title"],
            "country": trend["country"],
            "published_at": now.isoformat(),
        }
        posted += 1
        print(f'Published: {trend["title"]} ({trend["country"]})')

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

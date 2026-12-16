import difflib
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
from urllib.parse import urlparse

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "config.json"
STATE_PATH = ROOT / "data" / "published.json"
QUEUE_PATH = ROOT / "data" / "pending.json"
TRENDS_URL = "https://trends.google.com/trending/rss"
NEWS_RSS = "https://news.google.com/rss/search"
CHANNEL_TAG = "@TrendPulseFarsi"

SESSION = requests.Session()
retry = Retry(
    total=3,
    connect=3,
    read=2,
    backoff_factor=1,
    status_forcelist=(429, 500, 502, 503, 504),
    allowed_methods=frozenset(["GET", "POST"]),
)
SESSION.mount("https://", HTTPAdapter(max_retries=retry))
SESSION.headers.update({"User-Agent": "TrendPulseFarsi/4.0 (news aggregation bot)"})

# These terms add priority when they occur in a fresh news story.
IMPORTANT_TERMS = (
    "جنگ", "حمله", "موشک", "انفجار", "آتش سوزی", "زلزله", "سیل", "طوفان",
    "کشته", "مجروح", "فوری", "بحران", "تحریم", "توافق", "مذاکرات", "انتخابات",
    "استعفا", "برکناری", "تصویب", "مصوبه", "افزایش قیمت", "کاهش قیمت", "بانک مرکزی",
    "نفت", "بنزین", "تورم", "اعتراض", "اعتصاب", "فینال", "قهرمانی", "رکورد",
    "صعود", "سقوط", "زلزله", "حادثه", "ترور", "بازداشت", "فناوری", "کشف علمی",
    "earthquake", "war", "attack", "explosion", "crash", "election", "president",
    "sanctions", "ceasefire", "deal", "breaking", "championship", "record",
)


def load_json(path, default):
    if not path.exists():
        return default
    try:
        with path.open("r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        print(f"WARNING: could not read {path}; using default")
        return default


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
    value = (value or "").casefold().replace("ي", "ی").replace("ك", "ک")
    value = re.sub(r"[\u200c\s]+", " ", value)
    return re.sub(r"[^\w\u0600-\u06ff ]", "", value).strip()


def key_for(title):
    return hashlib.sha256(normalize(title).encode("utf-8")).hexdigest()


def translate(text):
    if not text:
        return ""
    try:
        r = SESSION.get(
            "https://translate.googleapis.com/translate_a/single",
            params={"client": "gtx", "sl": "auto", "tl": "fa", "dt": "t", "q": text[:4000]},
            timeout=18,
        )
        r.raise_for_status()
        data = r.json()
        return "".join(part[0] for part in data[0] if part and part[0]).strip()
    except Exception as exc:
        print(f"WARNING: translation failed: {exc}")
        return ""


def parse_traffic(value):
    raw = clean_text(value).lower().replace(",", "").replace("+", "")
    match = re.search(r"(\d+(?:\.\d+)?)\s*([km]?)", raw)
    if not match:
        return 0
    number = float(match.group(1))
    suffix = match.group(2)
    if suffix == "k":
        number *= 1000
    elif suffix == "m":
        number *= 1000000
    return int(number)


def fetch_trends(geo, country_name):
    r = SESSION.get(TRENDS_URL, params={"geo": geo}, timeout=25)
    r.raise_for_status()
    root = ET.fromstring(r.content)
    result = []
    for rank, item in enumerate(root.findall(".//item"), start=1):
        title = clean_text(child_text(item, "title"))
        if not title:
            continue
        traffic = 0
        for node in item.iter():
            if node.tag.rsplit("}", 1)[-1].lower() in ("approx_traffic", "traffic"):
                traffic = parse_traffic(node.text or "")
                break
        result.append({
            "title": title,
            "geo": geo,
            "country": country_name,
            "rank": rank,
            "traffic": traffic,
        })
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
    if not url or not url.startswith("http"):
        return None
    try:
        r = SESSION.get(url, timeout=15, allow_redirects=True)
        r.raise_for_status()
        head = r.text[:250000]
        patterns = [
            r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)',
            r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']',
            r'<meta[^>]+name=["\']twitter:image["\'][^>]+content=["\']([^"\']+)',
        ]
        for pattern in patterns:
            match = re.search(pattern, head, re.I)
            if match and match.group(1).startswith("http"):
                return html.unescape(match.group(1))
    except Exception as exc:
        print(f"WARNING: article image lookup failed: {exc}")
    return None


def publisher_name(title):
    # Google News commonly appends the publisher after a dash.
    parts = re.split(r"\s[-–|]\s", title)
    return clean_text(parts[-1]) if len(parts) > 1 else ""


def news_search(query, geo, hours=48):
    found = []
    days = max(1, (hours + 23) // 24)
    search_terms = (f'"{query}" when:{days}d', f'{query} when:{days}d')
    for search_term in search_terms:
        params = {"q": search_term, "hl": "fa", "gl": geo, "ceid": f"{geo}:fa"}
        r = SESSION.get(NEWS_RSS, params=params, timeout=25)
        r.raise_for_status()
        root = ET.fromstring(r.content)
        for item in root.findall(".//item"):
            raw_title = clean_text(child_text(item, "title"))
            description = clean_text(child_text(item, "description"))
            published = parse_date(child_text(item, "pubDate"))
            if published and datetime.now(timezone.utc) - published > timedelta(hours=hours):
                continue
            if not raw_title:
                continue
            publisher = publisher_name(raw_title)
            headline = re.sub(r"\s[-–|]\s[^-–|]{2,90}$", "", raw_title).strip()
            found.append({
                "title": headline,
                "description": description,
                "date": published,
                "publisher": publisher,
                "image": image_from_item(item),
                "url": child_text(item, "link"),
            })
        if found:
            break

    found.sort(key=lambda x: x["date"] or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    unique, seen = [], set()
    for article in found:
        k = normalize(article["title"])
        if k and k not in seen:
            seen.add(k)
            unique.append(article)
    for article in unique[:3]:
        if not article.get("image") and article.get("url"):
            article["image"] = article_page_image(article["url"])
        if any(x.get("image") for x in unique[:3]):
            break
    return unique[:8]


def trend_popularity_score(trend):
    traffic = int(trend.get("traffic", 0) or 0)
    rank = int(trend.get("rank", 99) or 99)
    score = max(0, 12 - min(rank, 12))
    if traffic >= 1_000_000:
        score += 12
    elif traffic >= 500_000:
        score += 10
    elif traffic >= 100_000:
        score += 8
    elif traffic >= 50_000:
        score += 6
    elif traffic >= 20_000:
        score += 4
    elif traffic:
        score += 2
    return score


def article_importance_score(articles):
    publishers = {normalize(a.get("publisher", "")) for a in articles if a.get("publisher")}
    publishers.discard("")
    text = " ".join((a.get("title", "") + " " + a.get("description", "")) for a in articles[:5]).lower()
    term_hits = sum(1 for term in IMPORTANT_TERMS if term.lower() in text)
    fresh = sum(1 for a in articles if a.get("date") and datetime.now(timezone.utc) - a["date"] <= timedelta(hours=24))
    return len(publishers), term_hits, fresh


def is_worth_publishing(trend, articles, cross_country_count):
    """Strict gate: popularity alone is not enough; require corroborated fresh news."""
    publishers, term_hits, fresh = article_importance_score(articles)
    traffic = int(trend.get("traffic", 0) or 0)
    trend_score = trend_popularity_score(trend)

    # Normal rule: at least two distinct publishers and two recent articles.
    corroborated = len(articles) >= 2 and publishers >= 2 and fresh >= 1
    # Exceptional rule: very high trend volume plus one fresh report and a major-news signal.
    exceptional = traffic >= 100_000 and len(articles) >= 1 and fresh >= 1 and term_hits >= 1
    # Cross-country popularity strengthens a story but never replaces news verification.
    popular_across_regions = cross_country_count >= 2 and len(articles) >= 2 and publishers >= 2
    accepted = corroborated or exceptional or popular_across_regions
    score = trend_score + min(publishers, 5) * 4 + min(fresh, 5) * 2 + min(term_hits, 5) * 3 + cross_country_count * 3
    return accepted, score, {
        "publishers": publishers,
        "fresh_articles": fresh,
        "important_signals": term_hits,
        "cross_country_count": cross_country_count,
    }


def shorten(text, limit=320):
    text = clean_text(text)
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0]
    return cut.rstrip("،؛:,. ") + "…"


def similarity_ratio(a, b):
    a_norm = normalize(a)
    b_norm = normalize(b)
    if not a_norm or not b_norm:
        return 0.0
    if a_norm in b_norm or b_norm in a_norm:
        return 1.0
    a_words = set(a_norm.split())
    b_words = set(b_norm.split())
    overlap = len(a_words & b_words) / max(1, min(len(a_words), len(b_words)))
    sequence = difflib.SequenceMatcher(None, a_norm, b_norm).ratio()
    return max(overlap, sequence)


def unique_detail_sentences(text, headline, limit=2):
    """Keep only useful sentences that do not repeat the headline or each other."""
    text = clean_text(text)
    if not text:
        return []
    # Google News snippets often concatenate several headlines with punctuation.
    parts = re.split(r"(?<=[.!؟?؛])\s+|\s*[|]\s*", text)
    kept = []
    for part in parts:
        part = part.strip(" \t\n-–—▪️•،؛:.")
        if len(part) < 35:
            continue
        if similarity_ratio(part, headline) >= 0.55:
            # The snippet is repeating the headline; later fragments are often
            # unrelated recommendation/SEO headlines, so do not append them.
            break
        if any(similarity_ratio(part, old) >= 0.60 for old in kept):
            continue
        kept.append(part)
        if len(kept) >= limit:
            break
    return kept


def make_news_caption(trend_title, articles):
    if not articles:
        return None

    # Use one verified article as the main source. Appending other article titles
    # as "details" caused unrelated headlines and repeated claims in the same post.
    first = articles[0]
    translated_headline = translate(first.get("title", "")) or first.get("title", "")
    if not translated_headline:
        return None
    translated_headline = shorten(translated_headline, 180)

    translated_desc = ""
    if first.get("description"):
        translated_desc = translate(first["description"]) or first["description"]

    details = unique_detail_sentences(translated_desc, translated_headline, limit=2)
    lines = [f"<b>🔴 {html.escape(translated_headline)}</b>"]
    if details:
        lines.append("<b>چه اتفاقی افتاده؟</b>\n" + html.escape(shorten(" ".join(details), 420)))
    else:
        # Do not manufacture context from unrelated headlines when the source
        # snippet merely repeats the headline.
        lines.append("<b>جزئیات بیشتر</b>\n" + "گزارش اولیه منتشر شده است؛ جزئیات تکمیلی پس از تأیید منابع خبری منتشر می‌شود.")

    lines.append("<b>نبض ترند | @TrendPulseFarsi</b>")
    caption = "\n\n".join(lines)
    if len(caption) > 1024:
        caption = "\n\n".join([lines[0], lines[-1]])
    return caption


def send_to_telegram(token, chat_id, caption, image_url=None):
    if image_url:
        try:
            r = SESSION.post(
                f"https://api.telegram.org/bot{token}/sendPhoto",
                data={"chat_id": chat_id, "photo": image_url, "caption": caption, "parse_mode": "HTML"},
                timeout=40,
            )
            if r.ok and r.json().get("ok"):
                return
            print(f"WARNING: photo delivery failed: {r.text[:300]}; trying text post")
        except Exception as exc:
            print(f"WARNING: photo delivery error: {exc}; trying text post")
    r = SESSION.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        json={"chat_id": chat_id, "text": caption, "parse_mode": "HTML", "disable_web_page_preview": True},
        timeout=40,
    )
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


def collect_candidates(countries, state, queue, now):
    queued_keys = {item.get("key") for item in queue if isinstance(item, dict)}
    grouped = {}
    feed_errors = []
    successful = 0
    for country in countries:
        try:
            trends = fetch_trends(country["geo"], country["name_fa"])
            successful += 1
            for trend in trends:
                key = key_for(trend["title"])
                if key in state or key in queued_keys:
                    continue
                if key not in grouped:
                    grouped[key] = {"key": key, "trend": trend, "countries": set(), "popularity": 0}
                grouped[key]["countries"].add(country["geo"])
                grouped[key]["popularity"] = max(grouped[key]["popularity"], trend_popularity_score(trend))
        except Exception as exc:
            feed_errors.append(f"{country.get('geo')}: {exc}")
            print(f"WARNING: trend feed failed for {country.get('geo')}: {exc}")

    candidates = []
    for item in grouped.values():
        item["trend"]["cross_country_count"] = len(item["countries"])
        item["trend"]["popularity"] = item["popularity"] + max(0, len(item["countries"]) - 1) * 5
        candidates.append(item)
    candidates.sort(key=lambda x: x["trend"]["popularity"], reverse=True)
    for item in candidates:
        queue.append({"key": item["key"], "trend": item["trend"], "queued_at": now.isoformat()})
    return successful, feed_errors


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
    if not isinstance(state, dict):
        state = {}
    if not isinstance(queue, list):
        queue = []

    successful, feed_errors = collect_candidates(countries, state, queue, now)
    if successful == 0 and not queue:
        raise RuntimeError("دریافت ترند از همه کشورها ناموفق بود. " + " | ".join(feed_errors))

    posted = 0
    # Discard stale queued candidates; the channel is for current news, not delayed trend dumps.
    fresh_queue = []
    for item in queue:
        try:
            queued_at = datetime.fromisoformat(item.get("queued_at", ""))
            if queued_at.tzinfo is None:
                queued_at = queued_at.replace(tzinfo=timezone.utc)
            if now - queued_at <= timedelta(hours=36):
                fresh_queue.append(item)
        except (TypeError, ValueError):
            continue
    queue = fresh_queue

    # Process candidates in popularity order; publish at most one verified story per run.
    queue.sort(key=lambda item: int(item.get("trend", {}).get("popularity", 0) or 0), reverse=True)
    while queue:
        item = queue[0]
        key = item.get("key")
        trend = item.get("trend", {})
        if not key or not trend.get("title") or key in state:
            queue.pop(0)
            continue
        try:
            articles = news_search(trend["title"], trend.get("geo", "IR"), hours=48)
            accepted, score, evidence = is_worth_publishing(
                trend, articles, int(trend.get("cross_country_count", 1) or 1)
            )
            if not accepted:
                print(f"SKIPPED (not sufficiently popular/verified): {trend['title']} | {evidence}")
                queue.pop(0)
                continue

            caption = make_news_caption(trend["title"], articles)
            if not caption:
                print(f"SKIPPED (could not prepare readable news text): {trend['title']}")
                queue.pop(0)
                continue

            image = next((article.get("image") for article in articles if article.get("image")), None)
            send_to_telegram(token, chat_id, caption, image)
            state[key] = {
                "title": trend["title"],
                "country": trend.get("country", ""),
                "score": score,
                "evidence": evidence,
                "published_at": now.isoformat(),
            }
            queue.pop(0)
            posted = 1
            print(f"PUBLISHED: {trend['title']} | score={score} | {evidence}")
        except Exception as exc:
            print(f"WARNING: could not process '{trend.get('title', '')}': {exc}")
            # Keep the candidate for a later retry if the news service or Telegram is temporarily down.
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

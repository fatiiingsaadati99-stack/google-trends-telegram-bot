# -*- coding: utf-8 -*-
"""Shared deterministic freshness, source-trust and corroboration gate.

This module deliberately uses no paid AI or external verification service.
Unverifiable, stale or weakly sourced items are held rather than guessed.
"""
import re
from datetime import datetime, timedelta, timezone

DYNAMIC_TERMS = (
    "قیمت", "نرخ", "دلار", "ارز", "طلا", "سکه", "بورس", "بازار",
    "قیمت مرغ", "قیمت گوشت", "قیمت برنج", "قیمت نان", "قیمت روغن",
    "نتیجه بازی", "نتایج بازی", "نتیجه مسابقه", "نتایج مسابقات",
    "match result", "final score", "exchange rate", "gold price",
    "stock price", "market price", "inflation rate",
)
URGENT_DEADLINE_TERMS = (
    "امروز آخرین فرصت", "امروز پایان مهلت", "تا فردا", "تا امشب",
    "آخرین مهلت امروز", "مهلت تا فردا", "ثبت نام تا فردا",
    "last chance today", "deadline tomorrow", "expires tonight",
)
DEFAULT_SENSITIVE_TERMS = (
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


def _norm(value):
    value = str(value or "").casefold().replace("ي", "ی").replace("ك", "ک")
    value = re.sub(r"<[^>]*>", " ", value)
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def _has_term(text, terms):
    normalized = " " + _norm(text) + " "
    for term in terms:
        needle = " " + _norm(term) + " "
        if needle in normalized:
            return True
    return False


def verify_article(
    article,
    candidates,
    now,
    max_age_hours,
    trusted_url,
    corroborating_publishers,
    sensitive_terms=None,
):
    """Return (allowed, reason); annotate accepted articles with audit metadata."""
    title = article.get("title", "") or ""
    description = article.get("description", "") or ""
    text = title + " " + description

    published_at = article.get("date")
    if not isinstance(published_at, datetime):
        return False, "missing or invalid publication timestamp"
    if published_at.tzinfo is None:
        published_at = published_at.replace(tzinfo=timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    age_hours = (now - published_at.astimezone(timezone.utc)).total_seconds() / 3600
    if age_hours < -2:
        return False, "publication timestamp is implausibly in the future"
    if age_hours > max_age_hours:
        return False, "stale article exceeds channel freshness window"

    # Dynamic facts lose value faster than ordinary explanatory reporting.
    if _has_term(text, DYNAMIC_TERMS) and age_hours > min(12, max_age_hours):
        return False, "time-sensitive price or result is older than 12 hours"

    # A short-lived reminder must not be reposted after its stated window.
    if _has_term(text, URGENT_DEADLINE_TERMS) and age_hours > 12:
        return False, "urgent deadline notice is no longer current"

    try:
        trusted = bool(trusted_url(article.get("url", ""), article.get("publisher", "")))
    except Exception:
        trusted = False
    if not trusted:
        return False, "publisher or source URL is not on the trusted-source list"

    # Corroboration is counted only among independently trusted candidates.
    trusted_candidates = []
    for candidate in candidates or []:
        try:
            if trusted_url(candidate.get("url", ""), candidate.get("publisher", "")):
                trusted_candidates.append(candidate)
        except Exception:
            continue
    try:
        sources = corroborating_publishers(article, trusted_candidates)
    except Exception:
        sources = []
    if not sources:
        return False, "no identifiable trusted publisher"

    terms = sensitive_terms if sensitive_terms is not None else DEFAULT_SENSITIVE_TERMS
    if _has_term(text, terms) and len(set(sources)) < 2:
        return False, "high-impact claim lacks a second independent trusted source"

    article["_verification"] = {
        "status": "passed",
        "age_hours": round(max(0, age_hours), 2),
        "trusted_source": True,
        "independent_sources": sorted(set(sources)),
    }
    return True, "verified"

from __future__ import annotations

import html
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import feedparser

from collector import FetchedSourceData

logger = logging.getLogger(__name__)


RAW_COLUMNS = [
    "ID",
    "Title",
    "Description",
    "Website Link",
    "Article Link",
    "Photo Link",
    "CreatedAt",
]

PROCESSED_COLUMNS = [
    "ID",
    "Original Title",
    "Rewritten Title",
    "Original Description",
    "Rewritten Description",
    "Source Website",
    "Article Link",
    "CreatedAt",
]


@dataclass(frozen=True)
class RawNewsItem:
    id: str
    title: str
    description: str
    website_link: str
    article_link: str
    photo_link: str
    created_at: str


@dataclass(frozen=True)
class ProcessedNewsItem:
    id: str
    original_title: str
    rewritten_title: str
    original_description: str
    rewritten_description: str
    source_website: str
    article_link: str
    created_at: str


_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def _clean_text(value: str) -> str:
    value = html.unescape(value or "")
    value = _TAG_RE.sub(" ", value)
    value = _WS_RE.sub(" ", value).strip()
    return value


def _safe_iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _domain(url: str) -> str:
    try:
        return urlparse(url).netloc
    except Exception:
        return ""


def _extract_entry_image(entry: Any) -> str:
    if isinstance(entry, dict):
        entry_dict = entry
    else:
        entry_dict = getattr(entry, "__dict__", {}) or {}

    for key in ("media_content", "media_thumbnail"):
        value = entry_dict.get(key)
        if isinstance(value, list) and value:
            url = value[0].get("url")
            if isinstance(url, str) and url:
                return url

    enclosure = entry_dict.get("enclosures") or []
    if isinstance(enclosure, list) and enclosure:
        url = enclosure[0].get("href")
        if isinstance(url, str) and url:
            return url

    return ""


def parse_fetched_sources(fetched: list[FetchedSourceData]) -> list[RawNewsItem]:
    """Convert fetched payloads into raw news items."""
    items: list[RawNewsItem] = []
    for source_data in fetched:
        if isinstance(source_data.payload, str):
            items.extend(_parse_rss(source_data))
        elif isinstance(source_data.payload, dict):
            items.extend(_parse_newsapi(source_data))
        else:
            logger.warning("Unsupported payload type for source=%s", source_data.source.name)

    return items


def _parse_rss(source_data: FetchedSourceData) -> list[RawNewsItem]:
    parsed = feedparser.parse(source_data.payload)
    results: list[RawNewsItem] = []

    for entry in parsed.entries or []:
        title = _clean_text(getattr(entry, "title", "") or "")
        description = _clean_text(
            getattr(entry, "summary", "") or getattr(entry, "description", "") or ""
        )
        article_link = str(getattr(entry, "link", "") or "").strip()
        website_link = source_data.source.website or ""
        photo_link = _extract_entry_image(entry)
        created_at = (
            source_data.fetched_at.isoformat() if source_data.fetched_at else _safe_iso_now()
        )

        if not title or not article_link:
            continue

        item_id = _stable_id(source_data.source.name, article_link)
        results.append(
            RawNewsItem(
                id=item_id,
                title=title,
                description=description,
                website_link=website_link,
                article_link=article_link,
                photo_link=photo_link,
                created_at=created_at,
            )
        )

    logger.info(
        "parsed_rss",
        extra={
            "source": source_data.source.name,
            "count": len(results),
            "domain": _domain(source_data.source.url),
        },
    )
    return results


def _parse_newsapi(source_data: FetchedSourceData) -> list[RawNewsItem]:
    payload = source_data.payload
    articles = payload.get("articles")
    if not isinstance(articles, list):
        logger.warning("newsapi_missing_articles source=%s", source_data.source.name)
        return []

    results: list[RawNewsItem] = []
    for article in articles:
        if not isinstance(article, dict):
            continue
        title = _clean_text(str(article.get("title") or ""))
        description = _clean_text(str(article.get("description") or ""))
        article_link = str(article.get("url") or "").strip()
        photo_link = str(article.get("urlToImage") or "").strip()
        created_at = str(article.get("publishedAt") or source_data.fetched_at.isoformat())

        website_link = source_data.source.website or ""
        if not website_link:
            source_obj = article.get("source") or {}
            if isinstance(source_obj, dict):
                website_link = str(source_obj.get("name") or "")

        if not title or not article_link:
            continue

        item_id = _stable_id(source_data.source.name, article_link)
        results.append(
            RawNewsItem(
                id=item_id,
                title=title,
                description=description,
                website_link=website_link,
                article_link=article_link,
                photo_link=photo_link,
                created_at=created_at,
            )
        )

    logger.info(
        "parsed_newsapi",
        extra={"source": source_data.source.name, "count": len(results)},
    )
    return results


def _normalize_article_link(article_link: str) -> str:
    """Normalize links so generated IDs stay stable across runs."""
    try:
        parsed = urlparse(article_link.strip())
    except Exception:
        return (article_link or "").strip()

    kept_query: list[tuple[str, str]] = []
    for key, value in parse_qsl(parsed.query, keep_blank_values=True):
        k = (key or "").lower()
        if k.startswith("utm_") or k in {
            "fbclid",
            "gclid",
            "mc_cid",
            "mc_eid",
            "igshid",
            "ref",
            "ref_src",
        }:
            continue
        kept_query.append((key, value))

    normalized_path = parsed.path.rstrip("/") or "/"
    normalized = parsed._replace(
        scheme=(parsed.scheme or "https").lower(),
        netloc=(parsed.netloc or "").lower(),
        path=normalized_path,
        query=urlencode(kept_query, doseq=True),
        fragment="",
    )
    return urlunparse(normalized)


def _stable_id(source_name: str, article_link: str) -> str:
    normalized_link = _normalize_article_link(article_link)
    normalized = f"{source_name}::{normalized_link}".encode(
        "utf-8", errors="ignore"
    )
    import hashlib

    return hashlib.sha256(normalized).hexdigest()[:24]


from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal

import requests

logger = logging.getLogger(__name__)

SourceKind = Literal["rss", "newsapi"]


@dataclass(frozen=True)
class SourceConfig:
    name: str
    kind: SourceKind
    url: str
    website: str
    enabled: bool = True
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class FetchedSourceData:
    source: SourceConfig
    fetched_at: datetime
    payload: str | dict[str, Any]


def default_sources() -> list[SourceConfig]:
    """Default RSS source list (overridable via NEWS_SOURCES_JSON)."""
    return [
        SourceConfig(
            name="BBC World",
            kind="rss",
            url="https://feeds.bbci.co.uk/news/world/rss.xml",
            website="https://www.bbc.com",
        ),
        SourceConfig(
            name="NPR News",
            kind="rss",
            url="https://feeds.npr.org/1001/rss.xml",
            website="https://www.npr.org",
        ),
        SourceConfig(
            name="The Guardian World",
            kind="rss",
            url="https://www.theguardian.com/world/rss",
            website="https://www.theguardian.com",
        ),
        SourceConfig(
            name="AP Top News",
            kind="rss",
            url="https://apnews.com/apf-topnews?output=rss",
            website="https://apnews.com",
        ),
    ]


def sources_from_env() -> list[SourceConfig]:
    """Load sources from NEWS_SOURCES_JSON, fallback to defaults on invalid input."""
    raw = os.getenv("NEWS_SOURCES_JSON", "").strip()
    if not raw:
        return default_sources()

    try:
        decoded = json.loads(raw)
    except json.JSONDecodeError:
        logger.warning("Invalid NEWS_SOURCES_JSON; using defaults.")
        return default_sources()

    sources: list[SourceConfig] = []
    if not isinstance(decoded, list):
        logger.warning("NEWS_SOURCES_JSON is not a list; using defaults.")
        return default_sources()

    for idx, item in enumerate(decoded):
        if not isinstance(item, dict):
            logger.warning("Skipping invalid source at index=%s", idx)
            continue
        try:
            sources.append(
                SourceConfig(
                    name=str(item["name"]),
                    kind=str(item["kind"]),
                    url=str(item["url"]),
                    website=str(item["website"]),
                    enabled=bool(item.get("enabled", True)),
                    extra=dict(item.get("extra", {})),
                )
            )
        except KeyError as exc:
            logger.warning("Skipping source missing key=%s at index=%s", exc, idx)
            continue

    return sources or default_sources()


def _ethical_headers() -> dict[str, str]:
    user_agent = os.getenv(
        "NEWS_USER_AGENT",
        "IntelligentNewsAggregator/1.0 (+contact: admin@example.com)",
    )
    return {
        "User-Agent": user_agent,
        "Accept": "application/rss+xml, application/xml;q=0.9, application/json;q=0.9, text/html;q=0.8, */*;q=0.1",
        "Accept-Language": "en-US,en;q=0.8",
    }


def _fetch_text_sync(
    url: str,
    *,
    timeout_s: float,
    headers: dict[str, str],
) -> str:
    start = time.perf_counter()
    try:
        response = requests.get(url, timeout=timeout_s, headers=headers, allow_redirects=True)
        elapsed_ms = round((time.perf_counter() - start) * 1000)
        size = len(response.content or b"")
        logger.info(
            "outbound_http url=%s status=%s elapsed_ms=%s bytes=%s",
            url,
            response.status_code,
            elapsed_ms,
            size,
        )
        response.raise_for_status()
        response.encoding = response.encoding or "utf-8"
        return response.text or ""
    except Exception:
        elapsed_ms = round((time.perf_counter() - start) * 1000)
        logger.exception("outbound_http_error url=%s elapsed_ms=%s", url, elapsed_ms)
        raise


def _fetch_json_sync(
    url: str,
    *,
    timeout_s: float,
    params: dict[str, Any] | None = None,
    headers: dict[str, str],
) -> dict[str, Any]:
    start = time.perf_counter()
    try:
        response = requests.get(
            url,
            params=params,
            timeout=timeout_s,
            headers=headers,
            allow_redirects=True,
        )
        elapsed_ms = round((time.perf_counter() - start) * 1000)
        size = len(response.content or b"")
        logger.info(
            "outbound_http url=%s status=%s elapsed_ms=%s bytes=%s",
            response.url,
            response.status_code,
            elapsed_ms,
            size,
        )
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict):
            raise RuntimeError("Expected JSON object.")
        return data
    except Exception:
        elapsed_ms = round((time.perf_counter() - start) * 1000)
        logger.exception("outbound_http_error url=%s elapsed_ms=%s", url, elapsed_ms)
        raise


async def collect_sources(
    sources: list[SourceConfig] | None = None,
    *,
    timeout_s: float = 20.0,
    per_source_delay_s: float = 1.0,
) -> list[FetchedSourceData]:
    """Fetch enabled sources with basic throttling between requests."""
    sources = sources or sources_from_env()
    enabled_sources = [s for s in sources if s.enabled]

    results: list[FetchedSourceData] = []
    headers = _ethical_headers()
    for index, source in enumerate(enabled_sources):
        if index > 0 and per_source_delay_s > 0:
            await asyncio.sleep(per_source_delay_s)

        fetched_at = datetime.now(timezone.utc)

        try:
            if source.kind == "rss":
                payload = await asyncio.to_thread(
                    _fetch_text_sync,
                    source.url,
                    timeout_s=timeout_s,
                    headers=headers,
                )
                results.append(
                    FetchedSourceData(source=source, fetched_at=fetched_at, payload=payload)
                )
                continue

            if source.kind == "newsapi":
                api_key = os.getenv("NEWSAPI_KEY", "").strip()
                if not api_key:
                    logger.warning("NEWSAPI_KEY missing; skipping source=%s", source.name)
                    continue
                params = dict(source.extra.get("params", {}))
                params.setdefault("apiKey", api_key)
                payload = await asyncio.to_thread(
                    _fetch_json_sync,
                    source.url,
                    timeout_s=timeout_s,
                    params=params,
                    headers=headers,
                )
                results.append(
                    FetchedSourceData(source=source, fetched_at=fetched_at, payload=payload)
                )
                continue

            logger.warning("Unknown source kind=%s source=%s", source.kind, source.name)
        except Exception:
            logger.exception("source_fetch_failed source=%s url=%s", source.name, source.url)
            continue

    return results

from __future__ import annotations

import asyncio
import difflib
import json
import logging
import os
import re
import random
from dataclasses import dataclass
from typing import Literal

import httpx

from parser import ProcessedNewsItem, RawNewsItem

logger = logging.getLogger(__name__)

Provider = Literal["openai", "ollama", "groq", "none"]


@dataclass(frozen=True)
class RewriterConfig:
    provider: Provider
    model: str
    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    groq_api_key: str = ""
    groq_base_url: str = "https://api.groq.com/openai/v1"
    ollama_base_url: str = "http://localhost:11434"
    timeout_s: float = 30.0
    max_attempts: int = 3
    similarity_threshold: float = 0.78


def config_from_env() -> RewriterConfig:
    provider = (os.getenv("LLM_PROVIDER", "none") or "none").strip().lower()
    if provider not in {"openai", "ollama", "groq", "none"}:
        provider = "none"

    model = os.getenv("LLM_MODEL", "").strip()
    if not model:
        if provider == "openai":
            model = "gpt-4.1-mini"
        elif provider == "groq":
            model = "llama-3.1-8b-instant"
        else:
            model = "llama3"

    return RewriterConfig(
        provider=provider,  # type: ignore[arg-type]
        model=model,
        openai_api_key=os.getenv("OPENAI_API_KEY", "").strip(),
        openai_base_url=os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").strip(),
        groq_api_key=os.getenv("GROQ_API_KEY", "").strip(),
        groq_base_url=os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1").strip(),
        ollama_base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").strip(),
        timeout_s=float(os.getenv("LLM_TIMEOUT_S", "30") or 30),
        max_attempts=int(os.getenv("LLM_MAX_ATTEMPTS", "3") or 3),
        similarity_threshold=float(os.getenv("LLM_SIM_THRESHOLD", "0.78") or 0.78),
    )


def _normalize_for_similarity(text: str) -> str:
    text = (text or "").lower()
    text = re.sub(r"[\W_]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _similarity(a: str, b: str) -> float:
    a_n = _normalize_for_similarity(a)
    b_n = _normalize_for_similarity(b)
    if not a_n or not b_n:
        return 0.0
    return difflib.SequenceMatcher(a=a_n, b=b_n).ratio()


def _rewrite_prompt(title: str, description: str, *, stronger: bool) -> str:
    strength = "very strong" if stronger else "strong"
    return (
        "You are rewriting short news metadata (title + description) for an aggregator UI.\n"
        "Goal: paraphrase for copyright safety while preserving the original meaning.\n"
        f"Rewrite must be {strength}:\n"
        "- Do NOT copy long phrases verbatim from the original.\n"
        "- Change sentence structure, ordering, and wording.\n"
        "- Keep named entities and factual claims intact.\n"
        "- Keep it concise and readable.\n"
        "- Do not add new facts, quotes, or speculation.\n"
        "- Return JSON with keys: rewritten_title, rewritten_description.\n"
        "\n"
        f"ORIGINAL_TITLE: {json.dumps(title)}\n"
        f"ORIGINAL_DESCRIPTION: {json.dumps(description)}\n"
    )


async def rewrite_batch(
    items: list[RawNewsItem],
    *,
    cfg: RewriterConfig | None = None,
    skip_ids: set[str] | None = None,
    max_concurrency: int | None = None,
) -> list[ProcessedNewsItem]:
    cfg = cfg or config_from_env()
    if max_concurrency is None:
        max_concurrency = int(os.getenv("LLM_CONCURRENCY", "1") or 1)
    max_concurrency = max(1, min(16, int(max_concurrency)))

    processed: list[ProcessedNewsItem] = []

    if skip_ids:
        items = [i for i in items if i.id not in skip_ids]

    max_items = int(os.getenv("LLM_MAX_ITEMS_PER_RUN", "10") or 10)
    if max_items > 0:
        items = items[:max_items]

    semaphore = asyncio.Semaphore(max_concurrency)
    min_delay_s = float(os.getenv("LLM_MIN_DELAY_S", "0.8") or 0.8)
    min_delay_s = max(0.0, min(10.0, min_delay_s))

    async def worker(item: RawNewsItem) -> ProcessedNewsItem:
        async with semaphore:
            rewritten_title, rewritten_description = await _rewrite_one(client, cfg, item)
            if min_delay_s:
                await asyncio.sleep(min_delay_s)
            return ProcessedNewsItem(
                id=item.id,
                original_title=item.title,
                rewritten_title=rewritten_title,
                original_description=item.description,
                rewritten_description=rewritten_description,
                source_website=item.website_link,
                article_link=item.article_link,
                created_at=item.created_at,
            )

    async with httpx.AsyncClient(timeout=cfg.timeout_s) as client:
        tasks = [asyncio.create_task(worker(item)) for item in items]
        for coro in asyncio.as_completed(tasks):
            try:
                processed.append(await coro)
            except Exception:
                logger.exception("rewrite_item_failed")

    return processed


async def _rewrite_one(
    client: httpx.AsyncClient, cfg: RewriterConfig, item: RawNewsItem
) -> tuple[str, str]:
    if cfg.provider == "none":
        return item.title, item.description

    if cfg.provider == "openai" and not cfg.openai_api_key:
        logger.warning("OPENAI_API_KEY missing; falling back to no-op rewrite.")
        return item.title, item.description

    if cfg.provider == "groq" and not cfg.groq_api_key:
        logger.warning("GROQ_API_KEY missing; falling back to no-op rewrite.")
        return item.title, item.description

    original_title = item.title or ""
    original_description = item.description or ""

    last_title = original_title
    last_desc = original_description

    for attempt in range(1, max(1, cfg.max_attempts) + 1):
        stronger = attempt >= 2
        prompt = _rewrite_prompt(original_title, original_description, stronger=stronger)
        try:
            rewritten = await _call_provider(client, cfg, prompt)
        except httpx.HTTPStatusError as exc:
            status = getattr(exc.response, "status_code", None)
            if status == 429:
                retry_after = exc.response.headers.get("retry-after")
                base = float(retry_after) if retry_after and retry_after.isdigit() else 2.0
                delay = min(60.0, base * (2 ** (attempt - 1))) + random.uniform(0.0, 0.6)
                logger.warning(
                    "rewrite_rate_limited_retry",
                    extra={
                        "attempt": attempt,
                        "id": item.id,
                        "delay_s": round(delay, 2),
                        "detail": str(exc),
                    },
                )
                await asyncio.sleep(delay)
                continue
            logger.exception(
                "rewrite_http_error",
                extra={"status": status, "provider": cfg.provider, "attempt": attempt, "id": item.id},
            )
            await asyncio.sleep(min(1.5 * attempt, 5.0))
            continue
        except Exception:
            logger.exception(
                "rewrite_call_failed",
                extra={"provider": cfg.provider, "attempt": attempt, "id": item.id},
            )
            await asyncio.sleep(min(1.5 * attempt, 5.0))
            continue

        rewritten_title = (rewritten.get("rewritten_title") or "").strip()
        rewritten_desc = (rewritten.get("rewritten_description") or "").strip()

        if not rewritten_title:
            rewritten_title = original_title
        if not rewritten_desc:
            rewritten_desc = original_description

        title_sim = _similarity(original_title, rewritten_title)
        desc_sim = _similarity(original_description, rewritten_desc)

        if title_sim <= cfg.similarity_threshold or desc_sim <= cfg.similarity_threshold:
            return rewritten_title, rewritten_desc

        last_title, last_desc = rewritten_title, rewritten_desc
        logger.info(
            "rewrite_too_similar_retry",
            extra={
                "id": item.id,
                "attempt": attempt,
                "title_sim": round(title_sim, 3),
                "desc_sim": round(desc_sim, 3),
            },
        )

    return last_title, last_desc


async def _call_provider(
    client: httpx.AsyncClient, cfg: RewriterConfig, prompt: str
) -> dict[str, str]:
    if cfg.provider == "openai":
        return await _call_openai(client, cfg, prompt)
    if cfg.provider == "groq":
        return await _call_groq(client, cfg, prompt)
    if cfg.provider == "ollama":
        return await _call_ollama(client, cfg, prompt)
    return {}


async def _call_openai(
    client: httpx.AsyncClient, cfg: RewriterConfig, prompt: str
) -> dict[str, str]:
    url = cfg.openai_base_url.rstrip("/") + "/responses"
    headers = {"Authorization": f"Bearer {cfg.openai_api_key}"}
    body = {
        "model": cfg.model,
        "input": prompt,
        "text": {"format": {"type": "json_object"}},
    }
    response = await client.post(url, headers=headers, json=body)
    if response.status_code >= 400:
        detail = ""
        try:
            payload = response.json()
            if isinstance(payload, dict):
                err = payload.get("error") or {}
                if isinstance(err, dict):
                    detail = str(err.get("message") or "")
        except Exception:
            detail = ""
        detail = detail or (response.text or "").strip()[:200]
        raise httpx.HTTPStatusError(
            f"HTTP {response.status_code}: {detail}",
            request=response.request,
            response=response,
        )
    data = response.json()

    text = ""
    for item in data.get("output", []) or []:
        for content in item.get("content", []) or []:
            if content.get("type") == "output_text":
                text += content.get("text", "") or ""

    if not text:
        raise RuntimeError("OpenAI response missing output text.")

    try:
        decoded = json.loads(text)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"OpenAI returned non-JSON content: {text[:200]!r}") from exc

    return {
        "rewritten_title": str(decoded.get("rewritten_title") or ""),
        "rewritten_description": str(decoded.get("rewritten_description") or ""),
    }


async def _call_groq(
    client: httpx.AsyncClient, cfg: RewriterConfig, prompt: str
) -> dict[str, str]:
    """Call Groq chat completions and parse JSON content."""
    url = cfg.groq_base_url.rstrip("/") + "/chat/completions"
    headers = {"Authorization": f"Bearer {cfg.groq_api_key}"}
    body = {
        "model": cfg.model,
        "temperature": 0.4,
        "messages": [
            {
                "role": "system",
                "content": (
                    "Return ONLY valid JSON with keys: rewritten_title, rewritten_description. "
                    "No markdown, no extra text."
                ),
            },
            {"role": "user", "content": prompt},
        ],
        "response_format": {"type": "json_object"},
    }
    response = await client.post(url, headers=headers, json=body)
    if response.status_code >= 400:
        detail = ""
        try:
            payload = response.json()
            if isinstance(payload, dict):
                err = payload.get("error") or {}
                if isinstance(err, dict):
                    detail = str(err.get("message") or "")
        except Exception:
            detail = ""
        detail = detail or (response.text or "").strip()[:200]
        raise httpx.HTTPStatusError(
            f"HTTP {response.status_code}: {detail}",
            request=response.request,
            response=response,
        )
    data = response.json()
    content = ""
    try:
        content = (
            ((data.get("choices") or [])[0].get("message") or {}).get("content") or ""
        )
    except Exception:
        content = ""
    if not isinstance(content, str) or not content.strip():
        raise RuntimeError("Groq response missing message content.")

    try:
        decoded = json.loads(content)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Groq returned non-JSON content: {content[:200]!r}") from exc

    return {
        "rewritten_title": str(decoded.get("rewritten_title") or ""),
        "rewritten_description": str(decoded.get("rewritten_description") or ""),
    }


async def _call_ollama(
    client: httpx.AsyncClient, cfg: RewriterConfig, prompt: str
) -> dict[str, str]:
    url = cfg.ollama_base_url.rstrip("/") + "/api/chat"
    body = {
        "model": cfg.model,
        "stream": False,
        "messages": [{"role": "user", "content": prompt}],
        "format": "json",
    }
    response = await client.post(url, json=body)
    response.raise_for_status()
    data = response.json()
    message = (data.get("message") or {}).get("content") or ""
    if not isinstance(message, str) or not message.strip():
        raise RuntimeError("Ollama response missing message content.")

    try:
        decoded = json.loads(message)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Ollama returned non-JSON content: {message[:200]!r}") from exc

    return {
        "rewritten_title": str(decoded.get("rewritten_title") or ""),
        "rewritten_description": str(decoded.get("rewritten_description") or ""),
    }

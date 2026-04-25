from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from collector import collect_sources, sources_from_env
from parser import parse_fetched_sources
from rewriter import config_from_env, rewrite_batch
from storage import CsvStore


PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(dotenv_path=PROJECT_ROOT / "backend" / ".env", override=True)
load_dotenv(dotenv_path=PROJECT_ROOT / ".env", override=True)


def _resolve_data_dir(value: str) -> str:
    base_dir = PROJECT_ROOT / "backend"
    raw = (value or "").strip()
    if not raw:
        return str((PROJECT_ROOT / "data").resolve())
    p = Path(raw)
    if p.is_absolute():
        return str(p)
    return str((base_dir / p).resolve())


def _configure_logging() -> None:
    level = (os.getenv("LOG_LEVEL", "INFO") or "INFO").upper()
    logging.basicConfig(level=level, format="%(asctime)s %(levelname)s %(name)s %(message)s")


_configure_logging()
logger = logging.getLogger(__name__)


@dataclass
class AppState:
    last_scrape_started_at: str | None = None
    last_scrape_finished_at: str | None = None
    last_success_at: str | None = None
    last_error: str | None = None
    last_duration_ms: int | None = None
    last_raw_count: int | None = None
    last_processed_count: int | None = None
    running: bool = False


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _rewrite_noop_issue_message(cfg: Any) -> str:
    if cfg.provider == "openai" and not cfg.openai_api_key:
        return (
            "LLM provider is set to OpenAI, but OPENAI_API_KEY is missing. "
            "Set OPENAI_API_KEY or switch LLM_PROVIDER to groq/ollama/none."
        )
    if cfg.provider == "groq" and not cfg.groq_api_key:
        return (
            "LLM provider is set to Groq, but GROQ_API_KEY is missing. "
            "Set GROQ_API_KEY or switch LLM_PROVIDER to openai/ollama/none."
        )
    return (
        "LLM rewriting returned unchanged text for all items. "
        "Provider likely hit rate limits/quota, or rewrite output stayed too similar."
    )


DEFAULT_DATA_DIR = PROJECT_ROOT / "data"
DATA_DIR = _resolve_data_dir(os.getenv("DATA_DIR", ""))
SCRAPE_INTERVAL_SECONDS = int(os.getenv("SCRAPE_INTERVAL_SECONDS", "300") or 300)
PER_SOURCE_DELAY_S = float(os.getenv("PER_SOURCE_DELAY_S", "1.0") or 1.0)


app = FastAPI(title="Intelligent News Aggregator")
state = AppState()
store = CsvStore(DATA_DIR)
scheduler = AsyncIOScheduler(timezone="UTC")


cors_env = (os.getenv("CORS_ORIGINS", "") or "").strip()
cors_is_wildcard = cors_env in {"", "*"}
cors_origins = (
    ["http://localhost:5173", "http://127.0.0.1:5173"]
    if cors_is_wildcard
    else [o.strip() for o in cors_env.split(",") if o.strip()]
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=not cors_is_wildcard,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def request_logger(request: Request, call_next):
    start = time.perf_counter()
    response = None
    try:
        response = await call_next(request)
        return response
    finally:
        elapsed_ms = round((time.perf_counter() - start) * 1000)
        logger.info(
            "http_request",
            extra={
                "method": request.method,
                "path": request.url.path,
                "status_code": getattr(response, "status_code", None),
                "elapsed_ms": elapsed_ms,
            },
        )


@app.exception_handler(Exception)
async def unhandled_exception_handler(_: Request, exc: Exception):
    logger.exception("unhandled_error")
    return JSONResponse(status_code=500, content={"error": "internal_error", "detail": str(exc)})


async def run_pipeline(*, force: bool = False) -> dict[str, Any]:
    if state.running:
        raise HTTPException(status_code=409, detail="Scrape already running")

    state.running = True
    state.last_error = None
    state.last_scrape_started_at = _utc_now_iso()

    start = time.perf_counter()
    try:
        await store.ensure_ready()
        sources = sources_from_env()

        fetched = await collect_sources(sources, per_source_delay_s=PER_SOURCE_DELAY_S)
        raw_items = parse_fetched_sources(fetched)
        appended_raw = await store.append_raw(raw_items)

        cfg = config_from_env()
        skip_ids = None if force else await store.processed_ids()
        processed_items = await rewrite_batch(raw_items, cfg=cfg, skip_ids=skip_ids)
        if force:
            appended_processed = await store.upsert_processed(processed_items)
        else:
            appended_processed = await store.append_processed(processed_items)

        if cfg.provider != "none" and processed_items:
            unchanged = sum(
                1
                for p in processed_items
                if (p.rewritten_title == p.original_title)
                and (p.rewritten_description == p.original_description)
            )
            if unchanged == len(processed_items):
                state.last_error = _rewrite_noop_issue_message(cfg)

        state.last_success_at = _utc_now_iso()
        state.last_raw_count = appended_raw
        state.last_processed_count = appended_processed

        return {
            "ok": True,
            "raw_appended": appended_raw,
            "processed_appended": appended_processed,
            "sources": [s.name for s in sources if s.enabled],
            "provider": cfg.provider,
            "model": cfg.model,
            "force": force,
        }
    except Exception as exc:
        state.last_error = str(exc)
        logger.exception("pipeline_failed")
        raise
    finally:
        state.last_duration_ms = round((time.perf_counter() - start) * 1000)
        state.last_scrape_finished_at = _utc_now_iso()
        state.running = False


async def _scheduled_tick() -> None:
    try:
        await run_pipeline()
    except Exception:
        logger.exception("scheduled_run_failed")


@app.on_event("startup")
async def on_startup() -> None:
    await store.ensure_ready()
    scheduler.add_job(
        lambda: asyncio.create_task(_scheduled_tick()),
        trigger=IntervalTrigger(seconds=SCRAPE_INTERVAL_SECONDS),
        id="news_scrape_job",
        replace_existing=True,
    )
    scheduler.start()
    logger.info(
        "scheduler_started",
        extra={"interval_seconds": SCRAPE_INTERVAL_SECONDS, "data_dir": DATA_DIR},
    )

    if _parse_bool_env("RUN_ON_STARTUP", True):
        asyncio.create_task(_scheduled_tick())


@app.on_event("shutdown")
async def on_shutdown() -> None:
    scheduler.shutdown(wait=False)


@app.get("/")
async def root() -> dict[str, Any]:
    return {"service": "Intelligent News Aggregator", "status_endpoint": "/status"}


@app.get("/status")
async def status() -> dict[str, Any]:
    job = scheduler.get_job("news_scrape_job")
    next_run_at = job.next_run_time.isoformat() if job and job.next_run_time else None
    cfg = config_from_env()
    rewriter_public = {
        "provider": cfg.provider,
        "model": cfg.model,
        "openai_base_url": cfg.openai_base_url,
        "groq_base_url": cfg.groq_base_url,
        "ollama_base_url": cfg.ollama_base_url,
        "timeout_s": cfg.timeout_s,
        "max_attempts": cfg.max_attempts,
        "similarity_threshold": cfg.similarity_threshold,
        "has_openai_key": bool(cfg.openai_api_key),
        "has_groq_key": bool(cfg.groq_api_key),
    }
    return {
        "running": state.running,
        "last_scrape_started_at": state.last_scrape_started_at,
        "last_scrape_finished_at": state.last_scrape_finished_at,
        "last_success_at": state.last_success_at,
        "last_error": state.last_error,
        "last_duration_ms": state.last_duration_ms,
        "last_raw_appended": state.last_raw_count,
        "last_processed_appended": state.last_processed_count,
        "interval_seconds": SCRAPE_INTERVAL_SECONDS,
        "next_run_at": next_run_at,
        "data_dir": DATA_DIR,
        "sources": [s.__dict__ for s in sources_from_env()],
        "rewriter": rewriter_public,
    }


@app.post("/interval")
async def set_interval(seconds: int) -> dict[str, Any]:
    if seconds < 30 or seconds > 3600:
        raise HTTPException(status_code=400, detail="Interval must be between 30 and 3600 seconds")

    global SCRAPE_INTERVAL_SECONDS
    SCRAPE_INTERVAL_SECONDS = seconds

    scheduler.reschedule_job(
        "news_scrape_job",
        trigger=IntervalTrigger(seconds=SCRAPE_INTERVAL_SECONDS),
    )

    job = scheduler.get_job("news_scrape_job")
    next_run_at = job.next_run_time.isoformat() if job and job.next_run_time else None

    return {
        "ok": True,
        "interval_seconds": SCRAPE_INTERVAL_SECONDS,
        "next_run_at": next_run_at,
    }


@app.post("/run-now")
async def run_now(force: bool = False) -> dict[str, Any]:
    return await run_pipeline(force=force)


@app.get("/news/raw")
async def get_raw(limit: int = 200) -> dict[str, Any]:
    return {"items": await store.read_raw(limit=limit)}


@app.get("/news/processed")
async def get_processed(limit: int = 200) -> dict[str, Any]:
    return {"items": await store.read_processed(limit=limit)}


@app.get("/sources/example")
async def sources_example() -> dict[str, Any]:
    return {
        "env_var": "NEWS_SOURCES_JSON",
        "example": json.dumps([s.__dict__ for s in sources_from_env()], indent=2),
    }


def _parse_bool_env(name: str, default: bool) -> bool:
    value = (os.getenv(name, "") or "").strip().lower()
    if value in {"1", "true", "yes", "y", "on"}:
        return True
    if value in {"0", "false", "no", "n", "off"}:
        return False
    return default


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "scheduler_ui:app",
        host=os.getenv("HOST", "127.0.0.1"),
        port=int(os.getenv("PORT", "8000") or 8000),
        reload=_parse_bool_env("RELOAD", False),
    )

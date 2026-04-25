from __future__ import annotations

import asyncio
import csv
import logging
import re
from dataclasses import asdict
from pathlib import Path
from typing import Any, Iterable

from parser import PROCESSED_COLUMNS, RAW_COLUMNS, ProcessedNewsItem, RawNewsItem

logger = logging.getLogger(__name__)


class CsvStore:
    def __init__(self, data_dir: str | Path):
        self.data_dir = Path(data_dir)
        self.raw_path = self.data_dir / "raw_news.csv"
        self.processed_path = self.data_dir / "processed_news.csv"
        self._lock = asyncio.Lock()

    async def ensure_ready(self) -> None:
        await asyncio.to_thread(self._ensure_ready_sync)

    def _ensure_ready_sync(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._ensure_csv(self.raw_path, RAW_COLUMNS)
        self._ensure_csv(self.processed_path, PROCESSED_COLUMNS)

    @staticmethod
    def _ensure_csv(path: Path, headers: list[str]) -> None:
        if path.exists() and path.stat().st_size > 0:
            return
        with path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=headers)
            writer.writeheader()

    async def append_raw(self, items: Iterable[RawNewsItem]) -> int:
        async with self._lock:
            return await asyncio.to_thread(
                self._append_rows_sync, self.raw_path, RAW_COLUMNS, items
            )

    async def append_processed(self, items: Iterable[ProcessedNewsItem]) -> int:
        async with self._lock:
            return await asyncio.to_thread(
                self._append_rows_sync,
                self.processed_path,
                PROCESSED_COLUMNS,
                items,
            )

    async def upsert_processed(self, items: Iterable[ProcessedNewsItem]) -> int:
        """Insert or replace processed rows by ID."""
        async with self._lock:
            return await asyncio.to_thread(self._upsert_processed_sync, list(items))

    @staticmethod
    def _append_rows_sync(
        path: Path,
        headers: list[str],
        items: Iterable[Any],
    ) -> int:
        existing_ids: set[str] = set()
        if "ID" in headers and path.exists():
            with path.open("r", newline="", encoding="utf-8") as existing_file:
                reader = csv.DictReader(existing_file)
                for row in reader:
                    row_id = (row.get("ID") or "").strip()
                    if row_id:
                        existing_ids.add(row_id)

        seen_in_batch: set[str] = set()
        count = 0
        with path.open("a", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=headers)
            for item in items:
                row = CsvStore._to_row(item, headers)
                row_id = (row.get("ID") or "").strip()
                if row_id and (row_id in existing_ids or row_id in seen_in_batch):
                    continue
                writer.writerow(row)
                if row_id:
                    seen_in_batch.add(row_id)
                count += 1
        return count

    @staticmethod
    def _to_row(item: Any, headers: list[str]) -> dict[str, str]:
        if isinstance(item, dict):
            raw = item
        else:
            raw = asdict(item)

        row: dict[str, str] = {}
        for header in headers:
            key = _header_to_key(header)
            row[header] = str(raw.get(key, "") or "")
        return row

    async def read_raw(self, *, limit: int = 200) -> list[dict[str, str]]:
        async with self._lock:
            return await asyncio.to_thread(self._read_rows_sync, self.raw_path, limit)

    async def read_processed(self, *, limit: int = 200) -> list[dict[str, str]]:
        async with self._lock:
            return await asyncio.to_thread(
                self._read_rows_sync, self.processed_path, limit
            )

    async def processed_ids(self) -> set[str]:
        async with self._lock:
            return await asyncio.to_thread(self._processed_ids_sync, self.processed_path)

    @staticmethod
    def _read_rows_sync(path: Path, limit: int) -> list[dict[str, str]]:
        if not path.exists():
            return []
        with path.open("r", newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            rows = list(reader)
        if limit <= 0:
            return rows
        return rows[-limit:]

    @staticmethod
    def _processed_ids_sync(path: Path) -> set[str]:
        if not path.exists():
            return set()
        ids: set[str] = set()
        with path.open("r", newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                item_id = (row.get("ID") or "").strip()
                if item_id:
                    ids.add(item_id)
        return ids

    async def has_processed_id(self, item_id: str) -> bool:
        async with self._lock:
            return await asyncio.to_thread(self._has_id_sync, self.processed_path, item_id)

    @staticmethod
    def _has_id_sync(path: Path, item_id: str) -> bool:
        if not path.exists():
            return False
        with path.open("r", newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                if (row.get("ID") or "").strip() == item_id:
                    return True
        return False

    def _upsert_processed_sync(self, items: list[ProcessedNewsItem]) -> int:
        if not items:
            return 0

        existing = self._read_rows_sync(self.processed_path, limit=0)
        by_id: dict[str, dict[str, str]] = {}
        order: list[str] = []
        for row in existing:
            row_id = (row.get("ID") or "").strip()
            if not row_id:
                continue
            if row_id not in by_id:
                order.append(row_id)
            by_id[row_id] = row

        applied = 0
        for item in items:
            row = self._to_row(item, PROCESSED_COLUMNS)
            item_id = (row.get("ID") or "").strip()
            if not item_id:
                continue
            if item_id not in by_id:
                order.append(item_id)
            by_id[item_id] = row
            applied += 1

        with self.processed_path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=PROCESSED_COLUMNS)
            writer.writeheader()
            for item_id in order:
                writer.writerow(by_id[item_id])

        return applied


def _header_to_key(header: str) -> str:
    normalized = header.replace(" ", "_").replace("-", "_").replace("/", "_")
    normalized = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", normalized)
    return normalized.lower().strip("_")

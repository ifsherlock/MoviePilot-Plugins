"""Reuse downloaded packages across automatic retries, including after a restart."""

import sqlite3
from contextlib import closing
from pathlib import Path
from time import time

from app.sdk.logging import logger

# Cover the initial search plus three daily retries, including time spent in the queue.
_CACHE_TTL = 4 * 24 * 60 * 60
_CACHE_BYTES = 128 * 1024 * 1024
_MAX_FILE_BYTES = 8 * 1024 * 1024


class SubHDDownloadCache:
    def __init__(self, profile: Path):
        self.path = profile.with_suffix(".sqlite3")

    def get(self, subtitle_id: str) -> tuple[str, bytes] | None:
        if not self.path.is_file():
            return None
        try:
            with closing(sqlite3.connect(self.path)) as db:
                row = db.execute(
                    "SELECT name, content FROM packages WHERE id = ? AND saved > ?",
                    (subtitle_id, time() - _CACHE_TTL),
                ).fetchone()
        except sqlite3.Error as exc:
            logger.warning("[SubtitleManualUpload] SubHD 读取下载缓存失败：%s", exc)
            return None
        if row:
            logger.info("[SubtitleManualUpload] SubHD 复用已下载的字幕包，跳过站点请求")
        return row

    def store(self, subtitle_id: str, filename: str, content: bytes) -> None:
        # A refreshed large file also invalidates a previous, smaller copy.
        if len(content) > _MAX_FILE_BYTES and not self.path.exists():
            return
        now = time()
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            with closing(sqlite3.connect(self.path)) as db, db:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS packages (id TEXT PRIMARY KEY, "
                    "saved REAL NOT NULL, name TEXT NOT NULL, content BLOB NOT NULL)"
                )
                db.execute("DELETE FROM packages WHERE id = ? OR saved <= ?", (subtitle_id, now - _CACHE_TTL))
                if len(content) <= _MAX_FILE_BYTES:
                    db.execute(
                        "INSERT INTO packages (id, saved, name, content) VALUES (?, ?, ?, ?)",
                        (subtitle_id, now, filename, content),
                    )
                    db.execute(
                        "DELETE FROM packages WHERE id IN (SELECT id FROM ("
                        "SELECT id, SUM(length(content)) OVER (ORDER BY saved DESC, rowid DESC) AS used "
                        "FROM packages) WHERE used > ?)",
                        (_CACHE_BYTES,),
                    )
        except (sqlite3.Error, OSError) as exc:
            logger.warning("[SubtitleManualUpload] SubHD 保存下载缓存失败：%s", exc)

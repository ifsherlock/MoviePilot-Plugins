"""Only explicit site-wide restrictions may stop automatic SubHD requests."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import re
from time import time


_SITE_TIMEZONE = timezone(timedelta(hours=8))
_THROTTLE_SECONDS = 30 * 60


@dataclass(frozen=True)
class SubHDPause:
    reason: str
    retry_at: float
    verification: bool

    @property
    def message(self) -> str:
        return f"{self.reason}，已暂停自动请求"


class SubHDRestricted(ValueError):
    def __init__(self, message: str, *, verification: bool = False, daily: bool = False, seconds: int = 0):
        super().__init__(message)
        if daily:
            tomorrow = datetime.fromtimestamp(time(), _SITE_TIMEZONE).date() + timedelta(days=1)
            retry_at = datetime.combine(tomorrow, datetime.min.time(), _SITE_TIMEZONE).timestamp()
        else:
            retry_at = time() + (seconds or _THROTTLE_SECONDS)
        self.pause = SubHDPause(message, retry_at, verification)

    @classmethod
    def throttled(cls, retry_after: str = "") -> SubHDRestricted:
        seconds = int(retry_after) if re.fullmatch(r"[0-9]{1,6}", retry_after) else 0
        return cls("SubHD 请求限流 (HTTP 429)", seconds=min(seconds, 86400))


def check_subhd_message(message: str, *, limit: bool = False) -> None:
    # Only inspect an error message from the site, never arbitrary HTML or a subtitle title.
    text = re.sub(r"\s+", "", message or "")
    if re.search(r"(?:今日|今天|每日|每天|当天).{0,12}(?:下载|额度|配额).{0,12}(?:上限|用完|用尽|耗尽)", text):
        raise SubHDRestricted("SubHD 今日下载次数已达上限", daily=True)
    if re.search(r"(?:需要|请先|请完成|需进行).{0,8}公众号验证", text):
        raise SubHDRestricted("SubHD 需要公众号验证，请先完成授权", verification=True)
    if limit or re.search(r"(?:请求|下载|访问)(?:(?:过于|太)频繁|频率过高)|下载次数已达上限", text):
        raise SubHDRestricted("SubHD 已限制下载，请稍后重试")


def active_pause(owner) -> SubHDPause | None:
    # The plugin owns the queue. Services and providers are rebuilt between jobs.
    pause = getattr(owner, "_subhd_auto_pause", None)
    return pause if pause and pause.retry_at > time() else None


def queue_pause(owner) -> SubHDPause | None:
    pause = active_pause(owner)
    if pause and owner._online_provider_ids == ["subhd"] and owner._auto_transfer_subtitle_strategy != "ai_source_only":
        return pause
    return None


def clear_pause(owner, *, verified_only: bool = False) -> None:
    pause = active_pause(owner)
    if not pause or (verified_only and not pause.verification):
        return
    owner._subhd_auto_pause = None
    wakeup = getattr(owner, "_auto_transfer_wakeup", None)
    if wakeup:
        wakeup.set()

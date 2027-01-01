from __future__ import annotations

import hashlib
import json
import re
import shutil
from collections.abc import Callable
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Lock
from time import monotonic
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from app.sdk.config import settings

from .shared import _looks_like_html_bytes
from .subhd_cache import SubHDDownloadCache

_PROFILE_LOCK = Lock()
_QUOTA_MESSAGE = "今日下载次数已达上限"
_QUOTA_COOLDOWN = 30 * 60
# Providers are recreated between jobs. Access only under _PROFILE_LOCK.
_quota_until: dict[Path, float] = {}

_PAGE_TIMEOUT = 30_000
_DOWNLOAD_LIMIT = 50 * 1024 * 1024
_WECHAT_TIMEOUT = 300
_WECHAT_STATUS_GRACE = 4.5
_DOWNLOAD_TIMEOUT = 30
_WECHAT_BOX = ".download-wechat"
_WECHAT_CODE = ".download-wechat-code"
_SUBMIT = ".download-submit"
VALIDITY = timedelta(days=30)
REMIND_BEFORE = timedelta(days=3)

WeChatProgress = Callable[[str], None]


def _origin(url: str) -> tuple:
    parsed = urlsplit(url)
    return parsed.scheme, parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80)


def _capture_alerts(page) -> list[str]:
    messages = []

    def dismiss(dialog):
        messages.append(dialog.message)
        dialog.dismiss()

    page.on("dialog", dismiss)
    return messages


class SubHDBrowser:
    def __init__(self, data_path: Path, root_url: str, use_proxy: bool):
        self.root_url = root_url
        self.origin = _origin(root_url)
        key = hashlib.sha256(repr((self.origin, use_proxy)).encode()).hexdigest()[:16]
        self.profile = data_path / "subhd_browser" / key
        self.state_file = self.profile.parent / f"{key}.json"
        proxies = getattr(settings, "PROXY", None) or {}
        self.proxy = (proxies.get(self.origin[0]) or proxies.get("https")) if use_proxy else None

    def download(
        self,
        page_url: str,
        progress: WeChatProgress | None = None,
    ) -> tuple[str, bytes]:
        match = re.fullmatch(r"/(?:a|down)/([A-Za-z0-9_-]+)", urlsplit(page_url).path)
        if _origin(page_url) != self.origin or not match:
            raise ValueError("SubHD 下载链接不属于已配置的站点")
        with self._lock():
            state = self.state()
            profile = self._profile_slot(state["slot"])
            subtitle_id = match.group(1)
            cache = SubHDDownloadCache(profile)
            # Interactive previews always fetch the latest copy from SubHD.
            if progress is None:
                cached = cache.get(subtitle_id)
                if cached is not None:
                    return cached
                if _quota_until.get(self.profile, 0) > monotonic():
                    raise ValueError(f"SubHD {_QUOTA_MESSAGE}，已暂缓自动下载")
            with self._open(profile) as page:
                download_page = self._open_download_page(page, subtitle_id)
                result = self._click_and_read(download_page, progress, lambda: self._record(state["slot"]))
            cache.store(subtitle_id, *result)
            return result

    def renew(self, progress: WeChatProgress) -> dict:
        with self._lock():
            slot = "renew" if self.state()["slot"] == "main" else "main"
            profile = self._profile_slot(slot)
            if profile.exists():
                shutil.rmtree(profile)
            with self._open(profile) as page:
                response = page.goto(self.root_url, wait_until="domcontentloaded", timeout=_PAGE_TIMEOUT)
                if not response or not response.ok or _origin(page.url) != self.origin:
                    raise ValueError("SubHD 首页无法访问")
                links = page.locator('a[href^="/a/"]')
                links.first.wait_for(state="attached", timeout=_PAGE_TIMEOUT)
                links = links.evaluate_all("(links) => links.map(link => link.getAttribute('href'))")
                subtitle_ids = [
                    match.group(1) for link in links
                    if (match := re.fullmatch(r"/a/([A-Za-z0-9_-]+)", link or ""))
                ]
                if not subtitle_ids:
                    raise ValueError("SubHD 首页没有可用的字幕验证入口")
                download_page = self._open_download_page(page, subtitle_ids[0])
                self._click_and_read(
                    download_page, progress, lambda: None, verify_only=True
                )
            progress("")
            self._record(slot)
            return self.state()

    def _profile_slot(self, slot: str) -> Path:
        return self.profile if slot == "main" else self.profile.with_name(self.profile.name + "-renew")

    def state(self) -> dict:
        try:
            data = json.loads(self.state_file.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {"slot": "main", "verified_at": None, "expires_at": None}
        return data

    def _save_state(self, data: dict):
        self.state_file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        temporary = self.state_file.with_suffix(".tmp")
        temporary.write_text(json.dumps(data), encoding="utf-8")
        temporary.replace(self.state_file)

    def _record(self, slot: str):
        now = datetime.now(UTC)
        self._save_state({
            "slot": slot, "verified_at": now.isoformat(),
            "expires_at": (now + VALIDITY).isoformat(),
        })

    def reminder_due(self) -> bool:
        state = self.state()
        if not state["expires_at"]:
            return False
        expires_at = datetime.fromisoformat(state["expires_at"])
        now = datetime.now(ZoneInfo(settings.TZ))
        return (
            expires_at - REMIND_BEFORE <= now < expires_at
            and state.get("last_reminder_date") != now.date().isoformat()
        )

    def mark_reminded(self):
        # The renewal callback already holds the profile lock.
        today = datetime.now(ZoneInfo(settings.TZ)).date().isoformat()
        self._save_state({**self.state(), "last_reminder_date": today})

    @staticmethod
    @contextmanager
    def _lock():
        if not _PROFILE_LOCK.acquire(blocking=False):
            raise ValueError("SubHD 有一项下载正在使用浏览器，请等它完成后再试")
        try:
            yield
        finally:
            _PROFILE_LOCK.release()

    @contextmanager
    def _open(self, profile):
        from cloakbrowser import launch_persistent_context
        from playwright.sync_api import Error as BrowserError

        try:
            profile.mkdir(parents=True, exist_ok=True, mode=0o700)
            context = launch_persistent_context(
                user_data_dir=profile,
                headless=True,
                proxy=self.proxy,
                stealth_args=False,
                accept_downloads=True,
            )
            try:
                yield context.pages[0] if context.pages else context.new_page()
            finally:
                context.close()
        except BrowserError as exc:
            raise ValueError("SubHD 浏览器未能打开下载页面或取回文件，请重试") from exc

    def _site_error(self, text: str) -> ValueError:
        message = " ".join(text.split())[:200]
        if _QUOTA_MESSAGE in message:
            _quota_until[self.profile] = monotonic() + _QUOTA_COOLDOWN
        return ValueError(f"SubHD {message}")

    def _open_download_page(self, detail, subtitle_id: str):
        from playwright.sync_api import Error as BrowserError

        response = detail.goto(
            f"{self.root_url}/a/{subtitle_id}", wait_until="domcontentloaded", timeout=_PAGE_TIMEOUT
        )
        if not response or not response.ok or _origin(detail.url) != self.origin:
            raise ValueError("SubHD 字幕详情页无法访问")
        # SubHD opens a blank tab first. On rejection it closes that tab and
        # reports the reason on the original page, before /down/ can load.
        alerts = _capture_alerts(detail)
        try:
            with detail.expect_popup(timeout=_PAGE_TIMEOUT) as opened:
                detail.locator(".subtitle-prepare-download").first.click(timeout=_PAGE_TIMEOUT)
            page = opened.value
            page.wait_for_url(
                lambda url: _origin(url) == self.origin and urlsplit(url).path.startswith("/down/"),
                wait_until="domcontentloaded",
                timeout=_PAGE_TIMEOUT,
            )
        except BrowserError as exc:
            if not alerts:
                raise
            raise self._site_error(alerts[0]) from exc
        _quota_until.pop(self.profile, None)
        return page

    def _click_and_read(self, page, progress: WeChatProgress | None, verified, *, verify_only=False):
        files = []
        alerts = _capture_alerts(page)
        page.on("download", lambda download: files.append(download))
        button = page.locator(_SUBMIT).first
        button.wait_for(timeout=_PAGE_TIMEOUT)
        wechat = page.locator(_WECHAT_BOX)
        code_box = page.locator(_WECHAT_CODE)
        limit = page.locator(".download-limit")
        turnstile = page.locator(".download-turnstile")
        deadline = monotonic() + _DOWNLOAD_TIMEOUT
        wechat_deadline = None
        last_code = ""
        clicked = False
        tries = 0
        prompted = False
        while not files:
            if progress:
                shown_code = last_code if wechat_deadline and (
                    monotonic() >= wechat_deadline - _WECHAT_TIMEOUT + _WECHAT_STATUS_GRACE
                ) else ""
                progress(shown_code)
                prompted = prompted or bool(shown_code)
            if alerts or limit.is_visible():
                raise self._site_error(alerts[0] if alerts else limit.inner_text())
            needs_wechat = wechat.is_visible()
            if needs_wechat:
                clicked = False
                code = code_box.inner_text(timeout=1500).strip()
                if re.fullmatch(r"[0-9]{6}", code):
                    if last_code != code:
                        wechat_deadline = monotonic() + _WECHAT_TIMEOUT
                        last_code = code
                    if progress is None and monotonic() >= wechat_deadline - _WECHAT_TIMEOUT + _WECHAT_STATUS_GRACE:
                        raise ValueError("SubHD 需要公众号验证，请从在线字幕下载预览完成一次授权")
                else:
                    message = wechat.locator(".download-wechat-message").text_content(timeout=1500) or ""
                    if "失效" in message or "获取数字失败" in message:
                        raise ValueError(message)
            elif last_code:
                if prompted:
                    verified()
                    if verify_only:
                        return None
                last_code = ""
                wechat_deadline = None
                deadline = monotonic() + _DOWNLOAD_TIMEOUT
                prompted = False
            if verify_only and not needs_wechat and button.is_enabled():
                raise ValueError("SubHD 当前没有提供公众号验证，请稍后重试")
            if not clicked and not needs_wechat and button.is_enabled():
                tries += 1
                if tries > 3:
                    raise ValueError("SubHD 多次要求验证，请重新打开下载页重试")
                button.click(timeout=4000)
                clicked = True
                deadline = monotonic() + _DOWNLOAD_TIMEOUT
            elif turnstile.is_visible() and not button.is_enabled():
                clicked = False
            if monotonic() > (wechat_deadline or deadline):
                if last_code:
                    raise ValueError("SubHD 公众号验证数字已过期，请重新下载生成新数字")
                if turnstile.is_visible():
                    raise ValueError("SubHD 页面仍要求人机验证，请在官网完成该次下载")
                raise ValueError("等待 SubHD 返回字幕文件超时")
            page.wait_for_timeout(400)
        if progress:
            progress("")
        download = files[0]
        path = download.path()
        if path.stat().st_size > _DOWNLOAD_LIMIT:
            raise ValueError("SubHD 字幕文件超过 50 MB")
        content = path.read_bytes()
        if not content or _looks_like_html_bytes(content):
            raise ValueError("SubHD 未返回有效的字幕文件")
        return download.suggested_filename, content

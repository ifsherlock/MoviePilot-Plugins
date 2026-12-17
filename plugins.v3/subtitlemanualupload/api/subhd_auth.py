from __future__ import annotations

from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool

from app.schemas.types import NotificationType
from app.sdk.logging import logger

from ..online_subtitles.subhd_access import clear_pause
from .online_download_tasks import online_download_tasks


def _browser(owner):
    return owner.services.online_subtitles().providers["subhd"].browser


def _start(owner, browser, *, reminder: bool = False):
    def renew(progress):
        sent = False

        def report(code):
            nonlocal sent
            progress(code)
            if not (reminder and code and not sent and browser.reminder_due()):
                return
            sent = True
            try:
                owner.post_message(
                    mtype=NotificationType.Plugin,
                    title="SubHD 验证即将到期",
                    text=f"请在微信里把 {code} 发给公众号「火星研究社」续期。数字约 5 分钟有效，过期后可在插件设置重新获取。",
                    save_history=False,
                )
            except Exception:
                logger.warning("[SubtitleManualUpload] SubHD 续期通知发送失败，可在设置页主动续期")
            else:
                browser.mark_reminded()

        try:
            state = browser.renew(report)
            clear_pause(owner, verified_only=True)
            return state
        except ValueError:
            if reminder and not sent:
                logger.warning("[SubtitleManualUpload] 定时续期未能获取 SubHD 验证数字")
            raise

    return online_download_tasks.start(renew, kind="subhd_auth", join=not reminder)


def check_subhd_expiry(owner):
    if not owner._subhd_auto_renew_notification:
        return
    browser = _browser(owner)
    if browser and browser.reminder_due():
        try:
            _start(owner, browser, reminder=True)
        except ValueError:
            # A download is active. The next scheduled check will retry.
            return


class SubHDAuthApi:
    def __init__(self, owner):
        self.owner = owner

    async def status(self):
        browser = await run_in_threadpool(_browser, self.owner)
        if not browser:
            return self.owner._ok({"available": False})
        state = await run_in_threadpool(browser.state)
        return self.owner._ok({
            "available": True,
            "verified_at": state["verified_at"],
            "expires_at": state["expires_at"],
            "download_task_id": online_download_tasks.active("subhd_auth"),
        })

    async def start(self):
        browser = await run_in_threadpool(_browser, self.owner)
        if not browser:
            raise HTTPException(400, "主动验证仅支持官方 SubHD 站点")
        try:
            task_id = _start(self.owner, browser)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return self.owner._ok({"download_task_id": task_id})

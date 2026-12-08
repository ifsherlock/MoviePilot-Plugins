"""将下载模板接到 MoviePilot V3 已有的通知路由和 Telegram 发送流程。"""

from functools import wraps
from html import escape
from inspect import getattr_static

from app.application.messaging.message import MessageTemplateHelper, TemplateHelper
from app.modules.telegram.module import TelegramModule
from app.modules.telegram.telegram import Telegram
from app.schemas.types import ContentType, NotificationChannel
from app.sdk.logging import logger

from .renderer import http_url, plain_text, render_rich

# 保持为字符串，下载事务提交后的待发通知会经过 Pydantic / JSON 序列化。
_PREFIX = "mp.richdownloadnotify.html.v1:"


class TelegramHTML(str):
    """字符串本体是普通通知，宿主富消息分块器单独读取 HTML。"""

    def __new__(cls, fallback: str, html: str):
        result = super().__new__(cls, fallback[:4000])
        result.html = html
        return result


def add_photo(html: str, image: str | None) -> str:
    image = http_url(image)
    return f'<img src="{escape(image, quote=True)}"/>\n{html}' if image else html


class DownloadHooks:
    def __init__(self, active_template):
        self._active_template = active_template
        self._installed = []

    def start(self) -> None:
        if self._installed:
            return
        render = MessageTemplateHelper.render
        telegram_body = TelegramModule._notification_rich_message
        telegram_chunks = Telegram._build_rich_message_chunks

        @wraps(render)
        def render_download(message, *args, **kwargs):
            result = render(message, *args, **kwargs)
            torrent = kwargs.get("torrentinfo")
            template = self._active_template()
            if (
                not template or result is None or result.ctype != ContentType.DownloadAdded
                or result.channel not in (None, NotificationChannel.Telegram) or torrent is None
            ):
                return result
            try:
                context = TemplateHelper().builder.build(
                    **kwargs, include_raw_objects=False, aggregate_music_album=True,
                )
                context["page_url"] = http_url(torrent.page_url)
                if not context.get("title_year"):
                    context["title_year"] = context.get("title") or context.get("torrent_title") or "资源下载"
                html = add_photo(render_rich(template, context), result.image)
            except (ValueError, TypeError, AttributeError) as error:
                logger.warning("neo通知模板渲染失败，保留普通通知：%s", error)
                return result
            result.rich_message = _PREFIX + html
            return result

        @wraps(telegram_body)
        def render_telegram(message):
            value = message.rich_message
            if message.ctype == ContentType.DownloadAdded and value and value.startswith(_PREFIX):
                if not self._active_template():
                    return None
                fallback = plain_text(message.title, message.text) or "资源开始下载"
                return TelegramHTML(fallback, value[len(_PREFIX):])
            return telegram_body(message)

        @wraps(telegram_chunks)
        def rich_chunks(value):
            if isinstance(value, TelegramHTML):
                return [{"html": value.html}]
            return telegram_chunks(value)

        # 先装发送侧，最后装渲染侧，避免并发通知生成还无法投递的正文。
        for owner, name, hook in (
            (Telegram, "_build_rich_message_chunks", rich_chunks),
            (TelegramModule, "_notification_rich_message", render_telegram),
            (MessageTemplateHelper, "render", render_download),
        ):
            previous = getattr_static(owner, name)
            replacement = staticmethod(hook)
            setattr(owner, name, replacement)
            self._installed.append((owner, name, previous, replacement))

    def stop(self) -> None:
        for owner, name, previous, replacement in reversed(self._installed):
            if getattr_static(owner, name) is replacement:
                setattr(owner, name, previous)
        self._installed.clear()

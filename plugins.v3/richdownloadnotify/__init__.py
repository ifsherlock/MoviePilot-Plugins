"""临时复刻 MoviePilot-NEO 通知模板的 MoviePilot V3 插件。"""

from threading import RLock
from typing import Literal, Optional

from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field

from app.api.dependencies.auth import get_current_active_superuser
from app.api.principal import ApiPrincipal
from app.application.configuration import get_configured_system_config
from app.chain.notification import NotificationChain
from app.modules.telegram.botapi import TelegramApiError
from app.modules.telegram.module import TelegramModule
from app.runtime.extensions.module.manager import ModuleManager
from app.schemas.types import ContentType, ModuleType, SystemConfigKey
from app.sdk.logging import logger
from app.sdk.plugin import _PluginBase

from .delivery import DownloadHooks, add_photo
from .renderer import (
    DEFAULT_PLAIN, DEFAULT_RICH, MAX_TEMPLATE, SAMPLE_TIME, VARIABLES,
    plain_html, plain_text, render_rich, sample_context, translate_plain, validate_plain,
)

_DOWNLOAD_KEY = ContentType.DownloadAdded.value
_SAMPLE_IMAGE_URL = "https://image.tmdb.org/t/p/w780/cZZ6UQBPQRX4P4n6PvDhNbBIpT3.jpg"


class TemplateSource(BaseModel):
    template: str = Field(max_length=MAX_TEMPLATE)


class TemplateEdit(TemplateSource):
    mode: Literal["rich", "plain"]
    enabled: bool = True


class TemplatePreview(TemplateSource):
    mode: Literal["rich", "plain"]
    sample: Literal["movie", "tv"] = "movie"


def _render(body: TemplatePreview):
    context = sample_context(body.sample)
    if body.mode == "rich":
        return render_rich(body.template, context)
    return validate_plain(body.template, context)


def _private_destination(user: ApiPrincipal):
    config = NotificationChain().user_repository.get_notification_settings(user.name) or {}
    target = str(config.get("telegram_userid") or "").strip()
    if not target.isascii() or not target.isdecimal() or int(target) <= 0:
        return None
    manager = ModuleManager.get_existing_instance()
    if manager is None:
        return None
    for module in manager.get_running_type_modules(ModuleType.Notification):
        if not isinstance(module, TelegramModule):
            continue
        candidates = []
        for name, channel in module.get_configs().items():
            client = module.get_instance(name)
            if not client or not client.get_state():
                continue
            if str((channel.config or {}).get("TELEGRAM_CHAT_ID")) == target:
                return client, target
            candidates.append(client)
        if candidates:
            return candidates[0], target
    return None


class RichDownloadNotify(_PluginBase):
    """保留原插件标识与配置，提供 neo 通知模板编辑和下载通知接入。"""

    plugin_name = "neo通知模板"
    plugin_desc = "临时插件，用以复刻 MoviePilot-NEO 的通知模板富文本通知；内置资源下载模板。"
    plugin_icon = "https://telegram.org/img/t_logo.svg"
    plugin_version = "1.0.3"
    plugin_author = "ifsherlock"
    author_url = "https://github.com/ifsherlock"
    plugin_config_prefix = "richdownloadnotify_"
    plugin_order = 30
    auth_level = 1

    _hooks: Optional[DownloadHooks] = None
    _settings = (True, DEFAULT_RICH)
    _writes = RLock()

    def init_plugin(self, config: Optional[dict] = None) -> None:
        config = config or {}
        source = config.get("rich_template")
        self._settings = (
            bool(config.get("enabled", True)),
            source if isinstance(source, str) and source.strip() else DEFAULT_RICH,
        )
        if self._hooks is None:
            self._hooks = DownloadHooks(self._active_template)
            self._hooks.start()

    def _active_template(self) -> str | None:
        enabled, template = self._settings
        return template if enabled else None

    def get_state(self) -> bool:
        return self._settings[0]

    @staticmethod
    def get_command():
        return []

    @staticmethod
    def get_render_mode():
        return "vue", "dist/assets"

    def get_form(self):
        return None, {"enabled": self._settings[0], "rich_template": self._settings[1]}

    def get_page(self):
        return []

    def get_api(self):
        return [
            {"path": path, "endpoint": endpoint, "methods": [method], "auth": "bear"}
            for path, method, endpoint in (
                ("/editor", "GET", self.editor),
                ("/editor", "PUT", self.save),
                ("/preview", "POST", self.preview),
                ("/translate", "POST", self.translate),
                ("/test", "POST", self.test_notification),
            )
        ]

    def editor(self, user: ApiPrincipal = Depends(get_current_active_superuser)):
        templates = get_configured_system_config().get(SystemConfigKey.NotificationTemplates) or {}
        enabled, template = self._settings
        return {
            "enabled": enabled,
            "rich_template": template,
            "default_rich_template": DEFAULT_RICH,
            "plain_template": templates.get(_DOWNLOAD_KEY) or DEFAULT_PLAIN,
            "default_plain_template": DEFAULT_PLAIN,
            "variables": [{"name": name, "label": label} for name, label in VARIABLES.items()],
            "can_test": _private_destination(user) is not None,
            "sample_time": SAMPLE_TIME,
        }

    def preview(self, body: TemplatePreview, _: ApiPrincipal = Depends(get_current_active_superuser)):
        try:
            result = _render(body)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        return {"html": result if body.mode == "rich" else plain_html(result)}

    def translate(self, body: TemplateSource, _: ApiPrincipal = Depends(get_current_active_superuser)):
        try:
            return {"template": translate_plain(body.template)}
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

    def save(self, body: TemplateEdit, _: ApiPrincipal = Depends(get_current_active_superuser)):
        try:
            for sample in ("movie", "tv"):
                _render(TemplatePreview(template=body.template, mode=body.mode, sample=sample))
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        with self._writes:
            if body.mode == "plain":
                config = get_configured_system_config()
                templates = dict(config.get(SystemConfigKey.NotificationTemplates) or {})
                if templates.get(_DOWNLOAD_KEY) != body.template:
                    templates[_DOWNLOAD_KEY] = body.template
                    if config.set(SystemConfigKey.NotificationTemplates, templates) is False:
                        raise HTTPException(status_code=500, detail="普通模板保存失败")
            elif self._settings != (body.enabled, body.template):
                if self.update_config({"enabled": body.enabled, "rich_template": body.template}) is False:
                    raise HTTPException(status_code=500, detail="富消息模板保存失败")
                self._settings = body.enabled, body.template
        return {"success": True}

    def test_notification(self, body: TemplatePreview, user: ApiPrincipal = Depends(get_current_active_superuser)):
        destination = _private_destination(user)
        if not destination:
            raise HTTPException(status_code=409, detail="请先绑定管理员自己的 Telegram 私聊账号并启用 Telegram 通知")
        try:
            result = _render(body)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        client, target = destination
        # 用当前管理员的私聊 ID 按正常通知方式试发，和实际下载提醒使用相同的通知选项。
        if body.mode == "plain":
            sent = client.send_msg(
                title=f"【测试】{result.get('title') or ''}", text=plain_text(None, result.get("text")),
                image=_SAMPLE_IMAGE_URL, userid=target, private_delivery=True, parse_mode="plain",
            )
            if not sent.get("success"):
                raise HTTPException(status_code=502, detail="Telegram 未确认普通测试消息送达")
        else:
            try:
                markup = add_photo("<p>【测试】</p>" + result, _SAMPLE_IMAGE_URL)
                sent = client._api.send_rich_message(chat_id=target, rich_message={"html": markup})
            except TelegramApiError as error:
                logger.warning("neo通知模板试发被 Telegram 拒绝：%s", error)
                raise HTTPException(status_code=502, detail="Telegram 拒绝富消息，请查看 MoviePilot 日志") from error
            except Exception as error:
                logger.warning("neo通知模板试发失败：%s", type(error).__name__)
                raise HTTPException(status_code=502, detail="Telegram 富消息发送未确认，请查看网络和渠道配置") from error
            if not sent.get("message_id"):
                raise HTTPException(status_code=502, detail="Telegram 未确认富消息送达")
        return {"success": True, "message": "已发送到你的 Telegram 私聊，使用普通提醒"}

    def stop_service(self):
        if self._hooks is not None:
            self._hooks.stop()
            self._hooks = None

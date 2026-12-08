"""Load the real plugin against per-test, in-memory MoviePilot dependencies."""

import importlib.util
import sys
from enum import Enum
from html.parser import HTMLParser
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock

import pytest


PLUGIN_ROOT = Path(__file__).resolve().parents[3] / "plugins.v3" / "richdownloadnotify"
PACKAGE_NAME = "_test_neo_notification"


def load_module(monkeypatch, name, path, *, package=False):
    spec = importlib.util.spec_from_file_location(
        name, path, submodule_search_locations=[str(path.parent)] if package else None
    )
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, module)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def renderer(monkeypatch):
    return load_module(monkeypatch, "_test_neo_renderer", PLUGIN_ROOT / "renderer.py")


class ParsedHTML(HTMLParser):
    def __init__(self, source):
        super().__init__(convert_charrefs=True)
        self.elements = []
        self.text_parts = []
        self.cells = []
        self._cell = None
        self.feed(source)
        self.close()

    def handle_starttag(self, tag, attrs):
        self.elements.append((tag, dict(attrs)))
        if tag in {"td", "th"}:
            self._cell = []

    def handle_endtag(self, tag):
        if tag in {"td", "th"} and self._cell is not None:
            self.cells.append("".join(self._cell).strip())
            self._cell = None

    def handle_data(self, data):
        self.text_parts.append(data)
        if self._cell is not None:
            self._cell.append(data)

    @property
    def text(self):
        return "".join(self.text_parts)

    @property
    def tags(self):
        return [tag for tag, _ in self.elements]

    @property
    def links(self):
        return [attrs["href"] for tag, attrs in self.elements if tag == "a"]


@pytest.fixture
def parse_html():
    return ParsedHTML


@pytest.fixture
def host(monkeypatch):
    # Other suites may have loaded their own app stubs. Restore those on teardown.
    for name in tuple(sys.modules):
        if name == "app" or name.startswith("app."):
            monkeypatch.delitem(sys.modules, name)

    def install_module(name, **attributes):
        if name not in sys.modules:
            module = ModuleType(name)
            module.__path__ = []
            monkeypatch.setitem(sys.modules, name, module)
            parent, _, child = name.rpartition(".")
            if parent:
                setattr(install_module(parent), child, module)
        module = sys.modules[name]
        vars(module).update(attributes)
        return module

    class ContentType(Enum):
        DownloadAdded = "download.added"
        TransferComplete = "transfer.complete"

    class NotificationChannel(Enum):
        Telegram = "telegram"
        WeChat = "wechat"

    class SystemConfigKey(Enum):
        NotificationTemplates = "notification_templates"

    class PluginBase:
        def __init__(self):
            self.update_config = Mock(return_value=True)

    context = {"title_year": "Example Film (2024)"}
    builder = SimpleNamespace(build=Mock(side_effect=lambda **kwargs: dict(context)))
    original_render = Mock(side_effect=lambda message, *args, **kwargs: message)
    original_body = Mock(return_value="host rich body")
    original_chunks = Mock(side_effect=lambda value: [{"text": str(value)}])

    class MessageTemplateHelper:
        render = staticmethod(original_render)

    class TelegramModule:
        _notification_rich_message = staticmethod(original_body)

    class Telegram:
        _build_rich_message_chunks = staticmethod(original_chunks)

    values = {SystemConfigKey.NotificationTemplates: {}}

    def set_config(key, value):
        values[key] = value
        return True

    config = SimpleNamespace(
        values=values, get=Mock(side_effect=values.get), set=Mock(side_effect=set_config)
    )
    logger = Mock()
    user_repository = SimpleNamespace(get_notification_settings=Mock(return_value={}))
    install_module("app.api.dependencies.auth", get_current_active_superuser=Mock())
    install_module("app.api.principal", ApiPrincipal=SimpleNamespace)
    install_module("app.application.configuration", get_configured_system_config=lambda: config)
    install_module(
        "app.application.messaging.message",
        MessageTemplateHelper=MessageTemplateHelper,
        TemplateHelper=lambda: SimpleNamespace(builder=builder),
    )
    install_module(
        "app.chain.notification",
        NotificationChain=lambda: SimpleNamespace(user_repository=user_repository),
    )
    install_module("app.modules.telegram.botapi", TelegramApiError=type("TelegramApiError", (Exception,), {}))
    install_module("app.modules.telegram.module", TelegramModule=TelegramModule)
    install_module("app.modules.telegram.telegram", Telegram=Telegram)
    install_module(
        "app.runtime.extensions.module.manager",
        ModuleManager=SimpleNamespace(get_existing_instance=Mock(return_value=None)),
    )
    install_module(
        "app.schemas.types",
        ContentType=ContentType,
        NotificationChannel=NotificationChannel,
        ModuleType=SimpleNamespace(Notification="notification"),
        SystemConfigKey=SystemConfigKey,
    )
    install_module("app.sdk.logging", logger=logger)
    install_module("app.sdk.plugin", _PluginBase=PluginBase)

    # Register every relative import with monkeypatch so none survives this test.
    package = ModuleType(PACKAGE_NAME)
    package.__path__ = [str(PLUGIN_ROOT)]
    monkeypatch.setitem(sys.modules, PACKAGE_NAME, package)
    rendering = load_module(monkeypatch, f"{PACKAGE_NAME}.renderer", PLUGIN_ROOT / "renderer.py")
    delivery = load_module(monkeypatch, f"{PACKAGE_NAME}.delivery", PLUGIN_ROOT / "delivery.py")
    module = load_module(monkeypatch, PACKAGE_NAME, PLUGIN_ROOT / "__init__.py", package=True)
    return SimpleNamespace(
        module=module, renderer=rendering, delivery=delivery, config=config,
        ContentType=ContentType, NotificationChannel=NotificationChannel,
        templates_key=SystemConfigKey.NotificationTemplates,
        download_key=ContentType.DownloadAdded.value,
        MessageTemplateHelper=MessageTemplateHelper, TelegramModule=TelegramModule,
        Telegram=Telegram, context=context, builder=builder, logger=logger,
        original_render=original_render, original_body=original_body,
        original_chunks=original_chunks,
    )


@pytest.fixture
def plugin(host):
    instance = host.module.RichDownloadNotify()
    yield instance
    instance.stop_service()


@pytest.fixture
def hooks(host):
    state = SimpleNamespace(template='<b>{{ title_year }}</b><a href="{{ page_url }}">torrent</a>')
    instance = host.delivery.DownloadHooks(lambda: state.template)
    yield instance, state
    instance.stop()


@pytest.fixture
def message(host):
    return SimpleNamespace(
        ctype=host.ContentType.DownloadAdded, channel=host.NotificationChannel.Telegram,
        title="Plain title", text="Plain body", image=None, rich_message=None,
    )

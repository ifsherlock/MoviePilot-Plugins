from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = REPO_ROOT / "scripts" / "subtitlemanualupload_frontend_inventory.py"
APP_PAGE = REPO_ROOT / "plugins.v2" / "subtitlemanualupload" / "src" / "components" / "AppPage.vue"
MATCH_HISTORY_PANEL = APP_PAGE.parent / "MatchHistoryPanel.vue"
MEDIA_SEARCH_PANEL = APP_PAGE.parent / "MediaSearchPanel.vue"
AUTO_QUEUE_DIALOG = APP_PAGE.parent / "AutoTransferQueueDialog.vue"
ONLINE_DIALOG = APP_PAGE.parent / "OnlineSubtitleDialog.vue"
AI_TASKS_COMPOSABLE = APP_PAGE.parents[1] / "composables" / "useAiTasks.js"
AUTO_QUEUE_COMPOSABLE = APP_PAGE.parents[1] / "composables" / "useAutoTransferQueue.js"
SUBTITLE_API = APP_PAGE.parents[1] / "api" / "subtitleManualUploadApi.js"


def load_inventory_module():
    spec = importlib.util.spec_from_file_location("subtitlemanualupload_frontend_inventory", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_frontend_inventory_cli_outputs_valid_json_with_core_fields():
    completed = subprocess.run(
        [sys.executable, str(SCRIPT_PATH), "--details"],
        cwd=REPO_ROOT,
        check=True,
        capture_output=True,
        text=True,
    )

    inventory = json.loads(completed.stdout)

    assert inventory["target"] == "plugins.v2/subtitlemanualupload/src/components/AppPage.vue"
    assert inventory["line_count"] == len(APP_PAGE.read_text(encoding="utf-8").splitlines())
    assert inventory["sections"]["template"]["sha256"]
    assert inventory["sections"]["style_scoped"]["sha256"]
    assert inventory["sections"]["script"]["attrs"] == "setup"
    assert inventory["sections"]["style_scoped"]["attrs"] == "scoped"
    component_paths = {item["path"] for item in inventory["component_templates"]}
    assert "plugins.v2/subtitlemanualupload/src/components/MediaGrid.vue" in component_paths
    assert "plugins.v2/subtitlemanualupload/src/components/TargetDetailPanel.vue" in component_paths
    assert "plugins.v2/subtitlemanualupload/src/components/AiTaskDialog.vue" in component_paths
    assert "plugins.v2/subtitlemanualupload/src/components/AutoTransferQueueDialog.vue" in component_paths
    assert "plugins.v2/subtitlemanualupload/src/components/MatchHistoryPanel.vue" in component_paths
    assert "plugins.v2/subtitlemanualupload/src/components/OnlineSubtitleDialog.vue" in component_paths
    assert "plugins.v2/subtitlemanualupload/src/components/UploadDialog.vue" in component_paths
    assert "plugins.v2/subtitlemanualupload/src/mobile/MobileSubtitlePage.vue" in component_paths
    assert "plugins.v2/subtitlemanualupload/src/mobile/MobileSubtitleHome.vue" in component_paths
    assert "plugins.v2/subtitlemanualupload/src/mobile/MobileSubtitleDetail.vue" in component_paths
    component_style_paths = {item["path"] for item in inventory["component_styles"]}
    assert "plugins.v2/subtitlemanualupload/src/components/MediaSearchPanel.vue" in component_style_paths
    assert "plugins.v2/subtitlemanualupload/src/components/TargetDetailPanel.vue" in component_style_paths
    assert "plugins.v2/subtitlemanualupload/src/components/AiTaskDialog.vue" in component_style_paths
    assert "plugins.v2/subtitlemanualupload/src/components/AutoTransferQueueDialog.vue" in component_style_paths
    assert "plugins.v2/subtitlemanualupload/src/components/MatchHistoryPanel.vue" in component_style_paths
    assert "plugins.v2/subtitlemanualupload/src/components/OnlineSubtitleDialog.vue" in component_style_paths
    assert "plugins.v2/subtitlemanualupload/src/components/UploadDialog.vue" in component_style_paths
    assert "plugins.v2/subtitlemanualupload/src/mobile/MobileSubtitleHome.vue" in component_style_paths
    assert "plugins.v2/subtitlemanualupload/src/mobile/MobileSubtitleDetail.vue" in component_style_paths


def test_frontend_inventory_reports_app_page_contract_surfaces():
    inventory_module = load_inventory_module()
    inventory = inventory_module.build_inventory(details=True)

    expose_keys = set(inventory["define_expose_keys"])
    assert {"loadStatus", "refreshIndex", "runSearch", "onlineSearching"} <= expose_keys

    endpoints = {(item["method"], item["endpoint"]) for item in inventory["endpoints"]}
    assert ("GET", "/status") in endpoints
    assert ("POST", "/ai_tasks") in endpoints
    assert ("POST", "/online_search_provider") in endpoints
    assert any(endpoint.startswith("/targets?") for _, endpoint in endpoints)

    classes = inventory["css_class_inventory"]
    assert "subtitle-upload-page" in classes["template_classes"]
    assert "subtitle-upload-page" in classes["style_class_selectors"]
    assert "hero-card" not in classes["template_classes"]
    assert "media-card" in classes["template_classes"]
    assert "ai-status-strip" in classes["template_classes"]
    assert "mobile-search-dock" in classes["template_classes"]

    texts = inventory["visible_text_inventory"]["all_static_texts"]
    assert "海拉鲁字幕大师" in texts
    assert "匹配历史" in texts
    assert "搜索此集在线字幕" in texts


def test_mobile_copy_and_history_layout_stay_isolated_from_desktop_defaults():
    history_source = MATCH_HISTORY_PANEL.read_text(encoding="utf-8")
    online_source = ONLINE_DIALOG.read_text(encoding="utf-8")

    assert "mobile: { type: Boolean, default: false }" in history_source
    assert "mobile: { type: Boolean, default: false }" in online_source
    assert "mobileHistoryMeta" in history_source
    assert ".mobile-history-list .media-copy h3" in history_source
    assert "-webkit-line-clamp: 2" in history_source
    assert "mobile-subtitle-badge" in history_source
    assert "正在搜索字幕" in online_source
    assert "搜索无结果，请手动搜索" in online_source
    assert "mobile-online-back-btn" in online_source


def test_mobile_icon_actions_have_accessible_names_in_both_versions():
    for version in ("plugins.v2", "plugins.v3"):
        src = REPO_ROOT / version / "subtitlemanualupload" / "src"
        for component, search, upload in (
            ("MobileSubtitleDetail", "批量搜索在线字幕", "批量上传字幕"),
            ("MobileTargetCard", "搜索此集在线字幕", "上传此集字幕"),
        ):
            template = (src / "mobile" / f"{component}.vue").read_text(encoding="utf-8")
            for icon, label in (("mdi-cloud-search-outline", search), ("mdi-file-upload-outline", upload)):
                button = template.split(f'icon="{icon}"', 1)[1].split("/>", 1)[0]
                assert f'aria-label="{label}"' in button
                assert f'title="{label}"' in button

        tasks = REPO_ROOT / version / "autosubv3" / "src" / "components"
        toolbar = (tasks / "tasks" / "TaskToolbar.vue").read_text(encoding="utf-8")
        assert ':aria-label="sortLabel"' in toolbar
        assert ':aria-label="selectLabel"' in toolbar
        assert ':aria-pressed="allVisibleSelected"' in toolbar


def test_mobile_fields_and_host_feedback_in_both_versions():
    for version in ("plugins.v2", "plugins.v3"):
        components = REPO_ROOT / version / "subtitlemanualupload" / "src" / "components"
        select = (components / "MultiSelect.vue").read_text(encoding="utf-8")
        assert ':mobile-layout="false"' in select
        assert '已选 ${modelValue.length} 项' in select
        assert "$emit('update:modelValue', $event)" in select
        for page in (components / "AppPage.vue", REPO_ROOT / version / "autosubv3" / "src" / "components" / "Page.vue"):
            source = page.read_text(encoding="utf-8")
            assert "inject('moviepilot:toast', null)" in source
            assert "VSnackbar" not in source


def test_desktop_header_and_auto_queue_copy_have_single_owners():
    app_source = APP_PAGE.read_text(encoding="utf-8")
    search_source = MEDIA_SEARCH_PANEL.read_text(encoding="utf-8")
    history_source = MATCH_HISTORY_PANEL.read_text(encoding="utf-8")
    queue_source = AUTO_QUEUE_DIALOG.read_text(encoding="utf-8")

    assert "hero-card" not in app_source
    assert "选择本地已有资源" not in search_source
    assert "自动入库队列" in search_source
    assert "自动入库队列" in queue_source
    assert "入库自动字幕队列" not in search_source
    assert "入库自动字幕队列" not in queue_source
    assert "auto-queue-entry" not in history_source


def test_ai_batch_dialog_and_auto_queue_actions_keep_single_frontend_owners():
    app_source = APP_PAGE.read_text(encoding="utf-8")
    ai_source = AI_TASKS_COMPOSABLE.read_text(encoding="utf-8")
    queue_source = AUTO_QUEUE_DIALOG.read_text(encoding="utf-8")
    queue_composable = AUTO_QUEUE_COMPOSABLE.read_text(encoding="utf-8")
    api_source = SUBTITLE_API.read_text(encoding="utf-8")

    assert "openAiTaskDialog(null, { targets: batchUploadTargets.value })" in ai_source
    assert "openAiTaskDialog," in app_source
    assert "aiDialogHasScopeTargets" in app_source
    assert "VTooltip" in queue_source
    assert "-webkit-line-clamp: 2" in queue_source
    assert "强制入库" in queue_source
    assert "清空历史" in queue_source
    assert "retryAutoTransferTask" in queue_composable
    assert "clearAutoTransferHistory" in queue_composable
    assert "'/auto_transfer_queue/retry'" in api_source
    assert "'/auto_transfer_queue/clear_history'" in api_source

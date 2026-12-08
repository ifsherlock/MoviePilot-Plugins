from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from collections import OrderedDict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from fastapi import HTTPException, Request
from starlette.datastructures import UploadFile

from app.sdk.config import settings
from app.sdk.media import MetaInfoPath
from app.sdk.logging import logger
from app.plugins import _PluginBase

try:
    from app.sdk.plugins import PluginManager
except Exception:
    PluginManager = None

try:
    from app.chain.tmdb import TmdbChain
except Exception:
    TmdbChain = None

try:
    from app.schemas.types import MediaType
except Exception:
    class _NoopMediaType:
        MOVIE = "movie"
        TV = "tv"

    MediaType = _NoopMediaType

try:
    from app.sdk.events import eventmanager, Event as MPEvent
    from app.schemas.types import EventType
except Exception:
    class _NoopEventManager:
        @staticmethod
        def register(_event_type):
            def decorator(func):
                return func

            return decorator

    class _NoopEventType:
        TransferComplete = "transfer.complete"

    eventmanager = _NoopEventManager()
    MPEvent = Any
    EventType = _NoopEventType

from .matching.subtitle_formats import SUBTITLE_EXTS
from .online.online_subtitle import (
    OnlineSubtitleSearchService,
    build_search_keywords,
    check_online_rate_limit,
    extract_title_aliases,
)
from .config.config_schema import (
    AUTO_MULTI_SUBTITLE_MODES,
    AUTO_TRANSFER_SUBTITLE_STRATEGIES,
    AUTO_TRANSFER_SUBTITLE_STRATEGY_ALIASES,
    AVAILABLE_ONLINE_PROVIDER_IDS,
    DEFAULT_ASSRT_API_URL,
    DEFAULT_ENGINE,
    DEFAULT_ONLINE_PROVIDER_IDS,
    DEFAULT_OPENSUBTITLES_API_URL,
    DEFAULT_PROVIDER_ROOTS,
    DEFAULT_RAR_TOOL_PATH,
    MANUAL_ONLINE_PROVIDER_IDS,
    RAR_DEPENDENCY_MODES,
    build_config_form,
    host_from_url,
    normalize_auto_multi_subtitle_mode,
    normalize_auto_transfer_subtitle_strategy,
    normalize_online_site_urls,
    normalize_plugin_config,
    normalize_provider_ids,
    normalize_rar_dependency_mode,
    normalize_root_url,
    normalize_timeline_max_offset,
    normalize_timeline_min_offset,
    normalize_timeline_vad_mode,
)
from .config.config_runtime import (
    apply_runtime_config,
    build_save_config_payload,
    reset_runtime_state,
    sync_class_runtime_config,
)
from .runtime.runtime_helpers import (
    apply_tmdb_detail as runtime_apply_tmdb_detail,
    brief_ids as runtime_brief_ids,
    cache_loaded_at as runtime_cache_loaded_at,
    decode_preview_bytes as runtime_decode_preview_bytes,
    entry_filesystem_signature as runtime_entry_filesystem_signature,
    entry_matches_keyword as runtime_entry_matches_keyword,
    entry_path_is_valid as runtime_entry_path_is_valid,
    extract_episode_hint as runtime_extract_episode_hint,
    hash_text as runtime_hash_text,
    is_stream_path as runtime_is_stream_path,
    is_upload_file as runtime_is_upload_file,
    json_clone as runtime_json_clone,
    media_type_text as runtime_media_type_text,
    normalize_text as runtime_normalize_text,
    ok_response,
    poster_url as runtime_poster_url,
    safe_int as runtime_safe_int,
    timestamp_iso as runtime_timestamp_iso,
    tmdb_aliases as runtime_tmdb_aliases,
    tmdb_detail_payload as runtime_tmdb_detail_payload,
)
from .matching.subtitle_language import (
    DEFAULT_AUTO_FORMAT_PRIORITY,
    DEFAULT_AUTO_LANGUAGE_PRIORITY,
    LANGUAGE_SUFFIX_ALIASES,
    auto_language_bucket,
    auto_subtitle_sort_key,
    detect_language_profile,
    is_chinese_language_suffix,
    language_suffix_from_filename,
    normalize_auto_format_priority,
    normalize_auto_language_key,
    normalize_auto_language_priority,
    normalize_language_suffix,
)
from .integrations.autosub_bridge import AutoSubBridge, autosub_task_summary as bridge_autosub_task_summary
from .matching.subtitle_history import SubtitleHistory
from .matching.subtitle_writer import (
    SubtitleWriter,
    backup_subtitle_if_needed as writer_backup_subtitle_if_needed,
    build_destination_name as writer_build_destination_name,
    build_write_operations as writer_build_write_operations,
    subtitle_backup_path as writer_subtitle_backup_path,
    timeline_rejection_message as writer_timeline_rejection_message,
    timeline_result_blocks_auto_write as writer_timeline_result_blocks_auto_write,
)
from .timeline.timeline_fixer import TimelineFixResult, check_timeline_fixer_dependencies, fix_subtitle_timeline
from .matching.tongwen import convert_subtitle_file_to_simplified
from .catalog.target_resolver import (
    LocalMediaCatalog,
    MediaTargetResolver,
    SubtitleInventory,
)
from .timeline.timeline_tasks import timeline_task_summary
from .auto_transfer import AutoTransferService
from .runtime.service_registry import SubtitleManualUploadServices
from .api.routes import build_api_routes
from .runtime.shell_helpers import install_shell_helpers


class SubtitleManualUpload(_PluginBase):
    plugin_name = "海拉鲁字幕大师"
    plugin_desc = "脱胎自 ChineseSubFinder，支持字幕搜索、上传、匹配、改名与智能调轴。"
    plugin_icon = "https://raw.githubusercontent.com/ifsherlock/MoviePilot-Plugins/main/icons/hyrule-subtitle-master.png"
    plugin_version = "1.2.24"
    plugin_author = "ifsherlock"
    author_url = "https://github.com/ifsherlock"
    plugin_config_prefix = "subtitlemanualupload_"
    plugin_order = 48
    auth_level = 1

    _enabled = False
    _show_sidebar_nav = True
    _rar_dependency_mode = "none"
    _rar_tool_path = DEFAULT_RAR_TOOL_PATH
    _default_online_provider_ids = list(DEFAULT_ONLINE_PROVIDER_IDS)
    _available_online_provider_ids = list(AVAILABLE_ONLINE_PROVIDER_IDS)
    _manual_online_provider_ids = list(MANUAL_ONLINE_PROVIDER_IDS)
    _online_provider_ids = list(DEFAULT_ONLINE_PROVIDER_IDS)
    _online_engine = DEFAULT_ENGINE
    _online_use_proxy = False
    _online_site_urls = dict(DEFAULT_PROVIDER_ROOTS)
    _subhd_auto_renew_notification = False
    _online_rate_records: Dict[str, List[float]] = {}
    _online_rate_limit_per_minute = 5
    _auto_transfer_queue_debounce_seconds = 3
    _auto_transfer_queue_history_limit = 200
    _transfer_auto_dedupe_seconds = 300
    _transfer_auto_recent: Dict[str, float] = {}
    _transfer_auto_lock = threading.Lock()
    _auto_transfer_tasks: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
    _auto_transfer_worker: Optional[threading.Thread] = None
    _auto_transfer_stopping = False
    _auto_season_package_cache: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
    _embedded_subtitle_probe_cache: "OrderedDict[str, List[Dict[str, Any]]]" = OrderedDict()
    _embedded_subtitle_probe_cache_max_size = 500
    _embedded_subtitle_text_codecs = {"subrip", "srt", "ass", "ssa", "webvtt", "mov_text", "text"}
    _embedded_subtitle_image_codecs = {"hdmv_pgs_subtitle", "dvd_subtitle", "dvb_subtitle", "xsub", "dvb_teletext", "eia_608"}
    _subdl_api_key = ""
    _subtitlecat_include_translations = False
    _assrt_api_key = ""
    _assrt_api_url = DEFAULT_ASSRT_API_URL
    _opensubtitles_api_key = ""
    _opensubtitles_api_url = DEFAULT_OPENSUBTITLES_API_URL
    _opensubtitles_username = ""
    _opensubtitles_password = ""
    _ai_link_enabled = True
    _traditional_to_simplified = False
    _auto_search_on_transfer = False
    _auto_transfer_retry_enabled = False
    _auto_transfer_retry_interval_hours = 24
    _auto_transfer_retry_max_attempts = 3
    _auto_skip_chinese_media_on_transfer = True
    _auto_transfer_subtitle_strategy = "online_then_ai_source"
    _auto_search_min_score = 20
    _trust_transfer_history_paths = False
    _manual_strm_enabled = False
    _manual_strm_paths = []
    _auto_search_on_manual_strm = False
    _manual_strm_watch_debounce_seconds = 2
    _manual_strm_monitor = None
    _timeline_max_offset_seconds = 120
    _timeline_min_offset_seconds = 0.2
    _timeline_vad_mode = "webrtc"
    _timeline_allow_risky_offset = False
    _cache_ttl_seconds = 1800
    _entry_map_max_size = 2000
    _media_index_cache_max_keys = 20
    _subtitle_directory_cache = OrderedDict()
    _subtitle_directory_cache_max_size = 1000
    _subtitle_directory_cache_ttl_seconds = 900
    _match_history_cache_ttl_seconds = 86400
    _match_history_validation_interval_seconds = 300
    _timeline_task_ttl_seconds = 86400
    _rar_dependency_status: Dict[str, Any] = {
        "mode": "none",
        "state": "idle",
        "message": "",
        "checked_at": "",
    }
    _entry_map: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
    _media_index_cache: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
    _cache_refreshing = False
    _cache_refresh_started_at = ""
    _cache_refresh_completed_at = ""
    _cache_refresh_error = ""
    _local_entries_cache: Dict[str, Any] = {
        "loaded_at": None,
        "entries": [],
        "media_count": 0,
        "persisted": False,
    }
    _match_history_cache: Dict[str, Any] = {
        "version": 3,
        "loaded_at": None,
        "validated_at": None,
        "signature": "",
        "items": [],
        "entry_count": 0,
        "persisted": False,
    }
    _match_history_generation = 0
    _match_history_refreshing = False
    _match_history_refresh_started_at = ""
    _match_history_refresh_completed_at = ""
    _match_history_refresh_error = ""
    _match_history_refresh_lock = threading.Lock()
    _match_history_build_lock = threading.Lock()
    _timeline_tasks: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
    _tmdb_detail_cache: Dict[str, Dict[str, Any]] = {}

    _subtitle_exts = SUBTITLE_EXTS
    _archive_exts = {".zip", ".rar", ".7z"}
    _rar_exts = {".rar"}
    _sevenzip_exts = {".7z"}
    _rar_tools = ("unar", "/usr/bin/unar")
    _sevenzip_tools = ("unar", "/usr/bin/unar")
    _rar_python_package = "rarfile"
    _rar_dependency_modes = set(RAR_DEPENDENCY_MODES)
    _auto_transfer_subtitle_strategies = set(AUTO_TRANSFER_SUBTITLE_STRATEGIES)
    _auto_multi_subtitle_modes = set(AUTO_MULTI_SUBTITLE_MODES)
    _default_auto_language_priority = list(DEFAULT_AUTO_LANGUAGE_PRIORITY)
    _default_auto_format_priority = list(DEFAULT_AUTO_FORMAT_PRIORITY)
    _auto_transfer_subtitle_strategy_aliases = dict(AUTO_TRANSFER_SUBTITLE_STRATEGY_ALIASES)
    _chinese_media_language_codes = {"zh", "cn", "zho", "cmn", "yue"}
    _chinese_media_country_codes = {"cn", "hk", "tw", "sg"}
    _chinese_media_region_names = {
        "china",
        "hong kong",
        "taiwan",
        "singapore",
        "中国",
        "大陆",
        "香港",
        "台湾",
        "新加坡",
    }
    _chinese_media_category_pattern = re.compile(r"华语|国产|大陆|内地|香港|台湾|港剧|台剧|港片|台片|港台|中国")
    _stream_exts = {".strm"}
    _default_session_hours = 24
    _language_suffix_aliases = dict(LANGUAGE_SUFFIX_ALIASES)

    def init_plugin(self, config: dict = None):
        normalized_config = normalize_plugin_config(
            config,
            subtitle_exts=self._subtitle_exts,
            default_auto_language_priority=self._default_auto_language_priority,
            default_auto_format_priority=self._default_auto_format_priority,
            available_provider_ids=self._available_online_provider_ids,
            default_provider_ids=self._default_online_provider_ids,
        )
        apply_runtime_config(self, normalized_config)
        if (config or {}).get("opensubtitles_username") and "@" in self._normalize_text((config or {}).get("opensubtitles_username")):
            logger.warning("[SubtitleManualUpload] OpenSubtitles 用户名疑似邮箱，已忽略下载认证用户名")
        sync_class_runtime_config(type(self), self)
        reset_runtime_state(self)
        self.services.local_media_catalog().restore_persisted_local_cache()
        self.services.history().restore_persisted_match_history_cache()
        self._save_config()
        self._prepare_rar_dependency()
        self.services.upload_session().cleanup_old_sessions()
        self.services.auto_transfer().start()
        self.services.manual_strm_monitor().start()

    def get_state(self) -> bool:
        return bool(self._enabled)

    @staticmethod
    def get_command() -> List[Dict[str, Any]]:
        return []

    def get_actions(self) -> List[Dict[str, Any]]:
        from .automation.workflow_actions import build_actions

        return build_actions(self)

    def get_agent_tools(self) -> List[type]:
        from .automation.agent_tools import get_agent_tools

        return get_agent_tools()

    @staticmethod
    def get_render_mode() -> Tuple[str, str]:
        return "vue", "dist/assets"

    def get_api(self) -> List[Dict[str, Any]]:
        return build_api_routes(self)

    def get_form(self) -> Tuple[List[dict], Dict[str, Any]]:
        return build_config_form(
            default_auto_language_priority=self._default_auto_language_priority,
            default_auto_format_priority=self._default_auto_format_priority,
            default_online_provider_ids=self._default_online_provider_ids,
        )

    def get_page(self) -> List[dict]:
        return []

    def get_sidebar_nav(self) -> List[Dict[str, Any]]:
        if not self.get_state() or not self._show_sidebar_nav:
            return []
        return [
            {
                "nav_key": "main",
                "title": "海拉鲁字幕大师",
                "icon": "mdi-file-upload-outline",
                "section": "organize",
                "permission": "manage",
                "order": 48,
            }
        ]

    @property
    def services(self) -> SubtitleManualUploadServices:
        registry = getattr(self, "_services_registry", None)
        if registry is None:
            registry = SubtitleManualUploadServices(self)
            self._services_registry = registry
        return registry

    def stop_service(self):
        from .api.online_download_tasks import online_download_tasks

        online_download_tasks.cancel_active()
        self.services.manual_strm_monitor().stop()
        self.services.auto_transfer().stop()

    def get_service(self) -> List[Dict[str, Any]]:
        from .api.subhd_auth import check_subhd_expiry

        return [{
            "id": "subhd_expiry",
            "name": "SubHD 公众号验证到期检查",
            "trigger": "cron",
            "func": check_subhd_expiry,
            "func_kwargs": {"owner": self},
            "kwargs": {"hour": 19, "minute": 0},
        }]

    @eventmanager.register(EventType.TransferComplete)
    def listen_transfer_complete(self, event: MPEvent):
        if not self.get_state() or not self._auto_search_on_transfer:
            return
        self.services.auto_transfer().handle_transfer_complete(event)

    def _save_config(self) -> None:
        self.update_config(build_save_config_payload(self))


install_shell_helpers(
    SubtitleManualUpload,
    upload_file_type=UploadFile,
    http_exception=HTTPException,
    settings_obj=settings,
)

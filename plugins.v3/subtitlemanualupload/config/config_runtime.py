from __future__ import annotations

import threading
from collections import OrderedDict
from typing import Any, Mapping


RUNTIME_CONFIG_FIELDS = (
    ("_enabled", "enabled"),
    ("_show_sidebar_nav", "show_sidebar_nav"),
    ("_rar_dependency_mode", "rar_dependency_mode"),
    ("_rar_tool_path", "rar_tool_path"),
    ("_online_provider_ids", "online_providers"),
    ("_online_engine", "online_engine"),
    ("_online_use_proxy", "online_use_proxy"),
    ("_online_site_urls", "online_site_urls"),
    ("_subhd_auto_renew_notification", "subhd_auto_renew_notification"),
    ("_subdl_api_key", "subdl_api_key"),
    ("_subtitlecat_include_translations", "subtitlecat_include_translations"),
    ("_assrt_api_key", "assrt_api_key"),
    ("_assrt_api_url", "assrt_api_url"),
    ("_opensubtitles_api_key", "opensubtitles_api_key"),
    ("_opensubtitles_api_url", "opensubtitles_api_url"),
    ("_opensubtitles_username", "opensubtitles_username"),
    ("_opensubtitles_password", "opensubtitles_password"),
    ("_ai_link_enabled", "ai_link_enabled"),
    ("_traditional_to_simplified", "traditional_to_simplified"),
    ("_auto_default_subtitle", "auto_default_subtitle"),
    ("_emby_refresh_after_subtitle_write", "emby_refresh_after_subtitle_write"),
    ("_auto_search_on_transfer", "auto_search_on_transfer"),
    ("_auto_transfer_retry_enabled", "auto_transfer_retry_enabled"),
    ("_auto_transfer_retry_interval_hours", "auto_transfer_retry_interval_hours"),
    ("_auto_transfer_retry_max_attempts", "auto_transfer_retry_max_attempts"),
    ("_auto_skip_chinese_media_on_transfer", "auto_skip_chinese_media_on_transfer"),
    ("_auto_transfer_subtitle_strategy", "auto_transfer_subtitle_strategy"),
    ("_trust_transfer_history_paths", "trust_transfer_history_paths"),
    ("_manual_strm_enabled", "manual_strm_enabled"),
    ("_manual_strm_paths", "manual_strm_paths"),
    ("_auto_search_on_manual_strm", "auto_search_on_manual_strm"),
    ("_auto_multi_subtitle_mode", "auto_multi_subtitle_mode"),
    ("_auto_subtitle_language_priority", "auto_subtitle_language_priority"),
    ("_auto_subtitle_language_strict", "auto_subtitle_language_strict"),
    ("_auto_subtitle_language_fallback", "auto_subtitle_language_fallback"),
    ("_auto_merge_chinese_english", "auto_merge_chinese_english"),
    ("_auto_subtitle_format_priority", "auto_subtitle_format_priority"),
    ("_auto_ass_to_srt_for_ai", "auto_ass_to_srt_for_ai"),
    ("_timeline_max_offset_seconds", "timeline_max_offset_seconds"),
    ("_timeline_min_offset_seconds", "timeline_min_offset_seconds"),
    ("_timeline_vad_mode", "timeline_vad_mode"),
    ("_timeline_allow_risky_offset", "timeline_allow_risky_offset"),
)

CLASS_RUNTIME_CONFIG_FIELDS = (
    "_rar_dependency_mode",
    "_rar_tool_path",
    "_traditional_to_simplified",
    "_auto_default_subtitle",
    "_emby_refresh_after_subtitle_write",
    "_auto_search_on_transfer",
    "_auto_transfer_retry_enabled",
    "_auto_transfer_retry_interval_hours",
    "_auto_transfer_retry_max_attempts",
    "_auto_skip_chinese_media_on_transfer",
    "_auto_transfer_subtitle_strategy",
    "_trust_transfer_history_paths",
    "_manual_strm_enabled",
    "_manual_strm_paths",
    "_auto_search_on_manual_strm",
    "_auto_multi_subtitle_mode",
    "_auto_subtitle_language_priority",
    "_auto_subtitle_language_strict",
    "_auto_subtitle_language_fallback",
    "_auto_merge_chinese_english",
    "_auto_subtitle_format_priority",
    "_auto_ass_to_srt_for_ai",
    "_timeline_max_offset_seconds",
    "_timeline_min_offset_seconds",
    "_timeline_vad_mode",
    "_timeline_allow_risky_offset",
)


def apply_runtime_config(owner: Any, normalized_config: Mapping[str, Any]) -> None:
    for attribute, key in RUNTIME_CONFIG_FIELDS:
        setattr(owner, attribute, normalized_config[key])


def sync_class_runtime_config(owner_cls: type, owner: Any) -> None:
    for attribute in CLASS_RUNTIME_CONFIG_FIELDS:
        setattr(owner_cls, attribute, getattr(owner, attribute))


def reset_runtime_state(owner: Any) -> None:
    previous_monitor = getattr(owner, "_manual_strm_monitor", None)
    if previous_monitor is not None:
        previous_monitor.stop()
    owner._manual_strm_monitor = None
    owner._entry_map = OrderedDict()
    owner._media_index_cache = OrderedDict()
    owner._subtitle_directory_cache = OrderedDict()
    owner._match_history_directory_cache = {}
    owner._match_history_cache = {
        "version": 3,
        "loaded_at": None,
        "validated_at": None,
        "signature": "",
        "items": [],
        "entry_count": 0,
        "persisted": False,
    }
    owner._match_history_generation = 0
    owner._match_history_refreshing = False
    owner._match_history_refresh_started_at = ""
    owner._match_history_refresh_completed_at = ""
    owner._match_history_refresh_error = ""
    owner._match_history_refresh_lock = threading.Lock()
    owner._match_history_build_lock = threading.Lock()
    owner._timeline_tasks = OrderedDict()
    # A config reload must not replace the queue underneath a live worker.
    if "_auto_transfer_tasks" not in vars(owner):
        owner._transfer_auto_recent = {}
        owner._transfer_auto_lock = threading.Lock()
        owner._auto_transfer_tasks = OrderedDict()
        owner._auto_transfer_worker = None
        owner._auto_transfer_stopping = False
    owner._auto_season_package_cache = OrderedDict()
    owner._cache_refreshing = False
    owner._cache_refresh_started_at = ""
    owner._cache_refresh_completed_at = ""
    owner._cache_refresh_error = ""
    owner._local_entries_cache = {"loaded_at": None, "entries": [], "media_count": 0, "persisted": False}


def build_save_config_payload(owner: Any) -> dict[str, Any]:
    return {
        "enabled": owner._enabled,
        "show_sidebar_nav": owner._show_sidebar_nav,
        "rar_dependency_mode": owner._rar_dependency_mode,
        "rar_tool_path": owner._rar_tool_path,
        "traditional_to_simplified": owner._traditional_to_simplified,
        "auto_default_subtitle": owner._auto_default_subtitle,
        "emby_refresh_after_subtitle_write": owner._emby_refresh_after_subtitle_write,
        "auto_search_on_transfer": owner._auto_search_on_transfer,
        "auto_transfer_retry_enabled": owner._auto_transfer_retry_enabled,
        "auto_transfer_retry_interval_hours": owner._auto_transfer_retry_interval_hours,
        "auto_transfer_retry_max_attempts": owner._auto_transfer_retry_max_attempts,
        "auto_skip_chinese_media_on_transfer": owner._auto_skip_chinese_media_on_transfer,
        "auto_transfer_subtitle_strategy": owner._auto_transfer_subtitle_strategy,
        "trust_transfer_history_paths": owner._trust_transfer_history_paths,
        "manual_strm_enabled": owner._manual_strm_enabled,
        "manual_strm_paths": owner._manual_strm_paths,
        "auto_search_on_manual_strm": owner._auto_search_on_manual_strm,
        "timeline_max_offset_seconds": owner._timeline_max_offset_seconds,
        "timeline_min_offset_seconds": owner._timeline_min_offset_seconds,
        "timeline_vad_mode": owner._timeline_vad_mode,
        "timeline_allow_risky_offset": owner._timeline_allow_risky_offset,
        "online_providers": owner._online_provider_ids,
        "online_engine": owner._online_engine,
        "online_use_proxy": owner._online_use_proxy,
        "online_proxy_migrated": True,
        "assrt_provider_migrated": True,
        "subhd_url": owner._online_site_urls["subhd"],
        "subhd_auto_renew_notification": owner._subhd_auto_renew_notification,
        "subdl_api_key": owner._subdl_api_key,
        "subtitlecat_include_translations": owner._subtitlecat_include_translations,
        "assrt_url": owner._online_site_urls["assrt"],
        "assrt_api_key": owner._assrt_api_key,
        "assrt_api_url": owner._assrt_api_url,
        "opensubtitles_url": owner._online_site_urls["opensubtitles"],
        "opensubtitles_api_key": owner._opensubtitles_api_key,
        "opensubtitles_api_url": owner._opensubtitles_api_url,
        "opensubtitles_username": owner._opensubtitles_username,
        "opensubtitles_password": owner._opensubtitles_password,
        "ai_link_enabled": owner._ai_link_enabled,
        "auto_multi_subtitle_mode": owner._auto_multi_subtitle_mode,
        "auto_subtitle_language_priority": list(owner._auto_subtitle_language_priority),
        "auto_subtitle_language_strict": owner._auto_subtitle_language_strict,
        "auto_subtitle_language_fallback": owner._auto_subtitle_language_fallback,
        "auto_merge_chinese_english": owner._auto_merge_chinese_english,
        "auto_subtitle_format_priority": list(owner._auto_subtitle_format_priority),
        "auto_ass_to_srt_for_ai": owner._auto_ass_to_srt_for_ai,
    }

from __future__ import annotations

import subprocess
import threading
import time
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from app.sdk.config import settings
from app.sdk.media import MetaInfoPath, build_media_key
from app.sdk.logging import logger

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

from ..auto_transfer import AutoTransferCollaborators, AutoTransferService
from ..integrations.autosub_bridge import AutoSubBridge
from ..online.online_ai import OnlineAiService
from ..online.online_subtitle import OnlineSubtitleSearchService, extract_title_aliases
from ..matching.subtitle_history import SubtitleHistory
from ..matching.subtitle_language import is_chinese_language_suffix
from ..matching.subtitle_writer import SubtitleWriter, subtitle_backup_path as writer_subtitle_backup_path
from ..catalog.target_resolver import (
    LocalMediaCatalog,
    MediaMetadataService,
    MediaTargetResolver,
    SubtitleInventory,
    TargetEntryCache,
)
from ..catalog.manual_strm import ManualStrmCatalog
from ..timeline.timeline_fixer import TimelineFixResult, check_timeline_fixer_dependencies, fix_subtitle_timeline
from ..integrations.emby_refresh import EmbyRefreshService
from ..integrations.emby_tracks import EmbyTrackService
from ..timeline.timeline_tasks import TimelineTaskStore
from ..matching.tongwen import convert_subtitle_file_to_simplified
from ..upload.upload_session import (
    ArchiveDependencyService,
    ArchiveSubtitleExtractor,
    UploadSessionService,
)
from .transfer_history_reader import TransferHistoryReader
from .manual_strm_monitor import ManualStrmMonitor


def archive_dependency_service(owner_cls, status_setter=None) -> ArchiveDependencyService:
    return ArchiveDependencyService(
        rar_dependency_mode=getattr(owner_cls, "_rar_dependency_mode", "none"),
        rar_tool_path=getattr(owner_cls, "_rar_tool_path", ""),
        rar_python_package=getattr(owner_cls, "_rar_python_package", "rarfile"),
        rar_tools=owner_cls._rar_tools,
        sevenzip_tools=owner_cls._sevenzip_tools,
        normalize_text=owner_cls._normalize_text,
        decode_preview_bytes=owner_cls._decode_preview_bytes,
        subprocess_module=owner_cls._host_module_value("subprocess", subprocess),
        logger_info=logger.info,
        logger_warning=logger.warning,
        status_setter=status_setter,
    )


def archive_subtitle_extractor(owner_cls) -> ArchiveSubtitleExtractor:
    return ArchiveSubtitleExtractor(
        archive_dependency_service=archive_dependency_service(owner_cls),
        subtitle_exts=owner_cls._subtitle_exts,
        hash_text=owner_cls._hash_text,
        rar_python_package=owner_cls._rar_python_package,
        logger_warning=logger.warning,
    )


def upload_session_service_for_path(owner_cls, data_path: Path) -> UploadSessionService:
    extractor = archive_subtitle_extractor(owner_cls)
    return UploadSessionService(
        data_path=data_path,
        subtitle_exts=owner_cls._subtitle_exts,
        archive_exts=owner_cls._archive_exts,
        rar_exts=owner_cls._rar_exts,
        sevenzip_exts=owner_cls._sevenzip_exts,
        default_session_hours=owner_cls._default_session_hours,
        hash_text=owner_cls._hash_text,
        extract_rar_subtitle_files=extractor.extract_rar_subtitle_files,
        extract_7z_subtitle_files=extractor.extract_7z_subtitle_files,
        logger_warning=logger.warning,
        normalize_text=owner_cls._normalize_text,
        decode_preview_bytes=owner_cls._decode_preview_bytes,
    )


def subtitle_inventory(owner_cls) -> SubtitleInventory:
    return SubtitleInventory(
        subtitle_exts=owner_cls._subtitle_exts,
        stream_exts=owner_cls._stream_exts,
        embedded_text_codecs=owner_cls._embedded_subtitle_text_codecs,
        embedded_image_codecs=owner_cls._embedded_subtitle_image_codecs,
        embedded_probe_cache=owner_cls._embedded_subtitle_probe_cache,
        embedded_probe_cache_max_size=owner_cls._embedded_subtitle_probe_cache_max_size,
        trust_transfer_history_paths=getattr(owner_cls, "_trust_transfer_history_paths", False),
        subtitle_directory_cache=owner_cls._subtitle_directory_cache,
        subtitle_directory_cache_max_size=owner_cls._subtitle_directory_cache_max_size,
        subtitle_directory_cache_ttl_seconds=owner_cls._subtitle_directory_cache_ttl_seconds,
        normalize_text=owner_cls._normalize_text,
        normalize_language_suffix=owner_cls._normalize_language_suffix,
        detect_language_profile=owner_cls._detect_language_profile,
        is_chinese_language_suffix=is_chinese_language_suffix,
        safe_int=owner_cls._safe_int,
        subtitle_backup_path=writer_subtitle_backup_path,
        subprocess_module=owner_cls._host_module_value("subprocess", subprocess),
        logger_warning=logger.warning,
    )


def subtitle_writer(owner) -> SubtitleWriter:
    return SubtitleWriter(
        owner,
        http_exception=HTTPException,
        logger=logger,
        timeline_result_type=owner._host_module_value("TimelineFixResult", TimelineFixResult),
        timeline_fix_func=owner._host_module_value("fix_subtitle_timeline", fix_subtitle_timeline),
        convert_subtitle_file_to_simplified=owner._host_module_value(
            "convert_subtitle_file_to_simplified",
            convert_subtitle_file_to_simplified,
        ),
        load_session=lambda session_id: owner.services.upload_session().load_session(
            session_id,
            normalize_text=owner._normalize_text,
        ),
        timeline_cache_dir=lambda: owner.get_data_path() / "timeline_cache",
    )


def emby_tracks(owner) -> EmbyTrackService:
    return EmbyTrackService(logger, owner.services.subtitle_inventory())


def emby_refresh_service() -> EmbyRefreshService:
    return EmbyRefreshService(logger)


def target_entry_cache(owner) -> TargetEntryCache:
    return TargetEntryCache(
        owner._entry_map,
        max_size=owner._entry_map_max_size,
        normalize_text=owner._normalize_text,
    )


def subtitle_history(owner) -> SubtitleHistory:
    return SubtitleHistory(
        owner,
        http_exception=HTTPException,
        logger=logger,
        target_entry_cache=target_entry_cache(owner),
        subtitle_inventory=owner.services.subtitle_inventory(),
    )


def autosub_bridge(owner) -> AutoSubBridge:
    return AutoSubBridge(
        owner,
        plugin_manager=owner._host_module_value("PluginManager", PluginManager),
        http_exception=HTTPException,
        logger=logger,
    )


def online_ai_service(owner) -> OnlineAiService:
    return OnlineAiService(
        owner,
        http_exception=HTTPException,
        logger=logger,
        check_timeline_fixer_dependencies=owner._host_module_value(
            "check_timeline_fixer_dependencies",
            check_timeline_fixer_dependencies,
        ),
    )


def auto_transfer_service(owner) -> AutoTransferService:
    threading_module = owner._host_module_value("threading", threading)
    time_module = owner._host_module_value("time", time)
    collaborators = AutoTransferCollaborators.from_owner(
        owner,
        logger=logger,
        threading_module=threading_module,
        time_module=time_module,
        http_exception=HTTPException,
    )
    return AutoTransferService(
        owner,
        logger=logger,
        threading_module=threading_module,
        time_module=time_module,
        http_exception=HTTPException,
        collaborators=collaborators,
    )


def target_resolver(owner) -> MediaTargetResolver:
    subtitle_inventory_service = owner.services.subtitle_inventory()
    return MediaTargetResolver(
        settings_obj=settings,
        meta_info_path=MetaInfoPath,
        stream_exts=owner._stream_exts,
        trust_transfer_history_paths=getattr(owner, "_trust_transfer_history_paths", False),
        normalize_text=owner._normalize_text,
        safe_int=owner._safe_int,
        hash_text=owner._hash_text,
        extract_episode_hint=owner._extract_episode_hint,
        subtitle_files_provider=subtitle_inventory_service.subtitle_files_for_target,
        subtitle_files_batch_provider=getattr(subtitle_inventory_service, "subtitle_files_for_targets", None),
        load_local_entries=owner.services.local_media_catalog().load_local_entries,
        group_entries_as_media=owner.services.local_media_catalog().group_entries_as_media,
        tmdb_detail_for_media=owner._tmdb_detail_for_media,
        apply_tmdb_detail=owner._apply_tmdb_detail,
        target_entry_cache=target_entry_cache(owner),
    )


def local_media_catalog(owner) -> LocalMediaCatalog:
    return LocalMediaCatalog(
        owner,
        transfer_history=TransferHistoryReader(),
        http_exception=HTTPException,
        logger=logger,
        target_entry_cache=target_entry_cache(owner),
        manual_strm_catalog=ManualStrmCatalog(
            normalize_text=owner._normalize_text,
            safe_int=owner._safe_int,
            hash_text=owner._hash_text,
            extract_episode_hint=owner._extract_episode_hint,
            meta_info_path=lambda path: MetaInfoPath(path, force_video=True),
            build_media_key=build_media_key,
            logger_warning=logger.warning,
        ),
        threading_module=owner._host_module_value("threading", threading),
    )


def media_metadata_service(owner) -> MediaMetadataService:
    return MediaMetadataService(
        tmdb_chain_factory=TmdbChain,
        media_type_tv=MediaType.TV,
        media_type_movie=MediaType.MOVIE,
        tmdb_detail_cache=owner._tmdb_detail_cache,
        logger_warning=logger.warning,
        normalize_text=owner._normalize_text,
        safe_int=owner._safe_int,
        media_type_text_func=owner._media_type_text,
        extract_title_aliases_func=extract_title_aliases,
        chinese_language_codes=owner._chinese_media_language_codes,
        chinese_country_codes=owner._chinese_media_country_codes,
        chinese_region_names=owner._chinese_media_region_names,
        chinese_category_pattern=owner._chinese_media_category_pattern,
    )


def timeline_task_store(owner) -> TimelineTaskStore:
    return TimelineTaskStore(
        owner,
        normalize_text=owner._normalize_text,
        cache_loaded_at=owner._cache_loaded_at,
        json_clone=owner._json_clone,
        timeline_task_ttl_seconds=owner._timeline_task_ttl_seconds,
        max_tasks=owner._entry_map_max_size,
    )


def online_service(owner) -> OnlineSubtitleSearchService:
    return OnlineSubtitleSearchService(
        engine=owner._online_engine,
        use_proxy=owner._online_use_proxy,
        provider_roots=owner._online_site_urls,
        subdl_api_key=owner._subdl_api_key,
        subtitlecat_include_translations=owner._subtitlecat_include_translations,
        assrt_api_key=owner._assrt_api_key,
        assrt_api_url=owner._assrt_api_url,
        opensubtitles_api_key=owner._opensubtitles_api_key,
        opensubtitles_api_url=owner._opensubtitles_api_url,
        opensubtitles_username=owner._opensubtitles_username,
        opensubtitles_password=owner._opensubtitles_password,
        subhd_data_path=owner.get_data_path(),
    )


def manual_strm_monitor(owner) -> ManualStrmMonitor:
    return ManualStrmMonitor(owner, logger=logger)

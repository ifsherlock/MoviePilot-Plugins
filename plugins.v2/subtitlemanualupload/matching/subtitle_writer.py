from __future__ import annotations

import re
import shutil
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Literal, Optional, Tuple

from .subtitle_language import is_chinese_language_suffix
from .subtitle_formats import is_bitmap_subtitle, is_text_subtitle
from .subtitle_encoding import normalize_subtitle_encoding


NormalizeText = Callable[[Any], str]
NormalizeLanguageSuffix = Callable[[Any], str]
BuildDestinationName = Callable[[Dict[str, Any], Dict[str, Any]], str]
SessionLoader = Callable[[str], Tuple[Path, Dict[str, Any]]]
TimelineCacheDir = Callable[[], Path]


DEFAULT_MARKER = ".default"
LOW_CONFIDENCE_CONFLICT = "调轴低可信，已跳过同名字幕"


def _split_output_suffix(value: Any) -> Tuple[str, bool]:
    # Emby flags are filename components, never part of a language code.
    suffix = str(value or "").strip().lower()
    language = re.sub(r"(?:[.]default)+$", "", suffix)
    return language, language != suffix


def normalize_output_language_suffix(value: Any, normalize_language_suffix: NormalizeLanguageSuffix) -> str:
    language, is_default = _split_output_suffix(value)
    normalized = normalize_language_suffix(language)
    # Language matching treats chs as chi, but an explicit filename choice must survive.
    tokens = re.split(r"[&+/,]+", language)
    if any(token.strip() == "chs" for token in tokens):
        normalized = "&".join("chs" if part == "chi" else part for part in normalized.split("&"))
    return normalized + DEFAULT_MARKER if is_default else normalized


def _render_emby_language_suffix(language_suffix: str) -> str:
    """Render an internal language bucket as an Emby-compatible filename suffix."""
    normalized = language_suffix.lower().strip()
    if "&" in normalized:
        normalized = "&".join("chi" if part == "chs" else part for part in normalized.split("&"))
    chinese_code = "zh-TW" if normalized.startswith("cht") else "zh-CN"
    labels = {
        "chi&eng": "中英双语",
        "cht&eng": "中英双语",
        "chi&jp": "中日双语",
        "cht&jp": "中日双语",
        "chi&kr": "中韩双语",
        "cht&kr": "中韩双语",
        "other_bilingual": "其他中外双语",
    }
    if normalized in labels:
        return f"{labels[normalized]}.{chinese_code}"
    return normalized


def render_output_language_suffix(value: Any, normalize_language_suffix: NormalizeLanguageSuffix) -> str:
    language, is_default = _split_output_suffix(value)
    normalized = normalize_output_language_suffix(language, normalize_language_suffix)
    normalized = normalized.removesuffix(DEFAULT_MARKER)
    rendered = _render_emby_language_suffix(normalized)
    return f"{rendered}{DEFAULT_MARKER}" if is_default else rendered


def build_destination_name(
    target_entry: Dict[str, Any],
    subtitle_info: Dict[str, Any],
    *,
    normalize_text: NormalizeText,
    normalize_language_suffix: NormalizeLanguageSuffix,
) -> str:
    basename = normalize_text(target_entry.get("basename")) or "subtitle"
    language_suffix = render_output_language_suffix(subtitle_info.get("language_suffix"), normalize_language_suffix)
    ext = normalize_text(subtitle_info.get("ext")) or ".srt"
    if not ext.startswith("."):
        ext = f".{ext}"
    return f"{basename}.{language_suffix}{ext.lower()}"


def expand_vobsub_items(
    items: List[Dict[str, Any]],
    upload_map: Dict[str, Dict[str, Any]],
    *,
    normalize_language_suffix: NormalizeLanguageSuffix,
    http_exception: Any,
) -> List[Dict[str, Any]]:
    def pair_key(upload: Dict[str, Any]) -> Tuple[str, str]:
        member = upload.get("archive_member") or upload.get("source_name", "")
        stem = Path(str(member).replace("\\", "/")).with_suffix("").as_posix().casefold()
        return str(upload.get("archive_name", "")).casefold(), stem

    expanded = [dict(item) for item in items]
    for item in list(expanded):
        upload = upload_map.get(item.get("upload_id"))
        if not upload:
            continue
        path = Path(upload["stored_path"])
        if not path.is_file() or path.suffix.lower() not in {".idx", ".sub"} or not is_bitmap_subtitle(path):
            continue
        extension = ".sub" if path.suffix.lower() == ".idx" else ".idx"
        companions = [
            candidate for candidate in upload_map.values()
            if Path(candidate["stored_path"]).suffix.lower() == extension and pair_key(candidate) == pair_key(upload)
        ]
        if len(companions) != 1:
            raise http_exception(status_code=400, detail=f"VobSub 图片字幕必须提供唯一的同名 IDX/SUB 配对: {upload.get('source_name')}")
        companion = companions[0]
        companion_path = Path(companion["stored_path"])
        if not companion_path.is_file() or not is_bitmap_subtitle(companion_path):
            raise http_exception(status_code=400, detail=f"VobSub 配对文件无效: {companion.get('source_name')}")
        selected = [entry for entry in expanded if entry.get("upload_id") == companion["upload_id"]]
        if selected:
            suffixes = [_split_output_suffix(entry.get("language_suffix")) for entry in [item, *selected]]
            languages = {normalize_language_suffix(language) for language, _ in suffixes}
            if len(languages) != 1 or any(entry.get("target_id") != item.get("target_id") for entry in selected):
                raise http_exception(status_code=400, detail="VobSub 的 IDX/SUB 必须匹配同一目标和语言")
            # Both halves share explicit chs and default choices, even if only one was edited.
            outputs = [normalize_output_language_suffix(lang, normalize_language_suffix) for lang, _ in suffixes]
            pair_suffix = next((lang for lang in outputs if "chs" in lang.split("&")), outputs[0])
            if any(is_default for _, is_default in suffixes):
                pair_suffix += DEFAULT_MARKER
            for entry in [item, *selected]:
                entry["language_suffix"] = pair_suffix
            continue
        expanded.append({**item, "upload_id": companion["upload_id"], "ext": extension})
    return expanded


def build_write_operations(
    items: List[Dict[str, Any]],
    upload_map: Dict[str, Dict[str, Any]],
    target_entries: Dict[str, Dict[str, Any]],
    *,
    normalize_text: NormalizeText,
    normalize_language_suffix: NormalizeLanguageSuffix,
    build_destination_name_func: BuildDestinationName,
    http_exception: Any,
) -> List[Dict[str, Any]]:
    destination_keys = set()
    operations: List[Dict[str, Any]] = []

    items = expand_vobsub_items(
        items, upload_map, normalize_language_suffix=normalize_language_suffix, http_exception=http_exception
    )
    for item in items:
        upload_id = normalize_text(item.get("upload_id"))
        target_id = normalize_text(item.get("target_id"))
        if not upload_id or not target_id:
            raise http_exception(status_code=400, detail="存在未完成目标选择的字幕项")

        upload_info = upload_map.get(upload_id)
        target_entry = target_entries.get(target_id)
        if not upload_info or not target_entry:
            raise http_exception(status_code=400, detail="上传项或目标视频不存在，请重新上传")

        storage = normalize_text(target_entry.get("storage")) or "local"
        if storage != "local":
            raise http_exception(status_code=400, detail=f"当前仅支持写入本地媒体文件，目标存储为: {storage}")

        video_path = Path(target_entry["path"])
        if not video_path.exists():
            raise http_exception(status_code=400, detail=f"目标视频不存在: {video_path}")

        source_path = Path(upload_info["stored_path"])
        if not source_path.exists():
            raise http_exception(status_code=400, detail=f"上传缓存文件不存在: {upload_info.get('source_name')}")
        if not source_path.is_file() or source_path.stat().st_size == 0:
            raise http_exception(status_code=400, detail=f"上传字幕内容为空或不是文件: {upload_info.get('source_name')}")

        item_ext = normalize_text(item.get("ext")) or upload_info.get("ext") or ".srt"
        if is_bitmap_subtitle(source_path):
            item_ext = source_path.suffix.lower()
        item_suffix = normalize_output_language_suffix(item.get("language_suffix"), normalize_language_suffix)
        destination_name = build_destination_name_func(
            target_entry,
            {
                "ext": item_ext,
                "language_suffix": item_suffix,
            },
        )
        unique_key = f"{target_id}|{destination_name}"
        if unique_key in destination_keys:
            raise http_exception(status_code=400, detail=f"重复映射到同一个目标字幕名: {destination_name}")
        destination_keys.add(unique_key)

        operations.append(
            {
                "upload_info": upload_info,
                "target_entry": target_entry,
                "video_path": video_path,
                "source_path": source_path,
                "language_suffix": item_suffix.removesuffix(DEFAULT_MARKER),
                "destination_name": destination_name,
                "destination_path": video_path.parent / destination_name,
            }
        )
    return operations


def timeline_result_blocks_auto_write(timeline_result: Any) -> bool:
    if not timeline_result or not timeline_result.enabled:
        return False
    if timeline_result.base == "strm":
        return False
    confidence = (timeline_result.confidence or "").lower()
    risks = set(timeline_result.risk_flags or [])
    if confidence in {"low", "rejected"} and not (timeline_result.applied and risks <= {"offset_over_120s"}):
        return True
    blocking = {
        "low_score",
        "weak_score_margin",
        "ambiguous_peak",
        "boundary_offset",
        "unstable_subtitle_activity",
        "audio_subtitle_activity_unstable",
        "audio_base_activity_unstable",
        "audio_scale_factor",
        "unusual_scale_factor",
        "rms_low_precision",
        "offset_over_configured_max",
        "local_alignment_unstable",
    }
    if risks & blocking:
        return True
    if timeline_result.reason == "offset below threshold":
        return False
    return False


def timeline_rejection_message(timeline_result: Any) -> str:
    flags = ",".join(timeline_result.risk_flags or []) or "-"
    return (
        f"confidence={timeline_result.confidence or '-'} "
        f"offset={timeline_result.offset_seconds:.3f}s "
        f"score={timeline_result.score:.3f} "
        f"margin={timeline_result.score_margin:.3f} "
        f"risks={flags}"
    )


def subtitle_backup_path(subtitle_path: Path) -> Path:
    return subtitle_path.with_name(f"{subtitle_path.name}.mp-timeline-bk")


def backup_subtitle_if_needed(subtitle_path: Path) -> Optional[Path]:
    if not subtitle_path.exists():
        return None
    backup_path = subtitle_backup_path(subtitle_path)
    if not backup_path.exists():
        shutil.copyfile(subtitle_path, backup_path)
    return backup_path


def _copy_if_absent(source: Path, destination: Path) -> bool:
    try:
        output = destination.open("xb")
    except FileExistsError:
        return False
    try:
        with output, source.open("rb") as stream:
            shutil.copyfileobj(stream, output)
    except OSError:
        destination.unlink(missing_ok=True)
        raise
    return True


def _same_subtitle_content(source: Path, existing: Path) -> bool:
    with source.open("rb") as left, existing.open("rb") as right:
        while True:
            block = left.read(128 * 1024)
            if block != right.read(128 * 1024):
                return False
            if not block:
                return True


def _auto_write_groups(operations: List[Dict[str, Any]]) -> Iterable[List[Dict[str, Any]]]:
    # An IDX and its SUB are one subtitle, even when expanded far apart in the batch.
    groups = {}
    for operation in operations:
        path = operation["destination_path"]
        key = path.with_suffix("") if path.suffix.lower() in {".idx", ".sub"} else path
        groups.setdefault((operation["target_entry"]["id"], key), []).append(operation)
    return groups.values()


def _mark_default_if_missing(group: List[Dict[str, Any]], subtitles: List[Dict[str, Any]]) -> None:
    # Keep the user's existing choice. A paired IDX/SUB counts as one track.
    existing = (Path(item.get("path") or item.get("name") or "") for item in subtitles)
    if any(path.stem.lower().endswith(DEFAULT_MARKER) for path in existing):
        return
    for op in group:
        path = op["destination_path"]
        if not path.stem.lower().endswith(DEFAULT_MARKER):
            path = path.with_suffix(DEFAULT_MARKER + path.suffix)
            op["destination_path"] = path
            op["destination_name"] = path.name


class SubtitleWriter:
    def __init__(
        self,
        owner: Any,
        *,
        http_exception: Any,
        logger: Any,
        timeline_result_type: Any,
        timeline_fix_func: Callable[..., Any],
        convert_subtitle_file_to_simplified: Callable[[Path, Path], bool],
        load_session: SessionLoader,
        timeline_cache_dir: TimelineCacheDir,
    ) -> None:
        self._owner = owner
        self._http_exception = http_exception
        self._logger = logger
        self._timeline_result_type = timeline_result_type
        self._timeline_fix_func = timeline_fix_func
        self._convert_subtitle_file_to_simplified = convert_subtitle_file_to_simplified
        self._session_loader = load_session
        self._timeline_cache_dir_provider = timeline_cache_dir

    def build_write_operations(
        self,
        items: List[Dict[str, Any]],
        upload_map: Dict[str, Dict[str, Any]],
        target_entries: Dict[str, Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        owner = self._owner
        return build_write_operations(
            items,
            upload_map,
            target_entries,
            normalize_text=owner._normalize_text,
            normalize_language_suffix=owner._normalize_language_suffix,
            build_destination_name_func=self.build_destination_name,
            http_exception=self._http_exception,
        )

    def build_destination_name(self, target_entry: Dict[str, Any], subtitle_info: Dict[str, Any]) -> str:
        owner = self._owner
        return build_destination_name(
            target_entry,
            subtitle_info,
            normalize_text=owner._normalize_text,
            normalize_language_suffix=owner._normalize_language_suffix,
        )

    def maybe_convert_operation_to_simplified(self, operation: Dict[str, Any], output_dir: Path) -> None:
        owner = self._owner
        operation["simplified_result"] = {"enabled": False, "converted": False}
        if not owner._traditional_to_simplified:
            return
        if not is_chinese_language_suffix(operation.get("language_suffix")):
            return
        source_path = Path(operation["write_source_path"])
        if is_bitmap_subtitle(source_path):
            operation["simplified_result"] = {"enabled": True, "converted": False, "reason": "bitmap subtitle skipped"}
            return
        if source_path.suffix.lower() not in owner._subtitle_exts:
            return
        output_dir.mkdir(parents=True, exist_ok=True)
        output_path = output_dir / f"{operation['upload_info'].get('upload_id')}{source_path.suffix.lower()}"
        try:
            converted = self._convert_subtitle_file_to_simplified(source_path, output_path)
        except Exception as exc:
            self._logger.error(
                "[SubtitleManualUpload] 繁转简失败 %s -> %s: %s",
                operation["upload_info"].get("source_name"),
                operation["destination_name"],
                exc,
            )
            raise self._http_exception(
                status_code=500,
                detail=f"繁转简失败: {operation['upload_info'].get('source_name')} - {exc}",
            ) from exc
        operation["write_source_path"] = output_path
        operation["simplified_result"] = {"enabled": True, "converted": converted}

    def _refresh_emby_after_write(self, targets: Iterable[Dict[str, Any]]) -> None:
        owner = self._owner
        if not getattr(owner, "_emby_refresh_after_subtitle_write", False):
            return
        items = list(targets)
        if not items:
            return
        try:
            services = getattr(owner, "services", None)
            refresh_factory = getattr(services, "emby_refresh", None)
            if not callable(refresh_factory):
                self._logger.warning("[SubtitleManualUpload] Emby 外挂字幕扫描服务不可用，跳过扫描")
                return
            refresh_factory().refresh_for_videos(items)
        except Exception as exc:
            self._logger.warning("[SubtitleManualUpload] 通知 Emby 扫描外挂字幕失败，不影响字幕写入: %s", exc)

    def _already_present(self, group: List[Dict[str, Any]], subtitles: List[Dict[str, Any]]) -> bool:
        if not subtitles:
            return False
        sources = [op["write_source_path"] for op in group]
        sizes = [source.stat().st_size for source in sources]
        # Match a complete VobSub pair under one existing stem, never two unrelated halves.
        if len(group) == 2:
            pairs = {}
            for item in subtitles:
                if item.get("path"):
                    path = Path(item["path"])
                    pairs.setdefault(path.with_suffix(""), {})[path.suffix.lower()] = item
            extensions = [op["destination_path"].suffix.lower() for op in group]
            candidates = (
                [pair[ext] for ext in extensions] for pair in pairs.values() if ".idx" in pair and ".sub" in pair
            )
        else:
            candidates = ([item] for item in subtitles if item.get("path"))
        for candidate in candidates:
            if any(item.get("size") != size for item, size in zip(candidate, sizes)):
                continue
            try:
                if all(_same_subtitle_content(source, Path(item["path"])) for source, item in zip(sources, candidate)):
                    return True
            except OSError as exc:
                self._logger.warning("[SubtitleManualUpload] 已有字幕内容比对失败: %s", exc)
        return False

    def _report_uncertain_timeline(self, operation: Dict[str, Any], *, skip_reason: str = "") -> None:
        result = operation["timeline_result"]
        if skip_reason:
            operation["timeline_skip_reason"] = skip_reason
        message = skip_reason or "调轴低可信，已保留原始时间轴写入"
        self._owner._set_timeline_task(operation, status="skipped", message=message, timeline_result=result)
        self._logger.warning(
            "[SubtitleManualUpload] %s target=%s result=%s",
            message, operation["destination_name"], self._owner._timeline_rejection_message(result),
        )

    def write_operations_to_disk(
        self,
        *,
        session_dir: Path,
        operations: List[Dict[str, Any]],
        fix_timeline: bool = False,
        allow_risky_offset: bool = False,
        force_low_confidence: bool = False,
        auto_targets: Optional[Dict[str, Dict[str, Any]]] = None,
        preserve_existing: bool = False,
        low_confidence_action: Literal["reject", "keep_original", "skip"] = "reject",
    ) -> Tuple[List[Dict[str, Any]], int, int]:
        owner = self._owner
        fixed_dir = session_dir / "timeline_fixed"
        simplified_dir = session_dir / "simplified"
        encoded_dir = session_dir / "utf8"
        if auto_targets is not None and preserve_existing:
            for group in _auto_write_groups(operations):
                if any(op["destination_path"].exists() for op in group):
                    for op in group:
                        op["already_exists"] = True
            operations = [op for op in operations if not op.get("already_exists")]
        for operation in operations:
            operation.pop("timeline_skip_reason", None)
            operation.pop("keep_original", None)
            operation["write_source_path"] = operation["source_path"]
            if is_text_subtitle(operation["source_path"]):
                encoded_path = encoded_dir / f"{operation['upload_info'].get('upload_id')}{operation['source_path'].suffix}"
                normalize_subtitle_encoding(operation["source_path"], encoded_path)
                operation["write_source_path"] = encoded_path
            operation["timeline_result"] = None
            operation["simplified_result"] = {"enabled": False, "converted": False}
            if fix_timeline and is_bitmap_subtitle(operation["source_path"]):
                operation["timeline_result"] = self._timeline_result_type(
                    enabled=True,
                    applied=False,
                    reason="bitmap subtitle skipped",
                    base="bitmap",
                    offset_seconds=0.0,
                    scale_factor=1.0,
                    score=0.0,
                )
                owner._set_timeline_task(
                    operation,
                    status="skipped",
                    message="图片字幕跳过文本调轴，保留原始文件",
                    timeline_result=operation["timeline_result"],
                )
                self._logger.info("[SubtitleManualUpload] 图片字幕保留原始文件，跳过文本调轴 source=%s", operation["upload_info"].get("source_name"))
            elif fix_timeline:
                owner._set_timeline_task(operation, status="pending", message="等待智能调轴")
                fixed_dir.mkdir(parents=True, exist_ok=True)
                fixed_source_path = fixed_dir / f"{operation['upload_info'].get('upload_id')}{operation['source_path'].suffix}"
                if operation["video_path"].suffix.lower() in owner._stream_exts:
                    shutil.copyfile(operation["write_source_path"], fixed_source_path)
                    operation["write_source_path"] = fixed_source_path
                    operation["timeline_result"] = self._timeline_result_type(
                        enabled=True,
                        applied=False,
                        reason="stream target skipped",
                        base="strm",
                        offset_seconds=0.0,
                        scale_factor=1.0,
                        score=0.0,
                    )
                    owner._set_timeline_task(
                        operation,
                        status="skipped",
                        message="STRM 资源跳过智能调轴",
                        timeline_result=operation["timeline_result"],
                    )
                    self._logger.info(
                        "[SubtitleManualUpload] STRM 目标跳过智能调轴 %s -> %s",
                        operation["upload_info"].get("source_name"),
                        operation["destination_name"],
                    )
                    self.maybe_convert_operation_to_simplified(operation, simplified_dir)
                    continue
                try:
                    owner._set_timeline_task(operation, status="in_progress", message="智能调轴处理中")
                    timeline_result = owner._run_timeline_fix(
                        video_path=operation["video_path"],
                        subtitle_path=operation["write_source_path"],
                        output_path=fixed_source_path,
                        allow_risky_offset=allow_risky_offset,
                    )
                except Exception as exc:
                    owner._set_timeline_task(operation, status="failed", message=f"智能调轴失败: {exc}")
                    self._logger.error(
                        "[SubtitleManualUpload] 智能调轴失败 %s -> %s: %s",
                        operation["upload_info"].get("source_name"),
                        operation["destination_name"],
                        exc,
                    )
                    raise self._http_exception(
                        status_code=500,
                        detail=f"智能调轴失败: {operation['upload_info'].get('source_name')} - {exc}",
                    ) from exc
                if owner._timeline_result_blocks_auto_write(timeline_result):
                    if not force_low_confidence and low_confidence_action in {"keep_original", "skip"}:
                        # 风险标记也可能拦下已生成的调轴文件，保留编码转换后的原轴输入。
                        operation["timeline_result"] = replace(timeline_result, applied=False)
                        if low_confidence_action == "skip":
                            self._report_uncertain_timeline(operation, skip_reason="调轴低可信，保留历史字幕原文件")
                        elif operation["destination_path"].exists():
                            self._report_uncertain_timeline(operation, skip_reason=LOW_CONFIDENCE_CONFLICT)
                        else:
                            operation["keep_original"] = True
                            self.maybe_convert_operation_to_simplified(operation, simplified_dir)
                        continue
                    rejection = owner._timeline_rejection_message(timeline_result)
                    if not force_low_confidence:
                        owner._set_timeline_task(
                            operation,
                            status="failed",
                            message=f"智能调轴低可信，已拒绝写入: {rejection}",
                            timeline_result=timeline_result,
                        )
                        raise self._http_exception(
                            status_code=409,
                            detail=f"智能调轴低可信，已拒绝写入: {operation['upload_info'].get('source_name')} - {rejection}",
                        )
                    self._logger.warning(
                        "[SubtitleManualUpload] 用户强制写入低可信调轴结果 source=%s target=%s result=%s",
                        operation["upload_info"].get("source_name"),
                        operation["target_entry"].get("target_label"),
                        rejection,
                    )
                operation["write_source_path"] = fixed_source_path
                operation["timeline_result"] = timeline_result
                owner._set_timeline_task(
                    operation,
                    status="completed",
                    message="智能调轴完成" if timeline_result.applied else "智能调轴未调整",
                    timeline_result=timeline_result,
                )
            self.maybe_convert_operation_to_simplified(operation, simplified_dir)

        # Compare the actual output after encoding, timeline adjustment and conversion.
        if auto_targets is not None:
            mark_default = getattr(owner, "_auto_default_subtitle", False)
            seen_targets = set()
            for group in _auto_write_groups(operations):
                target_id = group[0]["target_entry"]["id"]
                subtitles = auto_targets[target_id].get("subtitles") or []
                if self._already_present(group, subtitles):
                    for op in group:
                        op["already_exists"] = True
                    continue
                if mark_default and target_id not in seen_targets:
                    seen_targets.add(target_id)
                    _mark_default_if_missing(group, subtitles)
                    # The marked name may already exist even if the inventory snapshot is stale.
                    if preserve_existing and any(op["destination_path"].exists() for op in group):
                        for op in group:
                            op["already_exists"] = True
            operations = [op for op in operations if not op.get("already_exists")]
            if not operations:
                return [], 0, 0

        written_results = []
        touched_targets: Dict[str, Dict[str, Any]] = {}
        for operation in operations:
            if operation.get("timeline_skip_reason"):
                continue
            destination_path = operation["destination_path"]
            timeline_result = operation.get("timeline_result")
            timeline = timeline_result.to_dict() if timeline_result else {"enabled": False}
            if operation.get("keep_original"):
                # 调轴期间也可能出现同名文件，落盘时只允许新建。
                if not _copy_if_absent(operation["write_source_path"], destination_path):
                    self._report_uncertain_timeline(operation, skip_reason=LOW_CONFIDENCE_CONFLICT)
                    continue
                backup_path = None
                timeline["kept_original"] = True
                self._report_uncertain_timeline(operation)
            else:
                temp_path = destination_path.with_name(f"{destination_path.name}.mp-uploading")
                if temp_path.exists():
                    temp_path.unlink()
                backup_path = backup_subtitle_if_needed(destination_path)
                shutil.copyfile(operation["write_source_path"], temp_path)
                temp_path.replace(destination_path)
            entry = operation["target_entry"]
            touched_targets[str(operation["video_path"])] = entry
            target = auto_targets[entry["id"]] if auto_targets is not None else owner._target_from_entry(entry)
            written_results.append(
                {
                    "source_name": operation["upload_info"].get("source_name"),
                    "archive_name": operation["upload_info"].get("archive_name"),
                    "target_label": target.get("label"),
                    "output_name": operation["destination_name"],
                    "output_path": str(destination_path),
                    "backup_path": str(backup_path) if backup_path else "",
                    "backup_available": bool(backup_path and backup_path.exists()),
                    "timeline": timeline,
                    "simplified": operation.get("simplified_result") or {"enabled": False, "converted": False},
                }
            )

        if not written_results:
            return [], 0, 0
        for video_path in (Path(path) for path in touched_targets):
            owner._remove_ext_marks(video_path)
            inventory = owner.services.subtitle_inventory()
            if hasattr(inventory, "invalidate_directory"):
                inventory.invalidate_directory(video_path.parent)

        fixed_count = len(
            [
                item
                for item in written_results
                if item.get("timeline", {}).get("enabled") and item.get("timeline", {}).get("applied")
            ]
        )
        simplified_count = len(
            [
                item
                for item in written_results
                if item.get("simplified", {}).get("enabled") and item.get("simplified", {}).get("converted")
            ]
        )
        owner._invalidate_match_history_cache()
        self._refresh_emby_after_write(touched_targets.values())
        return written_results, fixed_count, simplified_count

    def apply_upload_session(
        self,
        *,
        session_id: str,
        items: List[Dict[str, Any]],
        locked_skipped: List[Dict[str, str]],
        fix_timeline: bool = False,
        allow_risky_offset: bool = False,
    ) -> Tuple[Dict[str, Any], str]:
        owner = self._owner
        session_dir, session_payload = self._session_loader(session_id)
        upload_map = {
            item["upload_id"]: item
            for item in session_payload.get("uploads", [])
            if item.get("upload_id")
        }
        target_entries = {
            item["id"]: item
            for item in session_payload.get("targets", [])
            if item.get("id")
        }
        if not target_entries:
            self._logger.warning("[SubtitleManualUpload] 写入失败：会话目标为空 session=%s", session_id)
            raise self._http_exception(status_code=400, detail="目标视频已失效，请重新搜索媒体并上传")

        self._logger.info(
            "[SubtitleManualUpload] 开始写入字幕 session=%s items=%s targets=%s fix_timeline=%s",
            session_id,
            len(items),
            len(target_entries),
            fix_timeline,
        )
        operations = self.build_write_operations(items, upload_map, target_entries)
        multiple_videos = len({op["video_path"] for op in operations}) > 1
        written_results, fixed_count, simplified_count = self.write_operations_to_disk(
            session_dir=session_dir,
            operations=operations,
            fix_timeline=fix_timeline,
            allow_risky_offset=allow_risky_offset,
            low_confidence_action="keep_original" if multiple_videos else "reject",
        )
        skipped = [
            {"target_id": op["target_entry"]["id"], "output_name": op["destination_name"],
             "reason": op["timeline_skip_reason"]}
            for op in operations if op.get("timeline_skip_reason")
        ]

        shutil.rmtree(session_dir, ignore_errors=True)

        message = f"已写入 {len(written_results)} 个字幕文件"
        if fix_timeline:
            message += f"，智能调轴 {fixed_count} 个"
            kept = sum(1 for item in written_results if item["timeline"].get("kept_original"))
            if kept:
                message += f"，低可信保留原轴 {kept} 个"
            if skipped:
                message += f"，低可信跳过同名字幕 {len(skipped)} 个"
        if owner._traditional_to_simplified:
            message += f"，繁转简 {simplified_count} 个"

        self._logger.info(
            "[SubtitleManualUpload] 字幕写入完成 session=%s count=%s fix_timeline=%s fixed=%s",
            session_id,
            len(written_results),
            fix_timeline,
            fixed_count,
        )

        return (
            {
                "count": len(written_results),
                "written": written_results,
                "skipped": [*locked_skipped, *skipped],
            },
            message,
        )

    def run_timeline_fix(
        self,
        *,
        video_path: Path,
        subtitle_path: Path,
        output_path: Path,
        allow_risky_offset: Optional[bool] = None,
    ) -> Any:
        owner = self._owner
        effective_allow_risky_offset = (
            owner._timeline_allow_risky_offset if allow_risky_offset is None else bool(allow_risky_offset)
        )
        try:
            return self._timeline_fix_func(
                video_path=video_path,
                subtitle_path=subtitle_path,
                output_path=output_path,
                max_offset_seconds=owner._timeline_max_offset_seconds,
                min_offset_seconds=owner._timeline_min_offset_seconds,
                cache_dir=self._timeline_cache_dir_provider(),
                allow_risky_offset=effective_allow_risky_offset,
                vad_mode=owner._timeline_vad_mode,
            )
        except TypeError as exc:
            if "unexpected keyword" not in str(exc):
                raise
            return self._timeline_fix_func(video_path, subtitle_path, output_path)

    def run_existing_timeline_fix(
        self,
        session_dir: Path,
        operations: List[Dict[str, Any]],
        allow_risky_offset: bool = False,
    ) -> None:
        owner = self._owner
        try:
            written, _, _ = self.write_operations_to_disk(
                session_dir=session_dir,
                operations=operations,
                fix_timeline=True,
                allow_risky_offset=allow_risky_offset,
                low_confidence_action="skip" if len(operations) > 1 else "reject",
            )
            self._logger.info(
                "[SubtitleManualUpload] 匹配历史智能调轴完成 written=%s skipped=%s",
                len(written), len(operations) - len(written),
            )
        except Exception as exc:
            self._logger.error("[SubtitleManualUpload] 匹配历史智能调轴失败: %s", exc)
            timeline_tasks = owner.services.timeline_tasks()
            for operation in operations:
                target_id = owner._normalize_text((operation.get("target_entry") or {}).get("id"))
                task = timeline_tasks.task_for_target_id(target_id)
                if task and task.get("status") in {"completed", "skipped", "failed"}:
                    continue
                timeline_tasks.set_task(operation, status="failed", message=f"历史字幕智能调轴失败: {exc}")
        finally:
            shutil.rmtree(session_dir, ignore_errors=True)
            owner._invalidate_match_history_cache()

    def clear_subtitles(
        self,
        target_ids: List[str],
        target_entries: Dict[str, Dict[str, Any]],
        locked_skipped: List[Dict[str, str]],
    ) -> Tuple[Dict[str, Any], str]:
        owner = self._owner
        deleted: List[Dict[str, Any]] = []
        failed: List[Dict[str, str]] = [*locked_skipped]
        visited_paths = set()
        for target_id in target_ids:
            clean_target_id = owner._normalize_text(target_id)
            target_entry = target_entries.get(clean_target_id)
            if not target_entry:
                failed.append({"target_id": clean_target_id, "reason": "目标视频已失效"})
                continue
            if owner._normalize_text(target_entry.get("storage")) not in {"", "local"}:
                failed.append({"target_id": clean_target_id, "reason": "当前仅支持清空本地媒体文件的外挂字幕"})
                continue

            target_label = owner._target_from_entry(target_entry).get("label")
            for subtitle in owner._subtitle_inventory().subtitle_files_for_target(target_entry):
                subtitle_path = Path(subtitle["path"])
                path_key = str(subtitle_path)
                if path_key in visited_paths:
                    continue
                visited_paths.add(path_key)
                try:
                    subtitle_path.unlink()
                    inventory = owner.services.subtitle_inventory()
                    if hasattr(inventory, "invalidate_directory"):
                        inventory.invalidate_directory(subtitle_path.parent)
                    deleted.append(
                        {
                            "target_id": clean_target_id,
                            "target_label": target_label,
                            "name": subtitle_path.name,
                            "path": path_key,
                        }
                    )
                except Exception as exc:
                    self._logger.error(
                        "[SubtitleManualUpload] 删除外挂字幕失败 target=%s subtitle=%s error=%s",
                        clean_target_id[:8],
                        subtitle_path.name,
                        exc,
                    )
                    failed.append({"target_id": clean_target_id, "reason": f"{subtitle_path.name}: {exc}"})

        message = f"已删除 {len(deleted)} 个外挂字幕"
        if failed:
            message += f"，{len(failed)} 个目标处理失败"
        if deleted:
            owner._invalidate_match_history_cache()
        return {"count": len(deleted), "deleted": deleted, "failed": failed}, message

    def delete_subtitle(
        self,
        *,
        target_id: str,
        target_entry: Dict[str, Any],
        subtitle_path_raw: str = "",
        subtitle_name: str = "",
    ) -> Tuple[Dict[str, Any], str]:
        owner = self._owner
        if owner._normalize_text(target_entry.get("storage")) not in {"", "local"}:
            raise self._http_exception(status_code=400, detail="当前仅支持删除本地媒体文件的外挂字幕")

        target_path = self._subtitle_path_from_target(
            target_entry,
            subtitle_path_raw=subtitle_path_raw,
            subtitle_name=subtitle_name,
        )
        try:
            target_path.unlink()
        except FileNotFoundError:
            raise self._http_exception(status_code=404, detail="字幕文件已经不存在") from None
        except Exception as exc:
            self._logger.error(
                "[SubtitleManualUpload] 删除单个外挂字幕失败 target=%s subtitle=%s error=%s",
                target_id[:8],
                target_path.name,
                exc,
            )
            raise self._http_exception(status_code=500, detail=f"删除字幕失败: {exc}") from exc

        owner._invalidate_match_history_cache()
        inventory = owner.services.subtitle_inventory()
        if hasattr(inventory, "invalidate_directory"):
            inventory.invalidate_directory(target_path.parent)
        return (
            {
                "deleted": {
                    "target_id": target_id,
                    "target_label": owner._target_from_entry(target_entry).get("label"),
                    "name": target_path.name,
                    "path": str(target_path),
                },
            },
            f"已删除外挂字幕：{target_path.name}",
        )

    def restore_subtitle_backup(
        self,
        *,
        target_id: str,
        target_entry: Dict[str, Any],
        subtitle_path_raw: str = "",
        subtitle_name: str = "",
    ) -> Tuple[Dict[str, Any], str]:
        owner = self._owner
        if owner._normalize_text(target_entry.get("storage")) not in {"", "local"}:
            raise self._http_exception(status_code=400, detail="当前仅支持恢复本地媒体文件的外挂字幕")

        target_path = self._subtitle_path_from_target(
            target_entry,
            subtitle_path_raw=subtitle_path_raw,
            subtitle_name=subtitle_name,
        )
        backup_path = subtitle_backup_path(target_path)
        if not backup_path.exists():
            raise self._http_exception(status_code=404, detail="没有找到调轴前备份")
        temp_path = target_path.with_name(f"{target_path.name}.mp-restore")
        try:
            shutil.copyfile(backup_path, temp_path)
            temp_path.replace(target_path)
        except Exception as exc:
            temp_path.unlink(missing_ok=True)
            self._logger.error(
                "[SubtitleManualUpload] 恢复字幕备份失败 target=%s subtitle=%s error=%s",
                target_id[:8],
                target_path.name,
                exc,
            )
            raise self._http_exception(status_code=500, detail=f"恢复字幕备份失败: {exc}") from exc

        owner._invalidate_match_history_cache()
        inventory = owner.services.subtitle_inventory()
        if hasattr(inventory, "invalidate_directory"):
            inventory.invalidate_directory(target_path.parent)
        return (
            {
                "restored": {
                    "target_id": target_id,
                    "target_label": owner._target_from_entry(target_entry).get("label"),
                    "name": target_path.name,
                    "path": str(target_path),
                    "backup_path": str(backup_path),
                },
            },
            f"已恢复调轴前字幕：{target_path.name}",
        )

    def _subtitle_path_from_target(
        self,
        target_entry: Dict[str, Any],
        *,
        subtitle_path_raw: str = "",
        subtitle_name: str = "",
    ) -> Path:
        owner = self._owner
        allowed_subtitles = owner._subtitle_inventory().subtitle_files_for_target(target_entry)
        for subtitle in allowed_subtitles:
            subtitle_path = Path(subtitle["path"])
            if subtitle_path_raw and str(subtitle_path) == subtitle_path_raw:
                return subtitle_path
            if subtitle_name and subtitle_path.name == subtitle_name:
                return subtitle_path
        raise self._http_exception(status_code=400, detail="字幕不属于当前目标或已经被删除")

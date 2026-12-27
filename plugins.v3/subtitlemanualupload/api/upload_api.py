from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import HTTPException, Request

from app.sdk.logging import logger

from .request_helpers import (
    ensure_target_not_locked,
    filter_unlocked_target_ids,
    locked_target_ids_from_body,
    target_ids_from_body,
)
from ..catalog.target_resolver import (
    auto_fill_missing_targets as fill_missing_target_ids,
    suggest_target as suggest_target_id,
)
from ..matching.bilingual_merge import merge_subtitle_files
from ..matching.subtitle_formats import is_text_subtitle


class UploadApi:
    def __init__(self, owner: Any):
        self.owner = owner

    def build_preview_response_from_uploads(
        self,
        *,
        session_id: str,
        target_ids: List[str],
        target_entries: List[Dict[str, Any]],
        prepared_uploads: List[Dict[str, Any]],
        unsupported_files: Optional[List[str]] = None,
        invalid_files: Optional[List[Dict[str, str]]] = None,
        source: str = "upload",
    ) -> Dict[str, Any]:
        owner = self.owner
        services = owner.services
        unsupported_files = unsupported_files or []
        invalid_files = invalid_files or []
        target_resolver = services.target_resolver()
        targets = [target_resolver.target_from_entry(item) for item in target_entries]
        preview_items: List[Dict[str, Any]] = []
        for prepared in prepared_uploads:
            file_path = Path(prepared["stored_path"])
            raw_bytes = file_path.read_bytes()
            language_profile = owner._detect_language_profile(prepared["source_name"], raw_bytes)
            preview_item = {
                "upload_id": prepared["upload_id"],
                "source_name": prepared["source_name"],
                "archive_name": prepared.get("archive_name", ""),
                "ext": prepared["ext"],
                "target_id": suggest_target_id(prepared, targets, extract_episode_hint=owner._extract_episode_hint),
                "detected_label": language_profile["label"],
                "language_suffix": language_profile["suffix"],
                "online_source": prepared.get("online_source", ""),
            }
            preview_items.append(preview_item)

        fill_missing_target_ids(preview_items, targets, extract_episode_hint=owner._extract_episode_hint)
        target_lookup = {item["id"]: item for item in targets if item.get("id")}
        subtitle_writer = services.writer()
        for item in preview_items:
            target = target_lookup.get(item.get("target_id"))
            item["output_name"] = subtitle_writer.build_destination_name(target, item) if target else ""

        session_payload = {
            "session_id": session_id,
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "target_ids": list(target_ids),
            "targets": target_entries,
            "uploads": prepared_uploads,
            "source": source,
        }
        services.upload_session().write_session(session_id, session_payload)

        resolved_count = len([item for item in preview_items if item.get("target_id")])
        message = f"已解析 {len(preview_items)} 个字幕文件，自动匹配 {resolved_count} 个。"
        if unsupported_files:
            message += f" 已忽略 {len(unsupported_files)} 个不支持的文件。"
        if invalid_files:
            message += f" 有 {len(invalid_files)} 个压缩包解析失败。"

        logger.info(
            "[SubtitleManualUpload] 预览生成完成 source=%s session=%s subtitles=%s resolved=%s unsupported=%s invalid=%s",
            source,
            session_id,
            len(preview_items),
            resolved_count,
            len(unsupported_files),
            len(invalid_files),
        )
        return owner._ok(
            {
                "session_id": session_id,
                "source": source,
                "targets": targets,
                "items": preview_items,
                "unsupported_files": unsupported_files,
                "invalid_files": invalid_files,
            },
            message=message,
        )

    async def prepare_upload(self, request: Request) -> Dict[str, Any]:
        owner = self.owner
        form = await request.form()
        target_ids_raw = owner._normalize_text(form.get("target_ids"))
        if not target_ids_raw:
            logger.warning("[SubtitleManualUpload] 上传预览失败：未提供目标 target_ids")
            raise HTTPException(status_code=400, detail="请先选择目标电影或剧集")

        try:
            target_ids = json.loads(target_ids_raw)
        except Exception as exc:
            logger.warning("[SubtitleManualUpload] 上传预览失败：目标参数格式错误 %s", exc)
            raise HTTPException(status_code=400, detail=f"目标参数格式错误: {exc}") from exc
        if not isinstance(target_ids, list) or not target_ids:
            logger.warning("[SubtitleManualUpload] 上传预览失败：目标列表为空")
            raise HTTPException(status_code=400, detail="请至少选择一个目标视频")

        target_entries = list(owner.services.local_media_catalog().resolve_targets(target_ids).values())
        if not target_entries:
            logger.warning(
                "[SubtitleManualUpload] 上传预览失败：目标视频已失效 target_ids=%s",
                owner._brief_ids(target_ids),
            )
            raise HTTPException(status_code=400, detail="目标视频已失效，请重新搜索媒体并选择季度/文件")

        upload_files = [item for item in form.getlist("files") if owner._is_upload_file(item)]
        if not upload_files:
            logger.warning(
                "[SubtitleManualUpload] 上传预览失败：未收到字幕文件 target_count=%s target_ids=%s",
                len(target_entries),
                owner._brief_ids(target_ids),
            )
            raise HTTPException(status_code=400, detail="请至少上传一个字幕文件、ZIP 或 RAR")

        logger.info(
            "[SubtitleManualUpload] 开始上传预览 target_count=%s upload_files=%s target_ids=%s",
            len(target_entries),
            len(upload_files),
            owner._brief_ids(target_ids),
        )

        upload_session = owner.services.upload_session()
        session_id = owner._hash_text(f"{datetime.now().isoformat()}|{','.join(sorted(map(str, target_ids)))}")[:16]
        session_dir = upload_session.get_session_root() / session_id
        session_dir.mkdir(parents=True, exist_ok=True)

        prepared_uploads: List[Dict[str, Any]] = []
        unsupported_files: List[str] = []
        invalid_files: List[Dict[str, str]] = []
        for upload in upload_files:
            file_name = Path(owner._normalize_text(upload.filename)).name
            if not file_name:
                continue
            raw_bytes = await upload.read()
            try:
                extracted = upload_session.extract_subtitle_files(file_name, raw_bytes, session_dir)
            except ValueError as exc:
                invalid_files.append(
                    {
                        "name": file_name,
                        "reason": str(exc),
                    }
                )
                continue
            if not extracted:
                unsupported_files.append(file_name)
                continue
            prepared_uploads.extend(extracted)

        if not prepared_uploads:
            shutil.rmtree(session_dir, ignore_errors=True)
            if invalid_files:
                first_reason = invalid_files[0]["reason"]
                logger.warning(
                    "[SubtitleManualUpload] 上传预览失败：压缩包解析失败 invalid=%s unsupported=%s reason=%s",
                    len(invalid_files),
                    len(unsupported_files),
                    first_reason,
                )
                raise HTTPException(status_code=400, detail=f"没有解析到可用字幕文件，{first_reason}")
            logger.warning(
                "[SubtitleManualUpload] 上传预览失败：没有可用字幕 unsupported=%s",
                len(unsupported_files),
            )
            raise HTTPException(status_code=400, detail="没有解析到可用的字幕文件，请检查文件格式")

        return self.build_preview_response_from_uploads(
            session_id=session_id,
            target_ids=target_ids,
            target_entries=target_entries,
            prepared_uploads=prepared_uploads,
            unsupported_files=unsupported_files,
            invalid_files=invalid_files,
            source="upload",
        )

    async def apply_upload(self, request: Request) -> Dict[str, Any]:
        owner = self.owner
        body = await request.json()
        session_id = owner._normalize_text(body.get("session_id"))
        items = body.get("items") or []
        fix_timeline = bool(body.get("fix_timeline"))
        allow_risky_offset = bool(body.get("allow_risky_offset"))
        if not session_id or not isinstance(items, list) or not items:
            logger.warning("[SubtitleManualUpload] 写入失败：缺少会话或匹配结果 session=%s", session_id or "-")
            raise HTTPException(status_code=400, detail="缺少上传会话或匹配结果")
        locked_ids = locked_target_ids_from_body(body, owner._normalize_text)
        locked_skipped: List[Dict[str, str]] = []
        if locked_ids:
            filtered_items = []
            for item in items:
                target_id = owner._normalize_text((item or {}).get("target_id")) if isinstance(item, dict) else ""
                if target_id in locked_ids:
                    locked_skipped.append({"target_id": target_id, "reason": "目标已锁定"})
                    continue
                filtered_items.append(item)
            items = filtered_items
        if not items:
            return owner._ok(
                {
                    "count": 0,
                    "written": [],
                    "skipped": locked_skipped,
                },
                message="没有写入字幕，锁定项已跳过",
            )

        payload, message = owner.services.writer().apply_upload_session(
            session_id=session_id,
            items=items,
            locked_skipped=locked_skipped,
            fix_timeline=fix_timeline,
            allow_risky_offset=allow_risky_offset,
        )

        return owner._ok(payload, message=message)

    async def merge_bilingual_subtitles(self, request: Request) -> Dict[str, Any]:
        owner = self.owner
        body = await request.json()
        session_id = owner._normalize_text(body.get("session_id"))
        chinese_upload_id = owner._normalize_text(body.get("chinese_upload_id"))
        english_upload_id = owner._normalize_text(body.get("english_upload_id"))
        target_id = owner._normalize_text(body.get("target_id"))
        output_ext = owner._normalize_text(body.get("output_format")).lower()
        if not session_id or Path(session_id).name != session_id:
            raise HTTPException(status_code=400, detail="上传会话编号无效")
        if not chinese_upload_id or not english_upload_id or chinese_upload_id == english_upload_id:
            raise HTTPException(status_code=400, detail="请选择一份中文字幕和一份英文字幕")
        if output_ext not in {".srt", ".ass"}:
            raise HTTPException(status_code=400, detail="双语字幕输出格式仅支持 SRT 或 ASS")

        session_dir, session_payload = owner.services.upload_session().load_session(
            session_id,
            normalize_text=owner._normalize_text,
        )
        target_entries = {
            owner._normalize_text(item.get("id")): item
            for item in session_payload.get("targets", [])
            if isinstance(item, dict) and owner._normalize_text(item.get("id"))
        }
        target = target_entries.get(target_id)
        if not target:
            raise HTTPException(status_code=400, detail="请选择会话内的同一集目标")
        target_resolver = owner.services.target_resolver()
        available_targets = [target_resolver.target_from_entry(item) for item in target_entries.values()]

        upload_map = {
            owner._normalize_text(item.get("upload_id")): item
            for item in session_payload.get("uploads", [])
            if isinstance(item, dict) and owner._normalize_text(item.get("upload_id"))
        }
        chinese_upload = upload_map.get(chinese_upload_id)
        english_upload = upload_map.get(english_upload_id)
        if not chinese_upload or not english_upload:
            raise HTTPException(status_code=404, detail="原字幕已从上传会话中移除，请重新预览")

        session_root = session_dir.resolve()
        source_paths = []
        for upload in (chinese_upload, english_upload):
            path = Path(upload.get("stored_path") or "").resolve()
            if not path.is_relative_to(session_root) or not path.is_file():
                raise HTTPException(status_code=400, detail="原字幕文件不属于当前上传会话")
            if not is_text_subtitle(path, path.read_bytes()):
                raise HTTPException(status_code=400, detail="双语合成只支持文字字幕，图片字幕不能合成")
            suggested = suggest_target_id(upload, available_targets, extract_episode_hint=owner._extract_episode_hint)
            if suggested and suggested.get("id") != target_id:
                raise HTTPException(status_code=400, detail="两份原字幕必须匹配到同一集")
            source_paths.append(path)

        chinese_bytes = source_paths[0].read_bytes()
        english_bytes = source_paths[1].read_bytes()
        try:
            chinese_profile = owner._detect_language_profile(chinese_upload.get("source_name", ""), chinese_bytes)
            english_profile = owner._detect_language_profile(english_upload.get("source_name", ""), english_bytes)
            chinese_suffix = owner._normalize_language_suffix(chinese_profile.get("suffix"))
            if chinese_suffix not in {"chi", "cht"}:
                raise ValueError("第一份字幕没有识别为中文，请调整文件名或选择中文字幕")
            if owner._normalize_language_suffix(english_profile.get("suffix")) != "eng":
                raise ValueError("第二份字幕没有识别为英文，请调整文件名或选择英文字幕")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        merge_sources = [chinese_upload_id, english_upload_id]
        merged_upload_id = owner._hash_text(f"bilingual|{session_id}|{chinese_upload_id}|{english_upload_id}|{output_ext}")[:24]
        existing = upload_map.get(merged_upload_id)
        output_path = session_dir / f"{merged_upload_id}{output_ext}"
        if not existing or not output_path.is_file():
            try:
                merge_subtitle_files(source_paths[0], source_paths[1], output_path)
            except Exception as exc:
                logger.warning(
                    "[SubtitleManualUpload] 中英字幕合成失败 session=%s format=%s error=%s",
                    session_id,
                    output_ext,
                    exc,
                )
                raise HTTPException(status_code=400, detail=f"字幕合成失败: {exc}") from exc

        merged_upload = {
            "upload_id": merged_upload_id,
            "source_name": f"{Path(chinese_upload.get('source_name', 'subtitle')).stem}.中英双语{output_ext}",
            "archive_name": "中文 + 英文字幕合成",
            "stored_path": str(output_path),
            "ext": output_ext,
            "merge_sources": merge_sources,
            "merge_version": 1,
        }
        session_payload["uploads"] = [
            item for item in session_payload.get("uploads", [])
            if owner._normalize_text(item.get("upload_id")) != merged_upload_id
        ] + [merged_upload]
        owner.services.upload_session().write_session(session_id, session_payload)

        preview_item = {
            "upload_id": merged_upload_id,
            "source_name": merged_upload["source_name"],
            "archive_name": merged_upload["archive_name"],
            "ext": output_ext,
            "target_id": target_id,
            "detected_label": "中英双语",
            "language_suffix": f"{chinese_suffix}&eng",
            "output_name": owner.services.writer().build_destination_name(
                target_resolver.target_from_entry(target),
                {"ext": output_ext, "language_suffix": f"{chinese_suffix}&eng"},
            ),
        }
        logger.info(
            "[SubtitleManualUpload] 中英字幕合成完成 session=%s target=%s format=%s",
            session_id,
            owner._brief_ids([target_id]),
            output_ext,
        )
        return owner._ok({"item": preview_item}, message="已生成中英双语字幕，可在预览中调整后写入")

    async def clear_subtitles(self, request: Request) -> Dict[str, Any]:
        owner = self.owner
        body = await request.json()
        target_ids = target_ids_from_body(body, owner._normalize_text)
        locked_ids = locked_target_ids_from_body(body, owner._normalize_text)
        target_ids, locked_skipped = filter_unlocked_target_ids(target_ids, locked_ids, owner._normalize_text)

        if not target_ids:
            if locked_skipped:
                return owner._ok(
                    {
                        "count": 0,
                        "deleted": [],
                        "failed": locked_skipped,
                    },
                    message=f"已跳过 {len(locked_skipped)} 个锁定目标，没有删除外挂字幕",
                )
            logger.warning("[SubtitleManualUpload] 清空外挂字幕失败：目标列表为空")
            raise HTTPException(status_code=400, detail="请至少选择一个目标视频")

        target_entries = owner.services.local_media_catalog().resolve_targets(target_ids)
        if not target_entries:
            logger.warning(
                "[SubtitleManualUpload] 清空外挂字幕失败：目标视频已失效 target_ids=%s",
                owner._brief_ids(target_ids),
            )
            raise HTTPException(status_code=400, detail="目标视频已失效，请重新搜索媒体并选择季度/文件")

        payload, message = owner.services.writer().clear_subtitles(
            target_ids,
            target_entries,
            locked_skipped,
        )

        logger.info(
            "[SubtitleManualUpload] 清空外挂字幕完成 targets=%s deleted=%s failed=%s",
            len(target_ids),
            len(payload.get("deleted") or []),
            len(payload.get("failed") or []),
        )

        return owner._ok(payload, message=message)

    async def delete_subtitle(self, request: Request) -> Dict[str, Any]:
        owner = self.owner
        body = await request.json()
        target_id = owner._normalize_text(body.get("target_id"))
        subtitle_path_raw = owner._normalize_text(body.get("subtitle_path"))
        subtitle_name = owner._normalize_text(body.get("subtitle_name"))
        ensure_target_not_locked(target_id, locked_target_ids_from_body(body, owner._normalize_text), owner._normalize_text)
        if not target_id:
            raise HTTPException(status_code=400, detail="请先选择目标视频")
        if not subtitle_path_raw and not subtitle_name:
            raise HTTPException(status_code=400, detail="请指定要删除的字幕")

        target_entries = owner.services.local_media_catalog().resolve_targets([target_id])
        target_entry = target_entries.get(target_id)
        if not target_entry:
            raise HTTPException(status_code=400, detail="目标视频已失效，请重新搜索媒体并选择季度/文件")

        payload, message = owner.services.writer().delete_subtitle(
            target_id=target_id,
            target_entry=target_entry,
            subtitle_path_raw=subtitle_path_raw,
            subtitle_name=subtitle_name,
        )

        logger.info(
            "[SubtitleManualUpload] 删除单个外挂字幕完成 target=%s subtitle=%s",
            target_id[:8],
            (payload.get("deleted") or {}).get("name"),
        )
        return owner._ok(payload, message=message)

    async def restore_subtitle_backup(self, request: Request) -> Dict[str, Any]:
        owner = self.owner
        body = await request.json()
        target_id = owner._normalize_text(body.get("target_id"))
        subtitle_path_raw = owner._normalize_text(body.get("subtitle_path"))
        subtitle_name = owner._normalize_text(body.get("subtitle_name"))
        ensure_target_not_locked(target_id, locked_target_ids_from_body(body, owner._normalize_text), owner._normalize_text)
        if not target_id:
            raise HTTPException(status_code=400, detail="请先选择目标视频")
        if not subtitle_path_raw and not subtitle_name:
            raise HTTPException(status_code=400, detail="请指定要恢复的字幕")

        target_entries = owner.services.local_media_catalog().resolve_targets([target_id])
        target_entry = target_entries.get(target_id)
        if not target_entry:
            raise HTTPException(status_code=400, detail="目标视频已失效，请重新搜索媒体并选择季度/文件")

        payload, message = owner.services.writer().restore_subtitle_backup(
            target_id=target_id,
            target_entry=target_entry,
            subtitle_path_raw=subtitle_path_raw,
            subtitle_name=subtitle_name,
        )
        return owner._ok(payload, message=message)

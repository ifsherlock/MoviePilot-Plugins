from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from ..config.config_schema import normalize_auto_multi_subtitle_mode
from .auto_transfer_candidates import auto_transfer_language_priority, fallback_languages
from ..matching.bilingual_merge import merge_subtitle_files
from ..matching.subtitle_language import (
    LEGACY_BILINGUAL_BUCKETS, auto_language_bucket, auto_subtitle_sort_key, is_chinese_language_suffix,
    language_matches_preferences, required_auto_languages,
)
from ..matching.subtitle_formats import is_bitmap_subtitle, is_text_subtitle
from ..online_subtitles.matcher import automatic_identity_conflict
from ..catalog.target_resolver import (
    auto_fill_missing_targets as fill_missing_target_ids,
    suggest_target as suggest_target_id,
)


@dataclass(frozen=True)
class AutoTransferWriteCollaborators:
    target_from_entry: Callable[[Dict[str, Any]], Dict[str, Any]]
    detect_language_profile: Callable[[str, bytes], Dict[str, Any]]
    write_operations_to_disk: Callable[..., Tuple[List[Dict[str, Any]], int, int]]
    prepare_online_ai_subtitle_overrides: Callable[..., Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]]
    submit_autosub_for_entries: Callable[..., Dict[str, Any]]
    select_subtitle_items: Callable[[List[Dict[str, Any]], List[Dict[str, Any]]], List[Dict[str, Any]]]
    subtitle_preference_sort_key: Optional[Callable[[Dict[str, Any]], Tuple[int, int, int, str]]] = None


class AutoTransferWriteStrategy:
    def __init__(self, owner: Any, *, collaborators: AutoTransferWriteCollaborators) -> None:
        self._owner = owner
        self._collaborators = collaborators

    def subtitle_preference_sort_key(self, item: Dict[str, Any]) -> Tuple[int, int, int, str]:
        callback = self._collaborators.subtitle_preference_sort_key
        if callback:
            return callback(item)
        owner = self._owner
        return auto_subtitle_sort_key(
            item,
            language_priority=list(getattr(owner, "_auto_subtitle_language_priority", None) or owner._default_auto_language_priority),
            format_priority=list(getattr(owner, "_auto_subtitle_format_priority", None) or owner._default_auto_format_priority),
        )

    def prepared_items_for_targets(
        self,
        prepared_uploads: List[Dict[str, Any]],
        targets: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        owner = self._owner
        items: List[Dict[str, Any]] = []
        comparing = bool(fallback_languages(owner))
        for prepared in prepared_uploads:
            language_profile = prepared.get("_detected_profile")
            if language_profile is None:
                raw_bytes = Path(prepared["stored_path"]).read_bytes()
                language_profile = self._collaborators.detect_language_profile(prepared.get("source_name", ""), raw_bytes)
                if comparing:
                    prepared["_detected_profile"] = language_profile
            output_suffix = language_profile["suffix"]
            if getattr(owner, "_traditional_to_simplified", False) and not is_bitmap_subtitle(prepared["stored_path"]):
                output_suffix = "&".join(dict.fromkeys("chi" if part == "cht" else part for part in output_suffix.split("&")))
            items.append(
                {
                    "upload_id": prepared["upload_id"],
                    "source_name": prepared.get("source_name", ""),
                    "archive_name": prepared.get("archive_name", ""),
                    "ext": prepared.get("ext") or Path(prepared.get("source_name", "")).suffix.lower() or ".srt",
                    "target_id": suggest_target_id(prepared, targets, extract_episode_hint=owner._extract_episode_hint),
                    "detected_label": language_profile["label"],
                    "language_suffix": language_profile["suffix"],
                    "output_language_suffix": output_suffix,
                    "online_source": prepared.get("online_source", ""),
                    "translation_source": prepared.get("translation_source", "unknown"),
                }
            )
        fill_missing_target_ids(items, targets, extract_episode_hint=owner._extract_episode_hint)
        return items

    def select_subtitle_items(
        self,
        prepared_uploads: List[Dict[str, Any]],
        targets: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        owner = self._owner
        items = self.prepared_items_for_targets(prepared_uploads, targets)
        if not items:
            return []

        mode = normalize_auto_multi_subtitle_mode(getattr(owner, "_auto_multi_subtitle_mode", "best"))
        priority = auto_transfer_language_priority(owner)
        required = required_auto_languages(
            auto_transfer_language_priority(owner),
            strict=bool(getattr(owner, "_auto_subtitle_language_strict", False)),
            allow_selected_fallback=bool(getattr(owner, "_auto_subtitle_language_fallback", False)
                                         or getattr(owner, "_auto_merge_chinese_english", False)),
        )
        target_lookup = {item.get("id"): item for item in targets if item.get("id")}
        fallback = fallback_languages(owner)
        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for item in items:
            target_id = owner._normalize_text(item.get("target_id"))
            if not target_id:
                continue
            grouped.setdefault(target_id, []).append(item)

        selected: List[Dict[str, Any]] = []
        for target_id, group in grouped.items():
            if getattr(owner, "_auto_merge_chinese_english", False) and "chi&eng" in auto_transfer_language_priority(owner):
                bilingual_items = [item for item in group if auto_language_bucket(item.get("language_suffix")) == "chi&eng"]
                if not bilingual_items:
                    continue
                group = bilingual_items
            if required is not None:
                required_items = [item for item in group if language_matches_preferences(item.get("language_suffix"), required)]
                if not required_items:
                    continue
                # A selected bilingual pair remains required; multi mode may also keep selected single languages.
                group = required_items if mode == "best" else [
                    item for item in group if language_matches_preferences(item.get("language_suffix"), priority)
                ]
            sorted_group = sorted(group, key=self.subtitle_preference_sort_key)
            if fallback and mode == "best":
                sorted_group.sort(key=lambda item: auto_language_bucket(item["language_suffix"]) not in LEGACY_BILINGUAL_BUCKETS)
            if mode == "chinese_all":
                # Use traditional text only as a fallback when both scripts produce the same language.
                sorted_group = sorted(
                    sorted_group,
                    key=lambda item: item["language_suffix"] != item["output_language_suffix"],
                )
            chinese_group = [item for item in sorted_group if is_chinese_language_suffix(item.get("language_suffix"))]
            foreign_group = [item for item in sorted_group if not is_chinese_language_suffix(item.get("language_suffix"))]
            if mode == "all":
                chosen = [*chinese_group, *foreign_group]
            elif mode == "chinese_all":
                chosen = chinese_group or sorted_group[:1]
            else:
                chosen = sorted_group[:1]

            seen_destinations = set()
            target = target_lookup.get(target_id)
            for item in chosen:
                item = {**item, "language_suffix": item["output_language_suffix"]}
                if mode == "chinese_all":
                    destination_key = "&".join(sorted(item["language_suffix"].split("&")))
                elif target:
                    destination_key = owner._subtitle_writer().build_destination_name(target, item)
                else:
                    destination_key = f"{target_id}|{item.get('source_name')}"
                if destination_key in seen_destinations:
                    continue
                seen_destinations.add(destination_key)
                selected.append(item)
        return selected

    def write_prepared_uploads_for_entries(
        self,
        *,
        target_entries: List[Dict[str, Any]],
        prepared_uploads: List[Dict[str, Any]],
        session_dir: Path,
        selected_result: Optional[Dict[str, Any]] = None,
        search_targets: Optional[List[Dict[str, Any]]] = None,
        prefer_only: bool = False,
    ) -> Dict[str, Any]:
        owner = self._owner
        targets = search_targets or [self._collaborators.target_from_entry(entry) for entry in target_entries]
        target_entry_map = {owner._normalize_text(entry.get("id")): entry for entry in target_entries}
        safe_uploads: List[Dict[str, Any]] = []
        identity_rejections: List[str] = []
        for prepared in prepared_uploads:
            result = prepared.get("online_result") or selected_result or {}
            conflict = automatic_identity_conflict(result, targets, member_name=prepared.get("source_name", ""))
            if conflict:
                identity_rejections.append(f"{prepared.get('source_name')}: {conflict}")
            else:
                safe_uploads.append(prepared)
        if not safe_uploads and identity_rejections:
            return {
                "status": "failed", "reason_code": "identity_mismatch",
                "reason": "；".join(dict.fromkeys(identity_rejections)),
                "written_by_target": {}, "prepared_count": len(prepared_uploads),
            }
        prepared_uploads = safe_uploads
        prepared_uploads = self._merge_chinese_english_uploads(prepared_uploads, targets, session_dir)
        force_low_confidence = any(bool(entry.get("_force_timeline_write")) for entry in target_entries)
        upload_map = {item["upload_id"]: item for item in prepared_uploads if item.get("upload_id")}
        chosen_items = [
            item
            for item in self._collaborators.select_subtitle_items(prepared_uploads, targets)
            if owner._normalize_text(item.get("target_id")) in target_entry_map
        ]
        merge_bilingual = bool(
            getattr(owner, "_auto_merge_chinese_english", False)
            and "chi&eng" in auto_transfer_language_priority(owner)
        )
        has_bilingual = any(auto_language_bucket(item.get("language_suffix")) == "chi&eng" for item in chosen_items)
        if merge_bilingual and prefer_only and not has_bilingual:
            return {"status": "pending"}
        if not chosen_items:
            return {
                "status": "failed",
                "reason_code": "no_subtitle",
                "reason": "下载包中没有符合语言要求且匹配目标的字幕",
                "written_by_target": {},
                "prepared_count": len(prepared_uploads),
            }

        fallback = fallback_languages(owner)
        if prefer_only and fallback:
            mode = normalize_auto_multi_subtitle_mode(getattr(owner, "_auto_multi_subtitle_mode", "best"))
            if getattr(owner, "_auto_merge_chinese_english", False) and "chi&eng" in auto_transfer_language_priority(owner):
                needed = ["chi&eng"]
            else:
                needed = fallback[:1] if mode == "best" else fallback
            found = {(item["target_id"], auto_language_bucket(item["language_suffix"])) for item in chosen_items}
            if mode == "chinese_all":
                needed = [lang for lang in needed if lang in LEGACY_BILINGUAL_BUCKETS or is_chinese_language_suffix(lang)]
            if mode == "all" or any((tid, lang) not in found for tid in target_entry_map for lang in needed):
                return {"status": "pending"}

        direct_selected = bool(getattr(owner, "_auto_subtitle_language_strict", False) or fallback)
        direct_items = []
        foreign_items = []
        for item in chosen_items:
            source_path = upload_map[item["upload_id"]]["stored_path"]
            if direct_selected or is_chinese_language_suffix(item.get("language_suffix")) or is_bitmap_subtitle(source_path):
                direct_items.append(item)
            else:
                foreign_items.append(item)

        written: List[Dict[str, Any]] = []
        simplified_count = 0
        operations: List[Dict[str, Any]] = []
        skipped_target_ids: List[str] = []
        if direct_items:
            operations = owner._subtitle_writer().build_write_operations(direct_items, upload_map, target_entry_map)
            written, _, simplified_count = self._collaborators.write_operations_to_disk(
                session_dir=session_dir,
                operations=operations,
                fix_timeline=True,
                force_low_confidence=force_low_confidence,
                auto_targets={target["id"]: target for target in targets},
                preserve_existing=bool(fallback),
            )
            # Keep the positional mapping to written results, including partial season packages.
            direct_ids = {op["target_entry"]["id"] for op in operations}
            operations = [op for op in operations if not op.get("already_exists")]
            skipped = direct_ids - {op["target_entry"]["id"] for op in operations}
            skipped_target_ids = [tid for tid in target_entry_map if tid in skipped]
            foreign_items = [item for item in foreign_items if item["target_id"] not in skipped]

        ai_submit_result: Optional[Dict[str, Any]] = None
        fixed_subtitles: List[Dict[str, Any]] = []
        if foreign_items:
            foreign_target_ids = {owner._normalize_text(item.get("target_id")) for item in foreign_items}
            foreign_entries = [entry for target_id, entry in target_entry_map.items() if target_id in foreign_target_ids]
            foreign_upload_ids = {item.get("upload_id") for item in foreign_items}
            foreign_uploads = [item for item in prepared_uploads if item.get("upload_id") in foreign_upload_ids]
            subtitle_overrides, fixed_subtitles = self._collaborators.prepare_online_ai_subtitle_overrides(
                session_dir=session_dir,
                target_entries=foreign_entries,
                prepared_uploads=foreign_uploads,
                force_low_confidence=force_low_confidence,
            )
            ai_submit_result = self._collaborators.submit_autosub_for_entries(
                foreign_entries,
                subtitle_overrides=subtitle_overrides,
                trigger="subtitle_fallback",
                source_policy="matched_external",
                overwrite_policy="new_variant",
            )

        # A single package already has an authoritative source, including bitmap-only writes.
        sources = [op["upload_info"] for op in operations] if fallback else []
        titles = dict.fromkeys(item["online_title"] for item in sources if item.get("online_title"))
        providers = dict.fromkeys(item["online_source"] for item in sources if item.get("online_source"))
        written_by_target: Dict[str, Dict[str, Any]] = {}
        for operation, written_item in zip(operations, written):
            target_id = owner._normalize_text(operation["target_entry"].get("id"))
            written_by_target[target_id] = written_item
        ai_by_target: Dict[str, Dict[str, Any]] = {}
        if ai_submit_result:
            path_to_target_id = {
                owner._normalize_text(entry.get("path")): target_id
                for target_id, entry in target_entry_map.items()
                if owner._normalize_text(entry.get("path"))
            }
            added_target_ids = {
                path_to_target_id.get(owner._normalize_text(item.get("path")))
                for item in ai_submit_result.get("added") or []
                if isinstance(item, dict)
            }
            added_target_ids.discard(None)
            for fixed_item in fixed_subtitles:
                target_id = owner._normalize_text(fixed_item.get("target_id"))
                if target_id and target_id in added_target_ids:
                    ai_by_target[target_id] = fixed_item

        completed_target_ids = set(written_by_target) | set(ai_by_target) | set(skipped_target_ids)
        total_completed = len(completed_target_ids)
        missing_target_ids = [target_id for target_id in target_entry_map if target_id not in completed_target_ids]
        coverage_complete = not missing_target_ids
        ai_failed_count = len((ai_submit_result or {}).get("failed") or [])
        ai_skipped_count = len((ai_submit_result or {}).get("skipped") or [])
        reason = "" if coverage_complete else f"整季包覆盖 {total_completed}/{len(target_entry_map)} 集"
        if not ai_by_target and (ai_failed_count or ai_skipped_count):
            reason = f"AI 字幕任务未新增，跳过 {ai_skipped_count} 个，失败 {ai_failed_count} 个"
        status, reason_code = "written", ""
        if skipped_target_ids and not written and not ai_by_target:
            status, reason_code = "skipped", "already_exists"
            reason = "已保留现有字幕"
        elif not total_completed:
            if foreign_items:
                status, reason_code = "failed", "ai_submit_failed"
                if ai_failed_count:
                    detail = ((ai_submit_result or {}).get("failed") or [{}])[0].get("reason")
                    reason = f"{reason}：{detail}" if detail else reason
                elif ai_skipped_count:
                    status, reason_code = "skipped", "ai_skipped"
                else:
                    reason = "AI 字幕提交未返回匹配目标的新增任务"
            else:
                status, reason_code = "failed", "write_failed"
                reason = "字幕写入未返回任何成功结果"
        return {
            "status": status,
            "reason_code": reason_code,
            "reason": reason,
            "result": "、".join(titles) or (selected_result or {}).get("title"),
            "provider": "、".join(providers) or (selected_result or {}).get("provider"),
            "written": written,
            "written_by_target": written_by_target,
            "skipped_target_ids": skipped_target_ids,
            "ai_by_target": ai_by_target,
            "ai_translate": ai_submit_result,
            "fixed_subtitles": fixed_subtitles,
            "written_count": len(written),
            "ai_count": len(ai_by_target),
            "completed_count": total_completed,
            "prepared_count": len(prepared_uploads),
            "simplified_count": simplified_count,
            "missing_target_ids": missing_target_ids,
            "coverage_complete": coverage_complete,
        }

    def _merge_chinese_english_uploads(
        self,
        prepared_uploads: List[Dict[str, Any]],
        targets: List[Dict[str, Any]],
        session_dir: Path,
    ) -> List[Dict[str, Any]]:
        owner = self._owner
        if not getattr(owner, "_auto_merge_chinese_english", False):
            return prepared_uploads
        if "chi&eng" not in auto_transfer_language_priority(owner):
            return prepared_uploads

        items = self.prepared_items_for_targets(prepared_uploads, targets)
        upload_by_id = {item.get("upload_id"): item for item in prepared_uploads if item.get("upload_id")}
        groups: Dict[str, List[Dict[str, Any]]] = {}
        for item in items:
            target_id = owner._normalize_text(item.get("target_id"))
            if target_id:
                groups.setdefault(target_id, []).append(item)

        merged_uploads: List[Dict[str, Any]] = []
        consumed_ids = set()
        for group in groups.values():
            if any(auto_language_bucket(item.get("language_suffix")) == "chi&eng" for item in group):
                continue
            chinese_items = [item for item in group if auto_language_bucket(item.get("language_suffix")) in {"chi", "cht"}]
            english_items = [item for item in group if auto_language_bucket(item.get("language_suffix")) == "eng"]
            if not chinese_items or not english_items:
                continue

            chinese_item = min(chinese_items, key=self.subtitle_preference_sort_key)
            english_item = min(english_items, key=self.subtitle_preference_sort_key)
            chinese_upload = upload_by_id[chinese_item["upload_id"]]
            english_upload = upload_by_id[english_item["upload_id"]]
            chinese_path = Path(chinese_upload["stored_path"])
            english_path = Path(english_upload["stored_path"])
            if not is_text_subtitle(chinese_path) or not is_text_subtitle(english_path):
                continue

            output_ext = self._bilingual_output_extension()
            merged_upload_id = owner._hash_text(
                f"auto-bilingual|{chinese_item['upload_id']}|{english_item['upload_id']}|{output_ext}"
            )[:24]
            output_path = session_dir / f"{merged_upload_id}{output_ext}"
            merge_subtitle_files(chinese_path, english_path, output_path)
            chinese_suffix = auto_language_bucket(chinese_item.get("language_suffix"))
            merged_uploads.append({
                "upload_id": merged_upload_id,
                "source_name": f"{Path(chinese_upload.get('source_name', 'subtitle')).stem}.中英双语{output_ext}",
                "archive_name": "中文 + 英文字幕合成",
                "stored_path": str(output_path),
                "ext": output_ext,
                "online_source": "+".join(dict.fromkeys(
                    value for value in (chinese_upload.get("online_source"), english_upload.get("online_source")) if value
                )),
                "online_title": "中英单语字幕自动合成",
                "translation_source": "merged",
                "_detected_profile": {"suffix": f"{chinese_suffix}&eng", "label": "中英双语"},
            })
            consumed_ids.update((chinese_item["upload_id"], english_item["upload_id"]))

        accepted_bilingual_ids = {
            item["upload_id"]
            for item in items
            if auto_language_bucket(item.get("language_suffix")) == "chi&eng"
        }
        accepted_ids = accepted_bilingual_ids | {item["upload_id"] for item in merged_uploads}
        if not accepted_ids:
            return []
        return [
            item for item in prepared_uploads
            if item.get("upload_id") in accepted_ids and item.get("upload_id") not in consumed_ids
        ] + merged_uploads

    def _bilingual_output_extension(self) -> str:
        owner = self._owner
        priorities = list(getattr(owner, "_auto_subtitle_format_priority", None) or owner._default_auto_format_priority)
        for extension in priorities:
            normalized = str(extension or "").lower()
            if normalized in {".ass", ".ssa"}:
                return ".ass"
            if normalized == ".srt":
                return ".srt"
        return ".srt"

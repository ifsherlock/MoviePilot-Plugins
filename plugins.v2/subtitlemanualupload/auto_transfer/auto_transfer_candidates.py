from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterator, List, Tuple

from ..matching.subtitle_language import (
    LEGACY_BILINGUAL_BUCKETS,
    normalize_auto_language_priority,
    required_auto_languages,
)
from ..online_subtitles.matcher import automatic_identity_conflict


def fallback_languages(owner: Any) -> List[str]:
    merge_chinese_english = bool(getattr(owner, "_auto_merge_chinese_english", False))
    if not getattr(owner, "_auto_subtitle_language_fallback", False) and not merge_chinese_english:
        return []
    priority = auto_transfer_language_priority(owner)
    pairs = [lang for lang in priority if lang in LEGACY_BILINGUAL_BUCKETS]
    singles = [lang for lang in priority if lang not in LEGACY_BILINGUAL_BUCKETS]
    return pairs + singles if pairs and singles else []


def auto_transfer_language_priority(owner: Any) -> List[str]:
    priority = normalize_auto_language_priority(getattr(owner, "_auto_subtitle_language_priority", None))
    if getattr(owner, "_auto_merge_chinese_english", False) and "chi&eng" in priority:
        for language in ("chi", "cht", "eng"):
            if language not in priority:
                priority.append(language)
    return priority


def auto_transfer_required_languages(owner: Any) -> List[str] | None:
    merge_chinese_english = bool(getattr(owner, "_auto_merge_chinese_english", False))
    return required_auto_languages(
        auto_transfer_language_priority(owner),
        strict=bool(getattr(owner, "_auto_subtitle_language_strict", False)),
        allow_selected_fallback=(
            bool(getattr(owner, "_auto_subtitle_language_fallback", False)) or merge_chinese_english
        ),
    )


def iter_prepared_candidates(
    service: Any,
    candidates: List[Dict[str, Any]],
    session_dir: Path,
    *,
    collaborators: Any,
    targets: List[Dict[str, Any]],
    collect: bool,
    failures: List[Dict[str, Any]],
) -> Iterator[Tuple[Dict[str, Any], List[Dict[str, Any]], bool]]:
    """Keep candidate errors visible and optionally compare packages before writing."""
    collected: List[Dict[str, Any]] = []
    last_result: Dict[str, Any] = {}
    for index, selected in enumerate(candidates):
        failure_start = len(failures)
        context = {"provider": selected.get("provider"), "result": selected.get("title")}
        conflict = automatic_identity_conflict(selected, targets)
        if conflict:
            failures.append({**context, "stage": "identity_mismatch", "reason": conflict})
            continue
        try:
            downloads = service.download([selected])
        except Exception as exc:
            failures.append({**context, "stage": "download_failed", "reason": f"下载失败: {exc}"})
            continue
        prepared: List[Dict[str, Any]] = []
        for downloaded in downloads:
            result = downloaded.get("result") or selected
            source_name = collaborators.online_download_name(
                downloaded.get("source_name", ""), downloaded.get("content") or b"", result,
            )
            try:
                extracted = collaborators.extract_subtitle_files(
                    source_name, downloaded.get("content") or b"", session_dir,
                )
            except ValueError as exc:
                failures.append({**context, "stage": "parse_failed", "reason": f"下载包解析失败: {exc}"})
                continue
            for item in extracted:
                item["online_source"] = downloaded.get("provider") or selected.get("provider")
                item["online_title"] = result.get("title", "")
                item["online_result"] = {
                    key: result[key] for key in (
                        "title", "movie_name", "media_type", "season", "episode", "tmdb_id", "imdb_id",
                        "douban_id", "identity_status", "reject_reason",
                    ) if result.get(key)
                }
                item["translation_source"] = result.get("translation_source", "unknown")
                if not item.get("archive_name") and source_name != item.get("source_name"):
                    item["archive_name"] = source_name
            prepared.extend(extracted)
        if not prepared:
            if len(failures) == failure_start:
                failures.append({**context, "stage": "no_subtitle", "reason": "下载包未解析到字幕文件"})
            continue
        if not collect:
            yield selected, prepared, False
            continue
        last_result = selected
        collected.extend(prepared)
        if index + 1 < len(candidates):
            # Check actual tracks before downloading another package. Defer singles until the last pass.
            yield selected, collected, True
    if collected:
        yield last_result, collected, False


def candidate_failure_result(failures: List[Dict[str, Any]], default_reason: str) -> Dict[str, Any]:
    meaningful = [item for item in failures if item["stage"] != "no_subtitle"]
    latest = (meaningful or failures or [{"stage": "no_subtitle", "reason": default_reason}])[-1]
    reasons = list(dict.fromkeys(str(item["reason"]) for item in meaningful or failures))
    return {
        "reason_code": latest["stage"],
        "reason": "；".join(reasons) or default_reason,
        "attempts": failures,
    }

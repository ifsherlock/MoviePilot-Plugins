from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .keyword_builder import (
    _is_ambiguous_single_title_alias,
    _is_cjk_text,
    _is_generic_language_alias,
    _normalize_title_for_match,
    _series_title_aliases,
    _strong_title_matches,
    _title_aliases,
    _unique_keywords,
)
from .language import _guess_language_label
from .catalog import PROVIDER_SPECS


def _episode_from_text(value: str) -> Optional[Tuple[int, int]]:
    text = value or ""
    patterns = [
        re.compile(r"(?i)\bS(?P<season>\d{1,2})[\s._-]*E(?P<episode>\d{1,3})\b"),
        re.compile(r"(?i)\b(?P<season>\d{1,2})x(?P<episode>\d{1,3})\b"),
        re.compile(r"第\s*(?P<season>\d{1,2})\s*季.*?第\s*(?P<episode>\d{1,3})\s*[集话話]"),
        re.compile(r"第\s*(?P<episode>\d{1,3})\s*[集话話]"),
    ]
    for pattern in patterns:
        match = pattern.search(text)
        if not match:
            continue
        season = int(match.groupdict().get("season") or 0)
        episode = int(match.groupdict().get("episode") or 0)
        if episode:
            return season, episode
    return None


def _score_result(title: str, keyword: str, targets: List[Dict[str, Any]]) -> int:
    return int(_assess_result_match(title=title, keyword=keyword, targets=targets)["score"])


def _filter_relevant_results(
    results: Iterable[Any],
    keyword: str,
    targets: List[Dict[str, Any]],
) -> List[Any]:
    return [item for item in results if _has_relevance_signal(item.title, keyword, targets)]


def _has_relevance_signal(title: str, keyword: str, targets: List[Dict[str, Any]]) -> bool:
    return _assess_result_match(title=title, keyword=keyword, targets=targets)["identity_status"] != "failed"


def _provider_priority(item: Any) -> int:
    return PROVIDER_SPECS.get(item.provider, {}).get("priority", 0)


def _identity_priority(item: Any) -> int:
    if item.provider == "assrt" and not item.identity_status:
        return 30
    return {
        "strong": 30,
        "weak": 10,
        "failed": 0,
    }.get(item.identity_status or "", 0)


def _target_year_from_targets(targets: List[Dict[str, Any]]) -> int:
    for target in targets or []:
        for field in ["year", "title", "basename", "filename", "path"]:
            years = _extract_years(str(target.get(field) or ""))
            if years:
                return years[0]
    return 0


def _target_episode_from_targets(targets: List[Dict[str, Any]]) -> int:
    episodes = {
        _safe_int(target.get("episode"), 0)
        for target in targets or []
        if _safe_int(target.get("episode"), 0)
    }
    return next(iter(episodes)) if len(episodes) == 1 else 0


def _first_target_value(targets: List[Dict[str, Any]], field: str) -> str:
    for target in targets or []:
        value = str(target.get(field) or "").strip()
        if value and value not in {"0", "None", "null"}:
            return value
    return ""


def _normalize_imdb_tt(value: Any) -> str:
    text = str(value or "").strip().lower()
    if not text:
        return ""
    match = re.search(r"tt\d{5,}", text)
    if match:
        return match.group(0)
    digits = re.sub(r"\D+", "", text)
    return f"tt{digits}" if digits else ""


def _normalize_imdb_for_opensubtitles(value: Any) -> str:
    imdb = _normalize_imdb_tt(value)
    return imdb[2:].lstrip("0") or "" if imdb else ""


def _episode_include_for_title(title: str, target_episode: int) -> Tuple[bool, bool]:
    if not target_episode:
        return True, False
    text = title or ""
    tag_re = re.compile(r"(?i)(S\d{1,2}\s*(?:E|EP)\d{1,3})|(\bEP?\d{1,3}\b)|(第\s*\d+\s*[集话話])")
    has_tag = bool(tag_re.search(text))
    tokens = [
        rf"(?i)\bS\d{{1,2}}\s*E0?{target_episode}\b",
        rf"(?i)\bE0?{target_episode}\b",
        rf"(?i)\bEP0?{target_episode}\b",
        rf"第\s*{target_episode}\s*[集话話]",
    ]
    matches = any(re.search(pattern, text) for pattern in tokens)
    return (not has_tag or matches), not has_tag


def _years_from_opensubtitles_attrs(attrs: Dict[str, Any], file_info: Dict[str, Any], title: str) -> List[int]:
    values = [
        title,
        attrs.get("release"),
        attrs.get("movie_name"),
        attrs.get("feature_details"),
        file_info.get("file_name"),
    ]
    years: List[int] = []
    for value in values:
        if isinstance(value, dict):
            for key in ["year", "release_year"]:
                year = _safe_int(value.get(key), 0)
                if year:
                    years.append(year)
            value = " ".join(str(item or "") for item in value.values())
        years.extend(_extract_years(str(value or "")))
    return sorted(set(years))


def _years_from_file_info(file_info: Dict[str, Any]) -> List[int]:
    values = [
        file_info.get("file_name"),
        file_info.get("moviehash_match"),
        file_info.get("release"),
    ]
    years: List[int] = []
    for value in values:
        years.extend(_extract_years(str(value or "")))
    return sorted(set(years))


def _identity_ids(value: Any) -> Dict[str, set[str]]:
    ids: Dict[str, set[str]] = {"tmdb_id": set(), "imdb_id": set(), "douban_id": set()}
    def collect(item: Any) -> None:
        if isinstance(item, dict):
            for key, raw in item.items():
                field = str(key).lower().removeprefix("feature_")
                if field in ids:
                    normalized = _normalize_imdb_tt(raw) if field == "imdb_id" else str(raw or "").strip()
                    if normalized and normalized not in {"0", "None", "null"}:
                        ids[field].add(normalized)
                else:
                    collect(raw)
        elif isinstance(item, list):
            for child in item:
                collect(child)
    collect(value)
    return ids


def _build_target_match_context(targets: List[Dict[str, Any]]) -> Dict[str, Any]:
    target_list = targets or []
    aliases = _title_aliases({}, target_list)
    seasons = {_safe_int(target.get("season")) for target in target_list}
    return {
        "target_aliases": aliases,
        "series_aliases": _series_title_aliases(target_list),
        "expected_ids": _identity_ids(target_list),
        "target_year": _target_year_from_targets(target_list),
        "movie": any(str(t.get("media_type") or "").lower() in {"movie", "电影"} for t in target_list),
        "media_type": next((str(t["media_type"]) for t in target_list if t.get("media_type")), ""),
        "episode_required": any(_safe_int(t.get("episode")) for t in target_list),
        "seasons": seasons - {0},
        "target_extra": any(_EXTRA.search(alias) for alias in aliases),
    }


def _metadata_conflict_reason(
    attrs: Dict[str, Any],
    expected: Dict[str, set[str]],
) -> str:
    found = _identity_ids(attrs)
    for field in expected:
        if expected[field] and found[field] and expected[field].isdisjoint(found[field]):
            return {"tmdb_id": "TMDB 编号冲突", "imdb_id": "IMDb 编号冲突", "douban_id": "豆瓣编号冲突"}[field]
    return ""


def _opensubtitles_metadata_conflicts(attrs: Dict[str, Any], targets: List[Dict[str, Any]]) -> bool:
    return bool(_metadata_conflict_reason(attrs, _identity_ids(targets)))


_EXTRA = re.compile(
    r"(?<![a-z0-9])(?:mini[ ._-]*movie|short[ ._-]*film|shorts|featurette|extras?|specials?)"
    r"(?![a-z0-9]|[ ._-]+(?:edition|cut)\b)|番外|短片|特典|花絮", re.I,
)
_RELEASE_MARKER = re.compile(
    r"(?<!\d)(?:19|20)\d{2}(?!\d)|s\d{1,2}[ ._-]*e\d{1,3}|\b\d{1,2}x\d{1,3}\b|第\s*\d+\s*[季集话話]", re.I,
)


def _has_release_title(label: str) -> bool:
    # Bare dates and episode numbers carry timing information but no title to compare.
    prefix = _normalize_title_for_match(_RELEASE_MARKER.split(label, maxsplit=1)[0])
    return bool(prefix and not _is_generic_language_alias(prefix) and re.search(r"[^\W\d_]", prefix))


def is_auto_season_candidate(item: Dict[str, Any]) -> bool:
    """Leave explicit single-episode SubHD releases for the per-episode search."""
    if item.get("provider") != "subhd" or not item.get("episode"):
        return True
    # A range is parsed with the first episode number, but can cover multiple targets.
    return bool(re.search(
        r"(?:E|第)\s*\d{1,3}[集话話]?\s*(?:[-~～—至、+&]\s*(?:S\d{1,2})?E?|E)\s*(?:第)?\d{1,3}(?:\b|[集话話])"
        r"|全集|整季|全\s*\d+\s*集|\bcomplete\b",
        str(item.get("title") or ""), re.I,
    ))


def _subhd_series_conflict(result: Dict[str, Any], ctx: Dict[str, Any]) -> bool:
    if result.get("provider") != "subhd" or ctx["media_type"] != "tv":
        return False
    title = str(result.get("title") or "")
    if not _episode_from_text(title):
        return False
    found = _identity_ids(result)
    if any(ids & found[field] for field, ids in ctx["expected_ids"].items()):
        return False
    # A single English word inside another show's title or episode name is not
    # a series match. Keep translated aliases and titles before the episode marker.
    matched = [a for a in ctx["series_aliases"] if _strong_title_matches(a, title)]
    if not matched:
        return False
    prefix = _normalize_title_for_match(_RELEASE_MARKER.split(title, maxsplit=1)[0])
    for alias in matched:
        token = _normalize_title_for_match(alias)
        if not re.fullmatch(r"[a-z]+", token) or prefix.split()[-1:] == [token]:
            return False
    return True


def automatic_identity_conflict(
    result: Dict[str, Any],
    targets: List[Dict[str, Any]],
    *,
    member_name: str = "",
    _target_ctx: Optional[Dict[str, Any]] = None,
) -> str:
    """Reject explicit conflicts; unlabelled subtitle files remain usable."""
    if result.get("identity_status") == "failed":
        return str(result.get("reject_reason") or "候选媒体身份不匹配")
    ctx = _target_ctx or _build_target_match_context(targets)
    conflict = _metadata_conflict_reason(result, ctx["expected_ids"])
    if conflict:
        return conflict
    if _subhd_series_conflict(result, ctx):
        return "SubHD 剧名与分集标题混淆"
    movie = ctx["movie"]
    if movie and (_safe_int(result.get("season")) or _safe_int(result.get("episode"))
                  or str(result.get("media_type") or "").lower() in {"tv", "episode", "series"}):
        return "电影目标与剧集字幕冲突"
    aliases = ctx["target_aliases"]
    target_extra = ctx["target_extra"]
    target_year = ctx["target_year"] if movie else 0
    for label, is_member in ((str(result.get("title") or ""), False), (member_name, True)):
        if not label:
            continue
        hint = _episode_from_text(label)
        if movie and (hint or re.search(r"(?i)(?<![a-z0-9])s\d{1,2}(?![a-z0-9])|第\s*\d+\s*季", label)):
            return "电影目标与剧集字幕冲突"
        if movie and not target_extra and _EXTRA.search(label):
            return "正片目标与番外或短片字幕冲突"
        if hint:
            season, episode = hint
            if not any(
                (not _safe_int(target.get("episode")) or _safe_int(target.get("episode")) == episode)
                and (not season or not _safe_int(target.get("season")) or _safe_int(target.get("season")) == season)
                for target in targets
            ):
                return "季集不匹配"
        years = _extract_years(label)
        if target_year and years and target_year not in years:
            return "年份冲突"
        if not aliases or not (years or hint) or not _has_release_title(label):
            continue
        metadata_title = str(result.get("movie_name") or "") if not movie and not is_member else ""
        if not any(_strong_title_matches(alias, label) or _strong_title_matches(alias, metadata_title) for alias in aliases):
            return "包内文件片名不匹配" if is_member else "候选片名不匹配"
    return ""


def _safe_opensubtitles_title_identity(
    attrs: Dict[str, Any],
    file_info: Dict[str, Any],
    targets: List[Dict[str, Any]],
    *,
    target_aliases: Optional[List[str]] = None,
) -> bool:
    feature = attrs.get("feature_details") if isinstance(attrs.get("feature_details"), dict) else {}
    values = [
        attrs.get("release"),
        attrs.get("movie_name"),
        feature.get("title"),
        feature.get("movie_name"),
        file_info.get("file_name"),
    ]
    haystacks = [str(value or "") for value in values if str(value or "").strip()]
    aliases = target_aliases if target_aliases is not None else _title_aliases({}, targets)
    for alias in aliases:
        if _is_ambiguous_single_title_alias(alias):
            continue
        if any(_strong_title_matches(alias, haystack) for haystack in haystacks):
            return True
    return False


def _extract_years(value: str) -> List[int]:
    current_year = datetime.now().year + 1
    years = []
    for match in re.finditer(r"(?<!\d)(19\d{2}|20\d{2})(?!\d)", value or ""):
        year = int(match.group(1))
        if 1900 <= year <= current_year:
            years.append(year)
    return sorted(set(years))


def _year_from_upload_date(value: Any) -> int:
    match = re.match(r"\s*(19\d{2}|20\d{2})", str(value or ""))
    return int(match.group(1)) if match else 0


def _relevance_status(title: str, keyword: str, targets: List[Dict[str, Any]]) -> str:
    return _assess_result_match(title=title, keyword=keyword, targets=targets)["relevance_status"]


def _assess_result_match(
    *,
    title: str,
    keyword: str,
    targets: List[Dict[str, Any]],
    result_years: Optional[List[int]] = None,
    attrs: Optional[Dict[str, Any]] = None,
    file_info: Optional[Dict[str, Any]] = None,
    _target_ctx: Optional[Dict[str, Any]] = None,
    detail_page: bool = False,
) -> Dict[str, Any]:
    attrs = attrs or {}
    file_info = file_info or {}
    ctx = _target_ctx or _build_target_match_context(targets)
    haystack = " ".join(
        str(item or "")
        for item in [
            title,
            attrs.get("movie_name"),
            attrs.get("feature_details"),
            attrs.get("release"),
            file_info.get("file_name"),
        ]
    )
    score = 0
    reasons: List[str] = []
    reject_reason = ""
    year_reject_reason = ""
    title_matched = False
    metadata_matched = False
    file_title_matched = False

    target_aliases = ctx["target_aliases"]
    keyword_parts = _keyword_match_parts(keyword)
    series_aliases = ctx["series_aliases"]
    for alias in target_aliases:
        if _strong_title_matches(alias, haystack):
            title_matched = True
            score += 34
            reasons.append("标题别名命中")
            break
    if not title_matched:
        for part in keyword_parts:
            if _is_episode_only_keyword_part(part, keyword, targets, series_aliases=series_aliases):
                continue
            if _strong_title_matches(part, haystack):
                title_matched = True
                score += 18
                reasons.append("搜索词命中")
                break
    series_matched = any(_strong_title_matches(alias, haystack) for alias in series_aliases)
    file_name = str(file_info.get("file_name") or "")
    if file_name:
        file_title_matched = any(_strong_title_matches(alias, file_name) for alias in target_aliases)
        if file_title_matched and not title_matched:
            score += 28
            reasons.append("文件名标题命中")

    expected_ids, found_ids = ctx["expected_ids"], _identity_ids(attrs)
    metadata_matched = any(expected_ids[field] & found_ids[field] for field in expected_ids)
    if metadata_matched:
        score += 40
        reasons.append("媒体编号命中")
    reject_reason = automatic_identity_conflict(
        {**attrs, "title": title}, targets, member_name=file_name, _target_ctx=ctx,
    )

    target_year = ctx["target_year"]
    result_years = result_years if result_years is not None else _extract_years(haystack)
    if target_year and result_years:
        if target_year in result_years:
            score += 18
            reasons.append("年份一致")
        else:
            year_reject_reason = "年份冲突"
            reject_reason = reject_reason or year_reject_reason
    upload_year = _year_from_upload_date(attrs.get("upload_date") or attrs.get("uploaded_at"))
    if target_year and upload_year:
        if upload_year < target_year:
            year_reject_reason = year_reject_reason or "字幕上传时间早于资源年份"
            reject_reason = reject_reason or year_reject_reason
        else:
            reasons.append("上传年份可用")

    episode_ok = False
    episode_required = ctx["episode_required"]
    hint = _episode_from_text(haystack)
    if hint:
        season, episode = hint
        for target in targets or []:
            target_season = int(target.get("season") or 0)
            target_episode = int(target.get("episode") or 0)
            if episode == target_episode and (not season or not target_season or season == target_season):
                episode_ok = True
                score += 22
                reasons.append("季集一致")
                break
    elif _season_matches_text(haystack, ctx["seasons"]):
        episode_ok = True
        score += 10
        reasons.append("季一致")
    elif detail_page or not episode_required:
        episode_ok = True

    media_type = ctx["media_type"]
    if media_type == "tv" and not series_matched and not metadata_matched:
        title_matched = False
        reject_reason = reject_reason or "剧名身份不匹配"
    if media_type == "tv" and episode_required and not episode_ok:
        reject_reason = reject_reason or "季集不匹配"
    safe_tv_title_identity = (
        media_type == "tv"
        and year_reject_reason
        and _safe_opensubtitles_title_identity(attrs, file_info, targets, target_aliases=target_aliases)
    )
    if safe_tv_title_identity and reject_reason == year_reject_reason:
        reject_reason = ""

    if _guess_language_label(title):
        score += 6

    identity_ok = title_matched or metadata_matched or file_title_matched
    if not identity_ok:
        reject_reason = reject_reason or "无标题或媒体身份信号"
    year_ok_for_strong = (
        not target_year
        or not result_years
        or target_year in result_years
        or safe_tv_title_identity
    )
    if reject_reason:
        score = 0
        identity_status = "failed"
    elif metadata_matched or (
        (title_matched or file_title_matched)
        and year_ok_for_strong
        and episode_ok
    ):
        identity_status = "strong"
    else:
        identity_status = "weak"
    return {
        "score": score,
        "identity_status": identity_status,
        "relevance_status": "matched" if identity_status == "strong" else ("weak" if identity_status == "weak" else "failed"),
        "reject_reason": reject_reason,
        "match_detail": " / ".join(_unique_keywords(reasons)) or reject_reason,
    }


def _is_episode_only_keyword_part(
    part: str,
    keyword: str,
    targets: List[Dict[str, Any]],
    series_aliases: List[str],
) -> bool:
    if re.fullmatch(r"(?i)s\d{1,2}e\d{1,3}|e\d{1,3}", part or ""):
        return True
    if any(_strong_title_matches(alias, part) for alias in series_aliases):
        return False
    return _is_cjk_text(part) and len(part) >= 3 and part in _normalize_title_for_match(keyword) and len(targets or []) == 1


def _season_matches_text(value: str, seasons: set[int]) -> bool:
    for season in seasons:
        if re.search(rf"(?i)\bS{season:02d}\b|\bS{season}\b|第\s*{season}\s*季", value):
            return True
    return False


def _keyword_match_parts(value: str) -> List[str]:
    stopwords = {"a", "an", "and", "of", "the", "to", "in", "on", "for", "with", "part"}
    parts: List[str] = []
    for raw in re.split(r"[\s._\-:：,，]+", (value or "").lower()):
        part = raw.strip()
        if not part:
            continue
        if _is_generic_language_alias(part):
            continue
        if re.fullmatch(r"(19\d{2}|20\d{2})", part):
            continue
        if _is_cjk_text(part):
            if len(part) >= 3:
                parts.append(part)
        elif len(part) >= 3 and part not in stopwords:
            parts.append(part)
    return parts


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except Exception:
        return default


__all__ = [name for name in globals() if not name.startswith("__")]

from __future__ import annotations

from collections import defaultdict
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import quote

from .emby_refresh import EmbyConnection
from ..matching.subtitle_language import is_chinese_language_suffix


class EmbyTrackService(EmbyConnection):
    """Read stored library metadata only. Never request PlaybackInfo for a STRM."""

    def __init__(self, logger: Any, inventory: Any) -> None:
        super().__init__(logger)
        self._inventory = inventory

    def populate(self, targets: list[dict]) -> None:
        groups = defaultdict(list)
        for target in targets:
            tmdb = str(target.get("tmdb_id") or "")
            kind = target.get("media_type")
            if not tmdb.isdecimal() or not int(tmdb) or not target.get("path") or kind not in ("movie", "tv"):
                continue
            if kind == "tv" and not target.get("episode"):
                continue
            groups[kind, tmdb, int(target.get("season") or 0)].append(target)
        if not groups:
            return
        instances = self._configured_instances()
        if not instances:
            return
        for (kind, tmdb, season), group in groups.items():
            items = []
            failed = False
            for instance in instances.values():
                try:
                    items.extend(self._items(instance, kind, tmdb, season))
                except (AttributeError, ImportError, OSError, TypeError, ValueError) as exc:
                    failed = True
                    self._logger.warning("[SubtitleManualUpload] 读取 Emby 轨道失败 type=%s status=%s",
                                         type(exc).__name__, getattr(exc, "errno", None))
            for target in group:
                self._match(target, items, failed)

    def _items(self, instance: Any, kind: str, tmdb: str, season: int) -> list[dict]:
        user = instance.user
        if not user or not instance._host or not instance._apikey:
            raise ValueError("缺少 Emby 连接信息")
        client = self._request_utils()

        def read(path: str, fields: str, **params: Any) -> list[dict]:
            response = client.get_res(
                instance._host.rstrip("/") + "/emby/" + path,
                params={"Fields": fields, "EnableImages": "false", "EnableUserData": "false",
                        "GroupByPresentationUniqueKey": "false", **params},
                headers={"X-Emby-Token": instance._apikey}, timeout=4, allow_redirects=False,
            )
            if response is None or response.status_code != 200:
                raise OSError(getattr(response, "status_code", None), "Emby 查询失败")
            data = response.json()
            items = data.get("Items")
            if not isinstance(items, list) or len(items) < data.get("TotalRecordCount", 0):
                raise ValueError("Emby 媒体列表不完整")
            return items

        tv = kind == "tv"
        titles = read(
            f"Users/{quote(str(user), safe='')}/Items",
            "ProviderIds" if tv else "Path,ProviderIds,MediaStreams",
            Recursive="true", IncludeItemTypes="Series" if tv else "Movie", AnyProviderIdEquals=f"tmdb.{tmdb}",
        )
        titles = [item for item in titles if str((item.get("ProviderIds") or {}).get("Tmdb")) == tmdb]
        if not tv:
            return titles
        episodes = []
        for series in titles:
            series_id = str(series.get("Id") or "")
            if not series_id:
                raise ValueError("Emby 剧集缺少编号")
            batch = read(f"Shows/{quote(series_id, safe='')}/Episodes", "Path,MediaStreams",
                         UserId=user, Season=season)
            episodes.extend(ep for ep in batch if str(ep.get("SeriesId")) == series_id
                            and ep.get("ParentIndexNumber") == season)
        return episodes

    def _match(self, target: dict, items: list[dict], failed: bool) -> None:
        # Mount points may differ. Only accept a unique directory + filename within the same title/episode.
        path = PurePosixPath(target["path"].replace("\\", "/"))
        candidates = items
        if target["media_type"] == "tv":
            candidates = [item for item in items if item.get("IndexNumber") == int(target["episode"])]
        exact, mapped = [], []
        for item in candidates:
            other = PurePosixPath((item.get("Path") or "").replace("\\", "/"))
            if other == path:
                exact.append(item)
            elif path.parent.name and other.parts[-2:] == path.parts[-2:]:
                mapped.append(item)
        matches = exact or mapped
        if len(matches) != 1:
            target["embedded_status"] = "ambiguous" if candidates else ("unavailable" if failed else "missing")
            return
        streams = matches[0].get("MediaStreams") or []
        if not isinstance(streams, list) or any(not isinstance(s, dict) for s in streams):
            target["embedded_status"] = "unavailable"
            return
        if not any(s.get("Type") == "Video" and s.get("Codec") for s in streams):
            target["embedded_status"] = "unknown"
            return
        tracks = [self._track(s) for s in streams if s.get("Type") == "Subtitle" and s.get("IsExternal") is False]
        target.update(embedded_status="ready", embedded_subtitles=tracks,
                      has_embedded_subtitle=bool(tracks), embedded_subtitle_count=len(tracks))

    def _track(self, stream: dict) -> dict:
        language = stream.get("Language") or ""
        title = stream.get("Title") or stream.get("DisplayTitle") or ""
        suffix = self._inventory.embedded_subtitle_language_suffix(language, title)
        # Emby already identified the language, including for bitmap tracks such as PGS.
        usable = self._inventory.is_full_subtitle_track(title, {
            "forced": stream.get("IsForced"), "comment": stream.get("IsCommentary"),
        })
        return {
            "index": stream.get("Index"), "codec": stream.get("Codec") or "", "language": language,
            "title": title, "language_suffix": suffix, "is_chinese": is_chinese_language_suffix(suffix),
            "usable": usable and suffix != "und",
        }

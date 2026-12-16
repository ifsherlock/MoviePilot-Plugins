from __future__ import annotations

import threading
from collections import OrderedDict
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from test_subtitlemanualupload_auto_retry import NO_SUBTITLE, queue_env  # noqa: F401
from test_subtitlemanualupload_sup import emby_refresh_test_runtime, sup_modules  # noqa: F401


VIDEO = {"Type": "Video", "Codec": "hevc"}
PGS = {"Type": "Subtitle", "Index": 2, "IsExternal": False, "Codec": "PGSSUB", "Language": "chi"}


def movie(**overrides):
    return dict(id="film", path="/local/Film/Film.strm", tmdb_id=42, media_type="movie") | overrides


def item(*streams, path="/server/Film/Film.strm", **fields):
    return {"Path": path, "MediaStreams": list(streams), "ProviderIds": {"Tmdb": "42"}, **fields}


def response(*items):
    return SimpleNamespace(status_code=200, json=lambda: {"Items": list(items)})


@pytest.fixture
def runtime(sup_modules, queue_env, monkeypatch):
    owner = queue_env.owner
    language = sup_modules.language
    inventory = sup_modules.load("catalog.subtitle_inventory").SubtitleInventory(
        subtitle_exts={".srt"}, stream_exts={".strm"}, embedded_text_codecs={"subrip"},
        embedded_image_codecs={"pgssub"}, embedded_probe_cache=OrderedDict(), embedded_probe_cache_max_size=8,
        trust_transfer_history_paths=False, normalize_text=language.normalize_text,
        normalize_language_suffix=language.normalize_language_suffix, is_chinese_language_suffix=language.is_chinese_language_suffix,
        detect_language_profile=Mock(), safe_int=owner._safe_int, subtitle_backup_path=Mock(),
        subprocess_module=Mock(), logger_warning=Mock(),
    )
    server, helper, client = emby_refresh_test_runtime(monkeypatch, sup_modules.generation)
    server.user = "viewer"
    helper.get_services.return_value["other"] = SimpleNamespace(type="jellyfin", instance=server)
    tracks = sup_modules.load("integrations.emby_tracks").EmbyTrackService(Mock(), inventory)
    owner.services.emby_tracks = lambda: tracks
    owner._subtitle_inventory = lambda: inventory
    owner._online_service = Mock()
    owner._detect_language_profile = Mock()
    owner._check_online_rate_limit = Mock()
    owner._auto_transfer_subtitle_strategy = "online_source_only"
    owner._normalize_auto_transfer_subtitle_strategy = lambda value: value
    owner._auto_skip_chinese_media_on_transfer = False
    owner._auto_subtitle_language_priority = ["chi"]
    owner._auto_subtitle_language_strict = True
    external = {}
    owner._target_from_entry = lambda entry: dict(entry, subtitles=external.get(entry["id"], []),
                                                   is_stream=entry["path"].endswith(".strm"))
    module = sup_modules.load("auto_transfer.auto_transfer")
    params = dict(logger=Mock(), threading_module=threading, time_module=queue_env.clock, http_exception=RuntimeError)
    service = module.AutoTransferService(owner, **params, collaborators=module.AutoTransferCollaborators.from_owner(owner, **params))
    service.auto_search_write_subtitle = Mock(return_value=NO_SUBTITLE)
    service.ensure_transfer_auto_worker = Mock()
    queue = service._queue

    def process(*entries):
        if entries:
            assert queue.enqueue_entries(list(entries)) == (len(entries), 0)
        queue_env.clock.now += 3
        batch, _ = queue.claim_next_batch()
        assert batch
        service.process_transfer_auto_task_batch(batch)
        return {task["entry"]["id"]: task for task in owner._auto_transfer_tasks.values()}

    return SimpleNamespace(tracks=tracks, client=client, owner=owner, process=process, external=external,
                           service=service, inventory=inventory, search=service.auto_search_write_subtitle,
                           clock=queue_env.clock, http=client.get_res)


def test_reads_matching_version_without_streaming_and_preserves_track_roles(runtime):
    env = runtime
    env.http.return_value = response(
        item(VIDEO, path="/server/Film/Film.mkv"),
        item(VIDEO, PGS, dict(PGS, IsExternal=True), dict(PGS, IsForced=True),
             dict(PGS, Title="Commentary"), dict(PGS, DisplayTitle="歌词"), dict(PGS, Language="und")),
    )
    target = movie()
    env.tracks.populate([target])
    assert target["embedded_status"] == "ready"
    tracks = target["embedded_subtitles"]
    assert len(tracks) == 5 and tracks[0]["codec"] == "PGSSUB" and tracks[0]["is_chinese"]
    assert [t["usable"] for t in tracks] == [True, False, False, False, False]
    env.http.assert_called_once()
    url, kwargs = env.http.call_args.args[0], env.http.call_args.kwargs
    assert url.endswith("/emby/Users/viewer/Items") and "api_key" not in kwargs["params"]
    assert kwargs["params"]["AnyProviderIdEquals"] == "tmdb.42" and kwargs["allow_redirects"] is False
    assert kwargs["params"]["GroupByPresentationUniqueKey"] == "false"
    assert "MediaSources" not in kwargs["params"]["Fields"] and "X-Emby-Token" in kwargs["headers"]
    env.client.post_res.assert_not_called()


@pytest.mark.parametrize("track,priority,skip", [
    (PGS, "chi", True), (PGS, "chi&eng", False), (dict(PGS, DisplayTitle="中英双语"), "chi&eng", True),
    (dict(PGS, IsExternal=True), "chi", False), (dict(PGS, IsForced=True), "chi", False),
    (dict(PGS, Title="Commentary"), "chi", False), (dict(PGS, Language="eng"), "chi", False),
])
def test_ready_track_never_reprobes_or_waits(runtime, track, priority, skip):
    env = runtime
    env.owner._auto_subtitle_language_priority = [priority]
    env.http.return_value = response(item(VIDEO, track, path="/server/Film/Film.mkv"))
    env.inventory.embedded_subtitle_tracks_for_target = Mock(side_effect=AssertionError("unnecessary probe"))
    task = env.process(movie(path="/local/Film/Film.mkv"))["film"]
    assert task["status"] == ("skipped" if skip else "retry_wait")
    assert env.search.call_count == int(not skip)
    assert "_auto_target" not in task["entry"]


def test_no_queries_for_existing_external_or_missing_identity(runtime):
    runtime.external["film"] = [{"language_suffix": "chi"}]
    assert runtime.process(movie())["film"]["status"] == "skipped"
    assert runtime.process(movie(id="other", path="/film/other.strm", tmdb_id=None))["other"]["status"] == "retry_wait"
    runtime.http.assert_not_called()


@pytest.mark.parametrize("reply", [response(), response(item()), response(item(dict(PGS, IsExternal=True)))])
def test_only_one_wait_then_strm_search_and_fresh_metadata_on_daily_retry(runtime, reply):
    env = runtime
    env.http.side_effect = [reply, reply, response(item(VIDEO, PGS))]
    task = env.process(movie())["film"]
    assert task["next_run_ts"] == task["created_ts"] + 300 and task["emby_waited"]
    assert task["status"] == "pending" and task["auto_retry_count"] == 0
    env.search.assert_not_called()
    env.clock.now = task["next_run_ts"]
    env.process()
    assert task["status"] == "retry_wait" and task["auto_retry_count"] == 0
    assert task["next_run_ts"] == env.clock.now + 86400
    env.clock.now = task["next_run_ts"]
    env.process()
    assert task["status"] == "skipped" and task["auto_retry_count"] == 1
    assert env.http.call_count == 3 and env.search.call_count == 1
    env.inventory._subprocess.run.assert_not_called()


def test_external_added_during_wait_ends_task_before_second_query(runtime):
    runtime.http.return_value = response()
    task = runtime.process(movie())["film"]
    runtime.external["film"] = [{"language_suffix": "chi"}]
    runtime.clock.now = task["next_run_ts"]
    runtime.process()
    assert task["status"] == "skipped" and runtime.http.call_count == 1
    runtime.search.assert_not_called()


@pytest.mark.parametrize("reply", [None, SimpleNamespace(status_code=401), response(item(VIDEO, PGS)),
                                   response(item(VIDEO, PGS, path="/one/Film/Film.mkv"),
                                            item(VIDEO, path="/two/Film/Film.mkv"))])
def test_unavailable_or_ambiguous_falls_back_immediately(runtime, reply):
    runtime.http.return_value = reply
    runtime.inventory.embedded_subtitle_tracks_for_target = Mock(return_value=[{"language_suffix": "chi"}])
    task = runtime.process(movie(path="/local/Film/Film.mkv"))["film"]
    assert task["status"] == "skipped" and not task.get("emby_waited")
    runtime.inventory.embedded_subtitle_tracks_for_target.assert_called_once()


def test_no_emby_keeps_immediate_original_flow(runtime):
    runtime.tracks._configured_instances = lambda: {}
    assert runtime.process(movie())["film"]["status"] == "retry_wait"
    runtime.http.assert_not_called()


def test_season_queries_once_before_cache_skips_ready_and_defers_only_missing(runtime):
    def episode(number):
        return movie(id=str(number), media_type="tv", season=1, episode=number, path=f"/local/S1/E{number}.strm")

    def ep_item(number, *streams):
        return item(*streams, path=f"/server/S1/E{number}.strm", SeriesId="show", IndexNumber=number, ParentIndexNumber=1)

    runtime.http.side_effect = [response(item(Id="show")), response(ep_item(1, VIDEO, PGS), ep_item(2, VIDEO), ep_item(3))]
    runtime.service.auto_write_from_season_cache = Mock(return_value={"written_by_target": {}})
    runtime.service.auto_search_write_season_package = Mock(return_value={"written_by_target": {}})
    tasks = runtime.process(episode(1), episode(2), episode(3))
    assert [tasks[str(n)]["status"] for n in (1, 2, 3)] == ["skipped", "retry_wait", "pending"]
    assert [e["id"] for e in runtime.service.auto_write_from_season_cache.call_args.args[0]] == ["2"]
    assert tasks["3"]["id"] not in runtime.search.call_args.kwargs["task_ids"]
    assert runtime.http.call_count == 2 and runtime.http.call_args.args[0].endswith("/Shows/show/Episodes")


def test_local_file_uses_probe_only_after_the_single_wait(runtime):
    runtime.http.return_value = response()
    probe = Mock(return_value=[{"language_suffix": "chi"}])
    runtime.inventory.embedded_subtitle_tracks_for_target = probe
    task = runtime.process(movie(path="/local/Film/Film.mkv"))["film"]
    probe.assert_not_called()
    runtime.clock.now = task["next_run_ts"]
    runtime.process()
    assert task["status"] == "skipped" and task["auto_retry_count"] == 0
    assert runtime.http.call_count == 2
    probe.assert_called_once()
    runtime.search.assert_not_called()


def test_late_emby_import_resolves_before_first_search(runtime):
    runtime.http.side_effect = [response(), response(item(VIDEO, PGS))]
    task = runtime.process(movie())["film"]
    runtime.clock.now = task["next_run_ts"]
    runtime.process()
    assert task["status"] == "skipped" and task["auto_retry_count"] == 0
    runtime.search.assert_not_called()


def test_only_video_and_external_tracks_is_confirmed_empty(runtime):
    runtime.http.return_value = response(item(VIDEO, dict(PGS, IsExternal=True)))
    target = movie()
    runtime.tracks.populate([target])
    assert target["embedded_status"] == "ready" and target["embedded_subtitles"] == []

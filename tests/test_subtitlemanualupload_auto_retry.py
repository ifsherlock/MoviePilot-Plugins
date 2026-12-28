from __future__ import annotations

import copy
import hashlib
import os
import threading
import types
from collections import OrderedDict
from unittest.mock import Mock

import pytest

from test_subtitlemanualupload_sup import sup_modules  # noqa: F401
from test_subtitlemanualupload_language_workflow import entry_for, serve_zip, subtitle_zip, workflow  # noqa: F401


@pytest.fixture
def queue_env(sup_modules):
    clock = types.SimpleNamespace(now=1000.0)
    clock.time = lambda: clock.now
    storage = {}
    workers = []

    def make(enabled=True):
        owner = types.SimpleNamespace(
            _enabled=True,
            _auto_transfer_retry_enabled=enabled,
            _auto_transfer_retry_interval_hours=24,
            _auto_transfer_retry_max_attempts=3,
            _auto_transfer_tasks=OrderedDict(),
            _auto_transfer_worker=None,
            _auto_transfer_stopping=False,
            _auto_transfer_queue_history_limit=200,
            _auto_transfer_queue_debounce_seconds=3,
            _transfer_auto_lock=threading.Lock(),
            _transfer_auto_recent={},
            _transfer_auto_dedupe_seconds=300,
            _auto_season_package_cache=OrderedDict(),
            _normalize_text=lambda value: str(value or ""),
            _hash_text=lambda value: hashlib.sha256(value.encode()).hexdigest(),
            _safe_int=lambda value, default=0: int(value or default),
            _entry_filesystem_signature=sup_modules.load("catalog.target_normalizers").entry_filesystem_signature,
            _json_clone=copy.deepcopy,
            _timestamp_iso=lambda value: str(value) if value else "",
            services=types.SimpleNamespace(local_media_catalog=lambda: types.SimpleNamespace(
                filter_existing_local_entries=lambda entries: list(entries),
            )),
            get_data=lambda key: copy.deepcopy(storage.get(key)),
            save_data=lambda key, value: storage.update({key: copy.deepcopy(value)}),
        )
        cls = sup_modules.load("auto_transfer.auto_transfer_queue").AutoTransferQueue
        queue = cls(owner, time_module=clock, ensure_worker=lambda: workers.append(True))
        return owner, queue

    owner, queue = make()
    queue.restore()
    return types.SimpleNamespace(owner=owner, queue=queue, clock=clock, storage=storage, make=make, workers=workers)


def entry(name="movie", **overrides):
    return {"id": name, "path": f"/media/{name}.mkv", "filename": f"{name}.mkv", "media_type": "movie", **overrides}


def queued_task(env, **fields):
    assert env.queue.enqueue_entries([entry(**fields)])[0] == 1
    return list(env.owner._auto_transfer_tasks.values())[-1]


NO_SUBTITLE = {"status": "failed", "reason_code": "no_subtitle", "reason": "未找到字幕"}


def test_video_key_ignores_directory_changes_but_tracks_storage_size_and_mtime(queue_env, tmp_path, sup_modules):
    env = queue_env
    video = tmp_path / "movie.mkv"
    video.write_bytes(b"video")
    target = entry(path=str(video))
    cache_signature = sup_modules.load("catalog.target_normalizers").entry_filesystem_signature
    original_signature = cache_signature(target)
    key = env.queue.entry_key(target)
    assert env.queue.enqueue_entries([target]) == (1, 0)
    directory_time = tmp_path.stat().st_mtime_ns
    (tmp_path / "movie.zh.srt").write_bytes(b"subtitle")
    os.utime(tmp_path, ns=(directory_time, directory_time + 10_000_000_000))
    assert cache_signature(target) != original_signature
    assert env.queue.entry_key({**target, "id": "new-history-id", "storage": "local"}) == key
    assert env.queue.entry_key({**target, "storage": "other"}) != key
    assert env.queue.enqueue_entries([target]) == (0, 1)
    env.clock.now += 301
    assert env.queue.enqueue_entries([target]) == (0, 1)
    stamp = video.stat().st_mtime_ns
    video.write_bytes(b"longer video")
    os.utime(video, ns=(stamp, stamp))
    assert env.queue.enqueue_entries([target]) == (1, 0)
    os.utime(video, ns=(stamp, stamp + 10_000_000_000))
    owner, queue = env.make()
    queue.restore()
    assert queue.enqueue_entries([target]) == (1, 0)
    assert len(owner._auto_transfer_tasks) == 3


def test_trusted_history_uses_event_metadata_without_accessing_video(queue_env, monkeypatch):
    queue_env.owner._trust_transfer_history_paths = True
    target = entry(origin="transfer_history", size=123)
    with monkeypatch.context() as patch:
        patch.setattr("pathlib.Path.stat", Mock(side_effect=AssertionError("unexpected video stat")))
        key = queue_env.queue.entry_key(target)
        assert key != queue_env.queue.entry_key({**target, "size": 456})


def test_old_active_keys_merge_without_resetting_retry_progress(queue_env):
    env = queue_env
    task = queued_task(env)
    env.queue.finish_task(task["id"], NO_SUBTITLE)
    payload = env.storage["auto_transfer_queue"]
    payload["version"] = 1
    saved = payload["tasks"][0]
    saved.update(entry_key="old-key", group_key="old-key", auto_retry_count=2)
    payload["tasks"].insert(0, {**saved, "id": "duplicate", "entry_key": "other-key",
                                "group_key": "other-key", "status": "in_progress", "auto_retry_count": 0})
    owner, queue = env.make()
    queue.restore()
    restored = owner._auto_transfer_tasks[task["id"]]
    assert restored["entry_key"] == restored["group_key"] == queue.entry_key(entry())
    assert restored["next_run_ts"] == task["next_run_ts"]
    assert queue.summary()["active"] == 1
    assert queue.enqueue_entries([entry()]) == (0, 1)
    env.clock.now = restored["next_run_ts"]
    batch, _ = queue.claim_next_batch()
    assert [(item["id"], item["auto_retry_count"]) for item in batch] == [(task["id"], 3)]


@pytest.mark.parametrize("legacy", [True, False])
def test_exhausted_history_blocks_reimport_but_allows_manual_retry_and_replacement(queue_env, tmp_path, legacy):
    env = queue_env
    video = tmp_path / "movie.mkv"
    video.write_bytes(b"video")
    target = entry(path=str(video))
    env.owner._auto_transfer_retry_max_attempts = 1
    task = queued_task(env, path=str(video))
    env.queue.finish_task(task["id"], NO_SUBTITLE)
    env.clock.now = task["next_run_ts"]
    env.queue.claim_next_batch()
    env.queue.finish_task(task["id"], NO_SUBTITLE)
    assert env.queue.enqueue_entries([target]) == (0, 1)
    if legacy:
        payload = env.storage["auto_transfer_queue"]
        payload["version"] = 1
        payload["tasks"][0].update(entry_key="legacy", group_key="legacy")
        payload["tasks"][0].pop("auto_retry_exhausted", None)
    owner, queue = env.make()
    queue.restore()
    assert queue.enqueue_entries([target]) == (0, 1)
    assert queue.retry_task(task["id"])
    retried = queue.claim_next_batch()[0][0]
    assert retried["id"] == task["id"] and retried["retry_count"] == 1
    queue.finish_task(task["id"], NO_SUBTITLE)
    video.write_bytes(b"a new version")
    assert queue.enqueue_entries([target]) == (1, 0)
    assert len(owner._auto_transfer_tasks) == 2


def test_blocked_reimport_does_not_renew_dedupe_after_history_cleanup(queue_env):
    env = queue_env
    env.owner._auto_transfer_retry_max_attempts = 1
    task = queued_task(env)
    env.queue.finish_task(task["id"], NO_SUBTITLE)
    env.clock.now = task["next_run_ts"]
    env.queue.claim_next_batch()
    env.queue.finish_task(task["id"], NO_SUBTITLE)
    assert env.queue.enqueue_entries([entry()]) == (0, 1)
    assert env.queue.clear_history() == 1
    assert env.queue.enqueue_entries([entry()]) == (1, 0)


def test_emby_wait_uses_original_deadline_and_budget_across_restarts(queue_env):
    env = queue_env
    task = queued_task(env)
    claimed = env.queue.claim_next_batch()[0][0]
    env.clock.now += 73
    assert env.queue.can_wait_for_emby(claimed)
    env.queue.finish_tasks({task["id"]: {"status": "wait_emby", "reason": "等待 Emby 入库"}})
    assert task["status"] == "pending" and task["active"]
    assert task["next_run_ts"] == task["created_ts"] + 300
    assert task["message"] == "等待 Emby 入库"
    assert not env.queue.can_wait_for_emby(task)
    env.clock.now = task["next_run_ts"] - 1
    owner, queue = env.make()
    queue.restore()
    restored = owner._auto_transfer_tasks[task["id"]]
    assert not queue.can_wait_for_emby(restored)
    queue.finish_tasks({task["id"]: {"status": "wait_emby"}})
    assert restored["next_run_ts"] == task["created_ts"] + 300
    assert queue.enqueue_entries([entry()]) == (0, 1)
    assert queue.claim_next_batch() == ([], 1)
    env.clock.now += 1
    _, queue = env.make()
    queue.restore()
    batch, delay = queue.claim_next_batch()
    assert delay == 0 and len(batch) == 1
    resumed = batch[0]
    assert resumed["id"] == task["id"] and not queue.can_wait_for_emby(resumed)
    assert resumed["auto_retry_count"] == resumed.get("retry_count", 0) == 0
    queue.finish_task(task["id"], NO_SUBTITLE)
    assert queue.summary()["retry_wait"] == 1


def test_emby_wait_excludes_expired_first_attempt_and_both_retry_types(queue_env):
    env = queue_env
    task = queued_task(env)
    claimed = env.queue.claim_next_batch()[0][0]
    env.clock.now += 299
    assert env.queue.can_wait_for_emby(claimed)
    env.clock.now += 1
    assert not env.queue.can_wait_for_emby(claimed)
    env.queue.finish_task(task["id"], {"status": "wait_emby"})
    assert env.queue.claim_next_batch()[0][0]["id"] == task["id"]
    manual = queued_task(env, name="manual")
    env.queue.finish_task(manual["id"], NO_SUBTITLE)
    assert env.queue.retry_task(manual["id"])
    assert not env.queue.can_wait_for_emby(env.queue.claim_next_batch()[0][0])
    env.owner._auto_transfer_retry_interval_hours = 0.01
    auto = queued_task(env, name="auto")
    env.queue.finish_task(auto["id"], NO_SUBTITLE)
    env.clock.now = auto["next_run_ts"]
    assert not env.queue.can_wait_for_emby(env.queue.claim_next_batch()[0][0])


def test_due_emby_wait_does_not_wait_for_fresh_episode_or_delay_other_results(queue_env):
    env = queue_env
    show = {"media_type": "tv", "media_key": "show", "season": 1}
    first = queued_task(env, name="ep1", **show)
    second = queued_task(env, name="ep2", **show)
    env.clock.now += 3
    assert len(env.queue.claim_next_batch()[0]) == 2
    env.queue.finish_tasks({first["id"]: {"status": "wait_emby"}, second["id"]: {"status": "written"}})
    assert second["status"] == "completed"
    env.clock.now = first["created_ts"] + 300
    fresh = queued_task(env, name="ep3", **show)
    batch, _ = env.queue.claim_next_batch()
    assert [item["id"] for item in batch] == [first["id"]]
    assert fresh["status"] == "pending"


def test_retry_waits_for_deadline_and_stops_after_three_additional_attempts(queue_env):
    env = queue_env
    task = queued_task(env)
    task_id = task["id"]
    assert env.queue.claim_next_batch()[0][0]["id"] == task_id
    for attempt in range(3):
        env.queue.finish_task(task_id, NO_SUBTITLE)
        assert task["status"] == "retry_wait"
        assert task["auto_retry_count"] == attempt
        assert task["next_run_ts"] == env.clock.now + 86400
        env.clock.now = task["next_run_ts"] - 1
        assert env.queue.claim_next_batch() == ([], 1)
        assert env.queue.enqueue_entries([entry()]) == (0, 1)
        env.clock.now += 1
        batch, _ = env.queue.claim_next_batch()
        assert [item["id"] for item in batch] == [task_id]
        assert task["auto_retry_count"] == attempt + 1
    env.queue.finish_task(task_id, NO_SUBTITLE)
    assert task["status"] == "failed"
    assert task["next_run_ts"] == 0
    assert "次数已用尽" in task["message"]
    assert len(env.owner._auto_transfer_tasks) == 1
    env.clock.now += 86400
    assert env.queue.claim_next_batch() == ([], -1)


@pytest.mark.parametrize("result", [
    {"status": "skipped", "reason": "中文资源自动跳过"},
    {"status": "skipped", "reason": "目标已有符合语言要求的字幕"},
    {"status": "failed", "reason_code": "not_configured", "reason": "未配置字幕源"},
    {"status": "failed", "reason_code": "write_failed", "reason": "低可信，拒绝写入"},
    {"status": "written"},
    {"status": "ai_submitted"},
])
def test_terminal_results_never_schedule_automatic_retry(queue_env, result):
    task = queued_task(queue_env)
    queue_env.queue.finish_task(task["id"], result)
    assert task["status"] in {"completed", "skipped", "failed"}
    assert task["auto_retry_count"] == 0
    assert task["next_run_ts"] == 0
    assert queue_env.queue.claim_next_batch() == ([], -1)


def test_cancel_pending_removes_entire_waiting_queue_and_preserves_other_tasks(queue_env):
    env = queue_env
    env.owner._auto_transfer_queue_history_limit = 3000
    entries = [entry(str(i)) for i in range(2010)]
    assert env.queue.enqueue_entries(entries) == (2010, 0)
    batch, _ = env.queue.claim_next_batch()
    running = batch[0]["id"]
    retry, completed, failed, skipped = list(env.owner._auto_transfer_tasks)[1:5]
    env.queue.finish_tasks({
        retry: NO_SUBTITLE, completed: {"status": "written"},
        failed: {"status": "failed"}, skipped: {"status": "skipped"},
    })
    env.queue.finish_task(list(env.owner._auto_transfer_tasks)[1], {"status": "wait_emby"})
    assert env.queue.summary()["retry_wait"] == 1
    assert env.queue.summary()["pending"] == 2005
    preserved = {running, completed, failed, skipped}
    before = copy.deepcopy([t for k, t in env.owner._auto_transfer_tasks.items() if k in preserved])
    env.owner.save_data = Mock(wraps=env.owner.save_data)
    env.owner._auto_transfer_wakeup.clear()

    assert env.queue.cancel_pending() == 2006
    assert env.owner._auto_transfer_wakeup.is_set()
    assert list(env.owner._auto_transfer_tasks.values()) == before
    assert env.storage["auto_transfer_queue"]["tasks"] == before
    assert env.queue.cancel_pending() == 0
    env.owner.save_data.assert_called_once()
    assert not env.queue.retry_task(retry)
    env.queue.finish_task(running, {"status": "written"})
    owner, restored = env.make()
    restored.restore()
    assert set(owner._auto_transfer_tasks) == preserved
    assert restored.claim_next_batch() == ([], -1)
    assert env.queue.enqueue_entries([entries[1], entries[-1], entries[2]]) == (2, 1)


def test_cancel_pending_rolls_back_on_save_failure(queue_env, sup_modules, monkeypatch):
    env = queue_env
    task = queued_task(env)
    before = copy.deepcopy(env.storage)
    error = sup_modules.load("auto_transfer.auto_transfer_queue").AutoTransferPersistenceError
    with monkeypatch.context() as patch:
        patch.setattr(env.owner, "save_data", Mock(side_effect=OSError("disk full")))
        with pytest.raises(error, match="disk full"):
            env.queue.cancel_pending()
    assert env.queue.summary()["pending"] == 1
    assert task["entry_key"] in env.owner._transfer_auto_recent
    env.queue.flush_pending()
    assert env.storage == before
    assert env.queue.cancel_pending() == 1


def test_disabled_retry_keeps_failed_outcome(queue_env):
    env = queue_env
    env.owner._auto_transfer_retry_enabled = False
    task = queued_task(env)
    env.queue.finish_task(task["id"], NO_SUBTITLE)
    assert task["status"] == "failed"
    assert env.queue.summary()["retry_wait"] == 0


def test_custom_interval_and_changed_budget_apply_on_reload(queue_env):
    env = queue_env
    env.owner._auto_transfer_retry_interval_hours = 48
    task = queued_task(env)
    env.queue.finish_task(task["id"], NO_SUBTITLE)
    assert task["next_run_ts"] == env.clock.now + 48 * 3600
    env.clock.now = task["next_run_ts"]
    env.queue.claim_next_batch()
    env.queue.finish_task(task["id"], NO_SUBTITLE)
    env.owner._auto_transfer_retry_max_attempts = 1
    env.queue.restore()
    assert task["status"] == "failed"
    assert task["auto_retry_count"] == 1


def test_restart_preserves_retry_deadline_budget_and_task_identity(queue_env):
    env = queue_env
    task = queued_task(env)
    env.queue.finish_task(task["id"], NO_SUBTITLE)
    original = copy.deepcopy(task)
    env.queue.stop()
    owner, queue = env.make()
    queue.restore()
    restored = owner._auto_transfer_tasks[task["id"]]
    assert restored == original
    assert queue.enqueue_entries([entry()]) == (0, 1)
    env.clock.now = restored["next_run_ts"]
    assert queue.claim_next_batch()[0][0]["auto_retry_count"] == 1
    # A process exit during execution resumes that attempt without spending another retry.
    second_owner, second_queue = env.make()
    second_queue.restore()
    assert second_owner._auto_transfer_tasks[task["id"]]["status"] == "pending"
    assert second_queue.claim_next_batch()[0][0]["auto_retry_count"] == 1


def test_turning_retry_off_cancels_saved_waiting_tasks(queue_env):
    env = queue_env
    task = queued_task(env)
    env.queue.finish_task(task["id"], NO_SUBTITLE)
    owner, queue = env.make(enabled=False)
    queue.restore()
    assert owner._auto_transfer_tasks[task["id"]]["status"] == "failed"
    assert "已关闭" in owner._auto_transfer_tasks[task["id"]]["message"]
    env.clock.now += 86400
    assert queue.claim_next_batch() == ([], -1)


def test_future_retry_does_not_block_fresh_task_or_join_same_season_batch(queue_env):
    env = queue_env
    future = queued_task(env, name="ep1", media_type="tv", media_key="show", season=1)
    env.queue.finish_task(future["id"], NO_SUBTITLE)
    fresh = queued_task(env, name="ep2", media_type="tv", media_key="show", season=1)
    env.clock.now += 3
    batch, _ = env.queue.claim_next_batch()
    assert [task["id"] for task in batch] == [fresh["id"]]
    assert future["status"] == "retry_wait"


def test_manual_retry_cannot_duplicate_an_existing_active_target(queue_env):
    env = queue_env
    old = queued_task(env)
    env.queue.finish_task(old["id"], {"status": "failed", "reason": "not retryable"})
    env.clock.now += 301
    queued_task(env)
    assert env.queue.retry_task(old["id"]) is False
    assert env.queue.summary()["active"] == 1


def test_manual_retry_of_waiting_task_uses_same_task_without_spending_auto_budget(queue_env):
    env = queue_env
    task = queued_task(env)
    env.queue.finish_task(task["id"], NO_SUBTITLE)
    assert env.queue.retry_task(task["id"])
    assert task["next_run_ts"] == 0
    assert task["auto_retry_count"] == 0
    assert env.queue.claim_next_batch()[0][0]["id"] == task["id"]
    assert len(env.owner._auto_transfer_tasks) == 1


def test_history_cleanup_and_limit_keep_waiting_retries(queue_env):
    env = queue_env
    env.owner._auto_transfer_queue_history_limit = 1
    waiting = queued_task(env)
    env.queue.finish_task(waiting["id"], NO_SUBTITLE)
    completed = queued_task(env, name="other")
    env.queue.finish_task(completed["id"], {"status": "written"})
    assert list(env.owner._auto_transfer_tasks) == [waiting["id"]]
    assert env.queue.clear_history() == 0
    snapshot = env.queue.snapshot()
    assert snapshot["summary"]["retry_wait"] == 1
    assert snapshot["tasks"][0]["next_run_at"]
    assert "entry" not in snapshot["tasks"][0]


@pytest.mark.parametrize("mutation", [
    lambda payload: payload.update(version=99),
    lambda payload: payload["tasks"][0].update(next_run_ts=float("nan")),
    lambda payload: payload["tasks"][0].update(auto_retry_count=-1),
    lambda payload: payload["tasks"][0].update(retry_count=-1),
    lambda payload: payload["tasks"][0].update(emby_waited="false"),
    lambda payload: payload["tasks"][0].update(auto_retry_exhausted="false"),
    lambda payload: payload["tasks"].append({**payload["tasks"][0], "id": "duplicate-target"}),
])
def test_invalid_persisted_queue_fails_visibly_without_overwriting_storage(queue_env, mutation):
    env = queue_env
    queued_task(env)
    mutation(env.storage["auto_transfer_queue"])
    before = repr(env.storage)
    _, queue = env.make()
    with pytest.raises(ValueError):
        queue.restore()
    assert repr(env.storage) == before


def test_config_reload_preserves_live_queue_and_lock(queue_env, sup_modules):
    env = queue_env
    task = queued_task(env)
    original_tasks = env.owner._auto_transfer_tasks
    original_lock = env.owner._transfer_auto_lock
    worker = env.owner._auto_transfer_worker = Mock()
    sup_modules.load("config.config_runtime").reset_runtime_state(env.owner)
    env.queue.restore()
    assert env.owner._auto_transfer_tasks is original_tasks
    assert env.owner._transfer_auto_lock is original_lock
    assert env.owner._auto_transfer_worker is worker
    assert task["id"] in env.owner._auto_transfer_tasks


def test_disabled_plugin_preserves_tasks_without_running(queue_env):
    env = queue_env
    queued_task(env)
    env.owner._enabled = False
    env.queue.restore()
    assert env.queue.claim_next_batch() == ([], -1)
    assert env.queue.summary()["pending"] == 1
    env.owner._enabled = True
    env.queue.restore()
    assert len(env.queue.claim_next_batch()[0]) == 1


def test_worker_wakes_for_new_work_while_future_retry_remains_waiting(queue_env, sup_modules):
    env = queue_env
    waiting = queued_task(env)
    env.queue.finish_task(waiting["id"], NO_SUBTITLE)
    service_cls = sup_modules.load("auto_transfer.auto_transfer").AutoTransferService
    service = service_cls(env.owner, logger=Mock(), threading_module=threading, time_module=env.clock, http_exception=RuntimeError)
    processed = threading.Event()
    seen = []

    def process(batch):
        seen.extend(task["entry"]["id"] for task in batch)
        for task in batch:
            service._queue.finish_task(task["id"], {"status": "written"})
        processed.set()

    env.owner._claim_next_auto_transfer_batch = service.claim_next_auto_transfer_batch
    env.owner._process_transfer_auto_task_batch = process
    service.ensure_transfer_auto_worker()
    worker = env.owner._auto_transfer_worker
    try:
        service.enqueue_transfer_auto_entries([entry("fresh")])
        assert processed.wait(2), "future retry must not make fresh arrivals wait"
        assert seen == ["fresh"]
        assert waiting["status"] == "retry_wait"
    finally:
        service.stop()
        worker.join(2)
    assert not worker.is_alive()


def test_config_defaults_validation_and_roundtrip(sup_modules):
    schema = sup_modules.load("config.config_schema")
    runtime = sup_modules.load("config.config_runtime")
    normalized = schema.normalize_plugin_config({})
    assert normalized["auto_transfer_retry_enabled"] is False
    assert normalized["auto_transfer_retry_interval_hours"] == 24
    assert normalized["auto_transfer_retry_max_attempts"] == 3
    normalized = schema.normalize_plugin_config({
        "auto_transfer_retry_enabled": True,
        "auto_transfer_retry_interval_hours": "48",
        "auto_transfer_retry_max_attempts": "5",
    })
    owner = types.SimpleNamespace()
    runtime.apply_runtime_config(owner, normalized)
    saved = runtime.build_save_config_payload(owner)
    assert saved["auto_transfer_retry_enabled"] is True
    assert saved["auto_transfer_retry_interval_hours"] == 48
    assert saved["auto_transfer_retry_max_attempts"] == 5
    for invalid in (0, -1, "x", None, 1.5, True, 721):
        with pytest.raises(ValueError):
            schema.normalize_plugin_config({"auto_transfer_retry_interval_hours": invalid})


@pytest.fixture
def processor_env(sup_modules, tmp_path):
    module = sup_modules.load("auto_transfer.auto_transfer_processor")
    owner = types.SimpleNamespace(
        _auto_subtitle_language_priority=["chi", "eng"], _auto_subtitle_language_strict=False,
        _auto_search_min_score=20, _safe_int=lambda value, default=0: int(value or default),
        _normalize_text=lambda value: str(value), _hash_text=lambda value: hashlib.sha256(value.encode()).hexdigest(),
        _auto_transfer_subtitle_strategy="online_source_only", _normalize_auto_transfer_subtitle_strategy=lambda value: value,
        _auto_skip_chinese_media_on_transfer=True,
        services=types.SimpleNamespace(upload_session=lambda: types.SimpleNamespace(get_session_root=lambda: tmp_path)),
    )
    online = Mock()
    online.search.return_value = {"results": []}
    collaborators = module.AutoTransferProcessorCollaborators(
        target_from_entry=lambda entry: {"id": entry["id"], "label": "Movie"},
        auto_target_has_chinese_subtitle=Mock(return_value=False),
        chinese_transfer_media_evidence=Mock(return_value=(False, "en")),
        media_for_transfer_entry=Mock(), search_providers=lambda: ["assrt"],
        search_keywords_for_entry=lambda entry, target: ["Movie"],
        check_online_rate_limit=Mock(), wait_online_rate_limit=Mock(), online_service=lambda: online,
        online_download_name=lambda name, content, result: name,
        extract_subtitle_files=Mock(return_value=[]), write_prepared_uploads_for_entries=Mock(),
        submit_autosub_for_entries=Mock(), call_search_write_subtitle=Mock(return_value=NO_SUBTITLE),
        submit_ai_for_entry=Mock(return_value={"status": "failed", "reason": "AI unavailable"}),
    )
    processor = module.AutoTransferProcessor(owner, logger=Mock(), http_exception=RuntimeError, collaborators=collaborators)
    return types.SimpleNamespace(processor=processor, owner=owner, online=online, collaborators=collaborators)


def test_empty_search_and_download_error_are_failed_not_skipped(processor_env):
    env = processor_env
    result = env.processor.search_write_subtitle(entry())
    assert result["status"] == "failed"
    assert result["reason_code"] == "no_subtitle"
    env.online.search.return_value = {"results": [{
        "provider": "assrt", "result_id": "one", "score": 90, "title": "Movie", "language_category": "chinese",
    }]}
    env.online.download.side_effect = OSError("network timeout")
    result = env.processor.search_write_subtitle(entry())
    assert result["status"] == "failed"
    assert result["reason_code"] == "download_failed"
    assert "network timeout" in result["reason"]


def test_provider_error_is_not_reported_as_empty_search(processor_env):
    env = processor_env
    env.online.search.return_value = {"results": [], "messages": [{
        "provider": "assrt", "level": "warning", "message": "请求超时",
    }]}
    result = env.processor.search_write_subtitle(entry())
    assert result["reason_code"] == "search_failed"
    assert "请求超时" in result["reason"]


def test_downloaded_package_without_language_match_schedules_retry(workflow, queue_env, tmp_path):
    target = entry_for(tmp_path)
    serve_zip(workflow, subtitle_zip(languages=("chi.jp", "chi")))
    queue_env.queue.enqueue_entries([target])
    task = next(iter(queue_env.owner._auto_transfer_tasks.values()))
    result = workflow.processor.process_entry(target)
    assert result["reason_code"] == "no_subtitle"
    assert workflow.online.download.called
    queue_env.queue.finish_task(task["id"], result)
    assert task["status"] == "retry_wait"
    assert list(tmp_path.glob("*.srt")) == []


def test_season_package_failure_falls_through_to_single_episode_retry(workflow, queue_env, tmp_path):
    target = entry_for(tmp_path)
    serve_zip(workflow, subtitle_zip(languages=("chi.jp", "chi")))
    queue_env.queue.enqueue_entries([target])
    task = next(iter(queue_env.owner._auto_transfer_tasks.values()))
    results = workflow.season.process_group([target], task_ids=[task["id"]])
    result = results[target["id"]]
    assert result["reason_code"] == "no_subtitle"
    scopes = {call.kwargs.get("scope") for call in workflow.online.search.call_args_list}
    assert scopes == {"auto", "season"}
    queue_env.queue.finish_task(task["id"], result)
    assert task["status"] == "retry_wait"


@pytest.mark.parametrize("existing_subtitle", [True, False])
def test_genuine_skips_never_search_or_submit_ai(processor_env, existing_subtitle):
    env = processor_env
    env.collaborators.auto_target_has_chinese_subtitle.return_value = existing_subtitle
    env.collaborators.chinese_transfer_media_evidence.return_value = (not existing_subtitle, "zh")
    assert env.processor.process_entry(entry())["status"] == "skipped"
    env.collaborators.call_search_write_subtitle.assert_not_called()
    env.collaborators.submit_ai_for_entry.assert_not_called()


def test_failed_ai_fallback_preserves_online_retry_reason_but_submission_ends_it(processor_env):
    env = processor_env
    env.owner._auto_transfer_subtitle_strategy = "online_then_ai_source"
    result = env.processor.process_entry(entry())
    assert result["reason_code"] == "no_subtitle"
    env.collaborators.submit_ai_for_entry.return_value = {"status": "ai_submitted"}
    result = env.processor.process_entry(entry())
    assert result["status"] == "ai_submitted"
    assert "reason_code" not in result


@pytest.mark.parametrize("invalid", [False, True])
def test_stop_before_restore_or_after_rejected_restore_never_overwrites_saved_tasks(queue_env, invalid):
    env = queue_env
    queued_task(env)
    if invalid:
        env.storage["auto_transfer_queue"]["version"] = 99
    before = copy.deepcopy(env.storage)
    owner, queue = env.make()
    if invalid:
        with pytest.raises(ValueError):
            queue.restore()
    queue.stop()
    assert env.storage == before
    if not invalid:
        queue.restore()
        assert len(owner._auto_transfer_tasks) == 1


def make_worker_service(env, modules):
    cls = modules.load("auto_transfer.auto_transfer").AutoTransferService
    service = cls(env.owner, logger=Mock(), threading_module=threading,
                  time_module=env.clock, http_exception=RuntimeError)
    env.owner._claim_next_auto_transfer_batch = service.claim_next_auto_transfer_batch
    return service


def test_cancel_pending_during_worker_batch_does_not_interrupt_or_start_next_task(queue_env, sup_modules):
    env = queue_env
    assert env.queue.enqueue_entries([entry("first"), entry("second")]) == (2, 0)
    service = make_worker_service(env, sup_modules)
    entered, release = threading.Event(), threading.Event()
    processed = []

    def process(batch):
        processed.extend(task["entry"]["id"] for task in batch)
        entered.set()
        assert release.wait(3)
        service._queue.finish_tasks({task["id"]: {"status": "written"} for task in batch})

    env.owner._process_transfer_auto_task_batch = process
    service.ensure_transfer_auto_worker()
    worker = env.owner._auto_transfer_worker
    try:
        assert entered.wait(2)
        assert service.cancel_pending_auto_transfer_tasks() == 1
        assert service.auto_transfer_queue_summary()["in_progress"] == 1
    finally:
        release.set()
        worker.join(2)
    assert not worker.is_alive()
    assert processed == ["first"]
    assert service.auto_transfer_queue_summary()["completed"] == 1


def test_replacement_waits_for_blocked_old_worker_and_preserves_fresh_tasks(queue_env, sup_modules):
    env = queue_env
    task = queued_task(env)
    service = make_worker_service(env, sup_modules)
    entered, release, stopping, stopped = (threading.Event() for _ in range(4))

    def process(batch):
        entered.set()
        assert release.wait(3)
        service._queue.finish_tasks({item["id"]: {"status": "written"} for item in batch})

    env.owner._process_transfer_auto_task_batch = process
    service.ensure_transfer_auto_worker()
    worker = env.owner._auto_transfer_worker
    assert entered.wait(1)

    def stop():
        stopping.set()
        service.stop()
        stopped.set()

    stopper = threading.Thread(target=stop)
    stopper.start()
    assert stopping.wait(1)
    try:
        assert not stopped.wait(0.05), "stop must wait until the old worker has committed its result"
        assert worker.is_alive()
    finally:
        release.set()
        stopper.join(2)
    assert stopped.is_set()
    assert not worker.is_alive()
    owner, queue = env.make()
    queue.restore()
    assert owner._auto_transfer_tasks[task["id"]]["status"] == "completed"
    assert queue.claim_next_batch() == ([], -1)
    queue.enqueue_entries([entry("fresh")])
    assert {item["entry"]["id"] for item in env.storage["auto_transfer_queue"]["tasks"]} == {"movie", "fresh"}


@pytest.mark.parametrize("waiting_retry", [False, True])
def test_claim_save_failure_rolls_back_status_deadline_and_budget(queue_env, sup_modules, waiting_retry):
    env = queue_env
    task = queued_task(env)
    if waiting_retry:
        env.queue.finish_task(task["id"], NO_SUBTITLE)
        env.clock.now = task["next_run_ts"]
    before = copy.deepcopy(task)
    save = env.owner.save_data
    env.owner.save_data = Mock(side_effect=OSError("temporary storage failure"))
    error = sup_modules.load("auto_transfer.auto_transfer_queue").AutoTransferPersistenceError
    with pytest.raises(error, match="temporary storage failure"):
        env.queue.claim_next_batch()
    assert task == before
    assert "temporary storage failure" in env.queue.summary()["persistence_error"]
    env.owner.save_data = save
    assert env.queue.claim_next_batch()[0][0]["id"] == task["id"]
    assert not env.queue.summary()["persistence_error"]


def test_worker_recovers_after_one_claim_save_failure_without_losing_work(queue_env, sup_modules):
    env = queue_env
    queued_task(env)
    service = make_worker_service(env, sup_modules)
    save = env.owner.save_data
    failed, processed = threading.Event(), threading.Event()
    calls = []

    def flaky_save(key, value):
        if not failed.is_set():
            failed.set()
            raise OSError("one-shot save failure")
        save(key, value)

    def process(batch):
        calls.extend(task["id"] for task in batch)
        service._queue.finish_tasks({task["id"]: {"status": "written"} for task in batch})
        processed.set()

    env.owner.save_data = flaky_save
    env.owner._process_transfer_auto_task_batch = process
    service.ensure_transfer_auto_worker()
    try:
        assert processed.wait(3)
        assert len(calls) == 1
        assert env.queue.summary()["completed"] == 1
        service._logger.error.assert_called()
    finally:
        service.stop()


@pytest.mark.parametrize("status", ["ai_submitted", "skipped", "written"])
def test_online_terminal_result_never_submits_second_ai_task(processor_env, status):
    env = processor_env
    env.owner._auto_transfer_subtitle_strategy = "online_then_ai_source"
    online_result = {"status": status, "reason": "already handled", "reason_code": "ai_skipped" if status == "skipped" else ""}
    env.collaborators.call_search_write_subtitle.return_value = online_result
    result = env.processor.process_entry(entry())
    assert result["status"] == status
    env.collaborators.submit_ai_for_entry.assert_not_called()


def test_explicit_ai_skip_stops_candidate_loop(processor_env):
    env = processor_env
    env.online.search.return_value = {"results": [
        {"provider": "assrt", "result_id": str(index), "score": 90-index,
         "title": "Movie", "language_category": "chinese"} for index in range(2)
    ]}
    env.online.download.return_value = [{"source_name": "movie.srt", "content": b"subtitle", "result": {}}]
    env.collaborators.extract_subtitle_files.return_value = [{"source_name": "movie.srt"}]
    env.collaborators.write_prepared_uploads_for_entries.return_value = {
        "status": "skipped", "reason_code": "ai_skipped", "reason": "AI 已有任务",
    }
    result = env.processor.search_write_subtitle(entry())
    assert result["status"] == "skipped"
    assert result["reason_code"] == "ai_skipped"
    env.online.download.assert_called_once()


def test_entire_executed_batch_retains_results_when_first_save_fails(queue_env, sup_modules):
    env = queue_env
    first = queued_task(env, name="ep1", media_type="tv", media_key="show", season=1)
    second = queued_task(env, name="ep2", media_type="tv", media_key="show", season=1)
    env.clock.now += 3
    batch, _ = env.queue.claim_next_batch()
    service = make_worker_service(env, sup_modules)
    service._auto_task_result_key = lambda item: item["id"]
    service.auto_process_transfer_group = Mock(return_value={
        "ep1": {"status": "ai_submitted"}, "ep2": {"status": "written"},
    })
    save = env.owner.save_data
    env.owner.save_data = Mock(side_effect=OSError("batch save failed"))
    error = sup_modules.load("auto_transfer.auto_transfer_queue").AutoTransferPersistenceError
    with pytest.raises(error):
        service.process_transfer_auto_task_batch(batch)
    env.owner.save_data.assert_called_once()
    assert first["status"] == second["status"] == "completed"
    env.owner.save_data = save
    env.queue.flush_pending()
    assert all(task["status"] == "completed" for task in env.storage["auto_transfer_queue"]["tasks"])
    service.auto_process_transfer_group.assert_called_once()
    assert env.queue.claim_next_batch() == ([], -1)


def test_failed_batch_persistence_recovers_all_results_without_rerunning(queue_env, sup_modules):
    env = queue_env
    queued_task(env, name="ep1", media_type="tv", media_key="show", season=1)
    queued_task(env, name="ep2", media_type="tv", media_key="show", season=1)
    env.clock.now += 3
    service = make_worker_service(env, sup_modules)
    save = env.owner.save_data
    attempts = []

    def flaky_save(key, value):
        if all(task["status"] == "failed" for task in value["tasks"]) and not attempts:
            attempts.append(True)
            raise OSError("batch failure save unavailable once")
        save(key, value)

    env.owner.save_data = flaky_save
    env.owner._process_transfer_auto_task_batch = Mock(side_effect=RuntimeError("batch error"))
    service.auto_transfer_queue_loop()
    assert env.queue.summary()["failed"] == 2
    assert all(task["status"] == "failed" for task in env.storage["auto_transfer_queue"]["tasks"])
    env.owner._process_transfer_auto_task_batch.assert_called_once()

from __future__ import annotations

from collections import OrderedDict
import math
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from .auto_transfer_models import (
    AUTO_TRANSFER_ACTIVE_STATUSES,
    AUTO_TRANSFER_HISTORY_STATUSES,
    AUTO_TRANSFER_PUBLIC_STATUSES,
    AUTO_TRANSFER_RETRY_REASONS,
    AUTO_TRANSFER_WAITING_STATUSES,
    build_auto_transfer_task,
    is_auto_transfer_task_active,
    public_auto_transfer_task,
)


QUEUE_VERSION = 2
EMBY_WAIT_SECONDS = 300


class AutoTransferPersistenceError(RuntimeError):
    """The queue snapshot could not be committed to the plugin data store."""


class AutoTransferQueue:
    def __init__(
        self,
        owner: Any,
        *,
        time_module: Any,
        ensure_worker: Optional[Callable[[], None]] = None,
        rate_status: Optional[Callable[[], Dict[str, Any]]] = None,
    ) -> None:
        self._owner = owner
        self._time = time_module
        self._ensure_worker = ensure_worker
        self._rate_status = rate_status or (lambda: {})
        with owner._transfer_auto_lock:
            if getattr(owner, "_auto_transfer_wakeup", None) is None:
                owner._auto_transfer_wakeup = threading.Event()

    def _persist_locked(self) -> None:
        owner = self._owner
        owner._auto_transfer_persistence_pending = True
        try:
            owner.save_data("auto_transfer_queue", {
                "version": QUEUE_VERSION,
                "tasks": list(owner._auto_transfer_tasks.values()),
            })
        except Exception as exc:
            owner._auto_transfer_persistence_error = f"自动入库队列保存失败：{exc}"
            raise AutoTransferPersistenceError(owner._auto_transfer_persistence_error) from exc
        owner._auto_transfer_persistence_pending = False
        owner._auto_transfer_persistence_error = ""
        owner._auto_transfer_queue_loaded = True

    def flush_pending(self) -> None:
        with self._owner._transfer_auto_lock:
            if getattr(self._owner, "_auto_transfer_persistence_pending", False):
                self._persist_locked()

    def restore(self) -> None:
        owner = self._owner
        with owner._transfer_auto_lock:
            was_loaded = getattr(owner, "_auto_transfer_queue_loaded", False)
            previous_tasks = owner._auto_transfer_tasks
            if not was_loaded:
                payload = owner.get_data("auto_transfer_queue")
                tasks = OrderedDict()
                if payload is not None:
                    if (
                        not isinstance(payload, dict)
                        or payload.get("version") not in (1, QUEUE_VERSION)
                        or not isinstance(payload.get("tasks"), list)
                    ):
                        raise ValueError("自动入库队列存储格式无效")
                    active_keys = set()
                    for raw in payload["tasks"]:
                        task = self._restore_task(raw)
                        if task["id"] in tasks:
                            raise ValueError("自动入库队列存在重复任务 ID")
                        if task["status"] in AUTO_TRANSFER_ACTIVE_STATUSES:
                            if task["entry_key"] in active_keys:
                                raise ValueError("自动入库队列存在重复活动目标")
                            active_keys.add(task["entry_key"])
                        tasks[task["id"]] = task
                    if payload["version"] == 1:
                        self._migrate_video_keys(tasks)
                owner._auto_transfer_tasks = tasks
            for task in owner._auto_transfer_tasks.values():
                if task["status"] == "retry_wait" and not owner._auto_transfer_retry_enabled:
                    task.update(status="failed", active=False, next_run_ts=0,
                                message=f"{task.get('result', {}).get('reason', '处理未成功')}；自动重试已关闭")
                elif task["status"] == "retry_wait" and task["auto_retry_count"] >= owner._auto_transfer_retry_max_attempts:
                    task.update(status="failed", active=False, next_run_ts=0,
                                auto_retry_exhausted=True, message="自动重试次数已用尽")
            owner._auto_transfer_stopping = not owner._enabled
            self.trim_locked()
            try:
                self._persist_locked()
            except AutoTransferPersistenceError:
                if not was_loaded:
                    owner._auto_transfer_tasks = previous_tasks
                    owner._auto_transfer_persistence_pending = False
                owner._auto_transfer_stopping = True
                raise

    def _migrate_video_keys(self, tasks: OrderedDict) -> None:
        # V1 keys included the parent directory timestamp. Only re-key once so a
        # replacement at the same path after migration keeps its own identity.
        active = {}
        for task in tasks.values():
            if not task["active"]:
                if task["status"] != "failed" or not (
                    task["auto_retry_count"] >= self._owner._auto_transfer_retry_max_attempts
                    or str(task.get("message", "")).endswith("自动重试次数已用尽")
                ):
                    continue
                task["auto_retry_exhausted"] = True
            key = self.entry_key(task["entry"])
            if task["group_key"] == task["entry_key"]:
                task["group_key"] = key
            task["entry_key"] = key
            if not task["active"]:
                continue
            previous = active.get(key)
            if previous:
                # Two distinct V1 keys can now identify the same video.
                keep, duplicate = sorted((previous, task), key=lambda item: (
                    item["auto_retry_count"], item["status"] == "retry_wait", -item["created_ts"],
                ), reverse=True)
                duplicate.update(status="skipped", active=False, next_run_ts=0, message="已合并重复入库任务")
                active[key] = keep
            else:
                active[key] = task

    def _restore_task(self, raw: Any) -> Dict[str, Any]:
        if not isinstance(raw, dict) or not isinstance(raw.get("entry"), dict):
            raise ValueError("自动入库队列任务内容无效")
        task = self._owner._json_clone(raw)
        for field in ("id", "entry_key", "group_key"):
            if not isinstance(task.get(field), str) or not task[field]:
                raise ValueError(f"自动入库队列任务 {field} 无效")
        if task.get("status") not in AUTO_TRANSFER_PUBLIC_STATUSES or not isinstance(task.get("result", {}), dict):
            raise ValueError("自动入库队列任务状态无效")
        for field in ("created_ts", "updated_ts", "next_run_ts"):
            value = task.get(field, 0)
            if not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
                raise ValueError(f"自动入库队列任务 {field} 无效")
            task[field] = value
        for field in ("auto_retry_count", "retry_count"):
            count = task.get(field, 0)
            if type(count) is not int or count < 0:
                raise ValueError("自动入库队列任务重试次数无效")
        task.setdefault("auto_retry_count", 0)
        for field in ("emby_waited", "auto_retry_exhausted"):
            if not isinstance(task.get(field, False), bool):
                raise ValueError(f"自动入库队列任务 {field} 无效")
        if task["status"] == "in_progress":
            task.update(status="pending", next_run_ts=0, message="等待恢复中断的自动入库任务")
        task["active"] = task["status"] in AUTO_TRANSFER_ACTIVE_STATUSES
        return task

    def stop(self) -> None:
        owner = self._owner
        with owner._transfer_auto_lock:
            owner._auto_transfer_stopping = True
            owner._auto_transfer_wakeup.set()
            worker = owner._auto_transfer_worker
        # The host may construct a new plugin immediately after stop returns.
        # Wait outside the task lock so the old worker can commit its result first.
        if worker is threading.current_thread():
            raise RuntimeError("自动入库工作线程不能自行停止服务")
        if worker:
            worker.join()
        with owner._transfer_auto_lock:
            if owner._auto_transfer_worker is worker:
                owner._auto_transfer_worker = None
            if getattr(owner, "_auto_transfer_queue_loaded", False) and getattr(owner, "_auto_transfer_persistence_pending", False):
                self._persist_locked()

    def transfer_key(self, entry: Dict[str, Any]) -> str:
        owner = self._owner
        path = owner._normalize_text(entry.get("path") or entry.get("relative_path"))
        if path:
            normalized_path = path.lower().replace("\\", "/")
            storage = owner._normalize_text(entry.get("storage")) or "local"
            size, mtime = entry.get("size"), entry.get("mtime_ns", entry.get("mtime"))
            trusted = getattr(owner, "_trust_transfer_history_paths", False) and (
                entry.get("origin") or "transfer_history"
            ) == "transfer_history"
            if storage == "local" and not trusted:
                try:
                    stat = Path(path).stat()
                except OSError:
                    # During recovery an unavailable mount must not strand the rest of the queue.
                    stat = None
                if stat is not None:
                    size, mtime = stat.st_size, stat.st_mtime_ns
            return owner._hash_text(f"{storage}|{normalized_path}|{size}|{mtime}")
        return owner._normalize_text(entry.get("id") or entry.get("target_label") or entry.get("filename"))

    def claim_entries(self, entries: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], int]:
        keyed = [(self.transfer_key(entry), entry) for entry in entries]
        with self._owner._transfer_auto_lock:
            claimed = self._claim_locked(keyed, self._time.time())
        return [entry for _, entry in claimed], len(entries) - len(claimed)

    def _claim_locked(
        self, keyed: List[Tuple[str, Dict[str, Any]]], now: float,
    ) -> List[Tuple[str, Dict[str, Any]]]:
        owner = self._owner
        owner._transfer_auto_recent = {
            key: ts
            for key, ts in (owner._transfer_auto_recent or {}).items()
            if now - ts < owner._transfer_auto_dedupe_seconds
        }
        blocked = {
            task["entry_key"]
            for task in owner._auto_transfer_tasks.values()
            if task["status"] in AUTO_TRANSFER_ACTIVE_STATUSES or task.get("auto_retry_exhausted")
        }
        claimed = []
        for key, entry in keyed:
            if key:
                if key in blocked or key in owner._transfer_auto_recent:
                    continue
                owner._transfer_auto_recent[key] = now
            claimed.append((key, entry))
        return claimed

    def entry_key(self, entry: Dict[str, Any]) -> str:
        owner = self._owner
        return self.transfer_key(entry) or owner._hash_text(
            f"{entry.get('id')}|{entry.get('target_label')}|{entry.get('filename')}"
        )

    def group_key(self, entry: Dict[str, Any], entry_key: str = "") -> str:
        owner = self._owner
        if owner._normalize_text(entry.get("media_type")) != "tv":
            return entry_key or self.entry_key(entry)
        media_key = owner._normalize_text(entry.get("media_key") or entry.get("tmdb_id") or entry.get("title"))
        season = owner._safe_int(entry.get("season"), 0)
        if not media_key or not season:
            return entry_key or self.entry_key(entry)
        return f"tv|{media_key}|s{season:02d}"

    def trim_locked(self) -> None:
        owner = self._owner
        tasks = owner._auto_transfer_tasks or OrderedDict()
        while len(tasks) > owner._auto_transfer_queue_history_limit:
            removable = next(
                (
                    key
                    for key, task in tasks.items()
                    if task.get("status") in AUTO_TRANSFER_HISTORY_STATUSES
                ),
                None,
            )
            if not removable:
                break
            tasks.pop(removable, None)

    def enqueue_entries(self, entries: List[Dict[str, Any]]) -> Tuple[int, int]:
        owner = self._owner
        valid_entries = owner.services.local_media_catalog().filter_existing_local_entries(entries)
        if getattr(owner, "_auto_transfer_stopping", False):
            return 0, len(entries or [])
        keyed = [(self.entry_key(entry), entry) for entry in valid_entries]
        with owner._transfer_auto_lock:
            if owner._auto_transfer_stopping:
                return 0, len(entries or [])
            now = self._time.time()
            claimed = self._claim_locked(keyed, now)
            if not claimed:
                return 0, len(entries or [])
            for entry_key, entry in claimed:
                task_id = owner._hash_text(f"auto-transfer|{entry_key}|{now}")[:16]
                owner._auto_transfer_tasks[task_id] = build_auto_transfer_task(
                    task_id=task_id,
                    entry_key=entry_key,
                    group_key=self.group_key(entry, entry_key),
                    entry=entry,
                    now=now,
                    safe_int=owner._safe_int,
                )
            self.trim_locked()
            self._persist_locked()
        if self._ensure_worker:
            self._ensure_worker()
        return len(claimed), len(entries or []) - len(claimed)

    def update_task(self, task_id: str, **updates: Any) -> None:
        owner = self._owner
        with owner._transfer_auto_lock:
            task = (owner._auto_transfer_tasks or OrderedDict()).get(task_id)
            if not task:
                return
            task.update(updates)
            task["updated_ts"] = self._time.time()
            if task.get("status") not in AUTO_TRANSFER_ACTIVE_STATUSES:
                task["active"] = False
                task["next_run_ts"] = 0
            owner._auto_transfer_tasks.move_to_end(task_id)
            self.trim_locked()
            self._persist_locked()

    @staticmethod
    def _first_emby_check(task: Dict[str, Any]) -> bool:
        return (
            task.get("status") in {"pending", "in_progress"}
            and not task.get("emby_waited")
            and task.get("auto_retry_count", 0) == 0
            and task.get("retry_count", 0) == 0
        )

    def can_wait_for_emby(self, task: Dict[str, Any]) -> bool:
        return self._first_emby_check(task) and self._time.time() < task["created_ts"] + EMBY_WAIT_SECONDS

    def finish_task(self, task_id: str, result: Dict[str, Any]) -> None:
        self.finish_tasks({task_id: result})

    def finish_tasks(self, results: Dict[str, Dict[str, Any]]) -> None:
        with self._owner._transfer_auto_lock:
            for task_id, result in results.items():
                self._set_result_locked(task_id, result)
            self.trim_locked()
            self._persist_locked()

    def _set_result_locked(self, task_id: str, result: Dict[str, Any]) -> None:
        owner = self._owner
        task = owner._auto_transfer_tasks.get(task_id)
        if not task:
            return
        status = result.get("status")
        if status == "wait_emby" and task["status"] == "pending" and task.get("emby_waited"):
            return
        if status == "wait_emby" and self._first_emby_check(task):
            # A batch can finish after the deadline. A past timestamp is due immediately.
            task.update(status="pending", active=True, emby_waited=True, result=result,
                        message=result.get("reason") or "等待 Emby 入库", updated_ts=self._time.time(),
                        next_run_ts=task["created_ts"] + EMBY_WAIT_SECONDS)
            owner._auto_transfer_tasks.move_to_end(task_id)
            return
        if status in {"written", "ai_submitted"}:
            status = "completed"
        if status not in AUTO_TRANSFER_HISTORY_STATUSES:
            result = {"status": "failed", "reason": f"自动入库返回未知状态：{status}"}
            status = "failed"
        now = self._time.time()
        message = result.get("reason") or {"completed": "处理完成", "skipped": "已跳过", "failed": "处理失败"}[status]
        task.update(status=status, active=False, result=result, message=message, updated_ts=now, next_run_ts=0)
        exhausted = task["auto_retry_count"] >= owner._auto_transfer_retry_max_attempts
        if status == "failed" and exhausted:
            task["auto_retry_exhausted"] = True
        if status == "failed" and result.get("reason_code") in AUTO_TRANSFER_RETRY_REASONS and owner._auto_transfer_retry_enabled:
            if not exhausted:
                task.update(status="retry_wait", active=True,
                            next_run_ts=now + owner._auto_transfer_retry_interval_hours * 3600,
                            message=f"{message}；等待自动重试")
            else:
                task["message"] = f"{message}；自动重试次数已用尽"
        owner._auto_transfer_tasks.move_to_end(task_id)

    def retry_task(self, task_id: str, *, force_low_confidence: bool = False) -> bool:
        owner = self._owner
        with owner._transfer_auto_lock:
            task = (owner._auto_transfer_tasks or OrderedDict()).get(task_id)
            if owner._auto_transfer_stopping or not task or task.get("status") not in {"failed", "skipped", "retry_wait"}:
                return False
            if force_low_confidence and not (
                task.get("status") == "failed" and "低可信" in str(task.get("message") or "")
            ):
                return False
            entry = owner._json_clone(task.get("entry") or {})
            if not entry:
                return False
            entry_key = self.entry_key(entry)
            if any(other.get("entry_key") == entry_key and other.get("status") in AUTO_TRANSFER_ACTIVE_STATUSES
                   for other_id, other in owner._auto_transfer_tasks.items() if other_id != task_id):
                return False
            if entry_key != task["entry_key"]:
                task.pop("auto_retry_exhausted", None)
            if force_low_confidence:
                entry["_force_timeline_write"] = True
            else:
                entry.pop("_force_timeline_write", None)
            now = self._time.time()
            task.update(
                {
                    "entry": entry,
                    "entry_key": entry_key,
                    "group_key": entry_key if force_low_confidence else self.group_key(entry, entry_key),
                    "status": "pending",
                    "active": True,
                    "message": "等待重新处理自动入库字幕",
                    "result": {},
                    "updated_ts": now,
                    "next_run_ts": 0,
                    "retry_count": int(task.get("retry_count") or 0) + 1,
                }
            )
            owner._auto_transfer_tasks.move_to_end(task_id)
            self._persist_locked()
        if self._ensure_worker:
            self._ensure_worker()
        return True

    def _remove_locked(self, statuses: Set[str]) -> List[Dict[str, Any]]:
        owner = self._owner
        original = owner._auto_transfer_tasks
        removed = [task for task in original.values() if task["status"] in statuses]
        if not removed:
            return []
        # Keep the original queue intact until the new snapshot is durable.
        owner._auto_transfer_tasks = original.copy()
        for task in removed:
            del owner._auto_transfer_tasks[task["id"]]
        try:
            self._persist_locked()
        except AutoTransferPersistenceError:
            owner._auto_transfer_tasks = original
            raise
        return removed

    def cancel_pending(self) -> int:
        owner = self._owner
        with owner._transfer_auto_lock:
            removed = self._remove_locked(AUTO_TRANSFER_WAITING_STATUSES)
            for task in removed:
                owner._transfer_auto_recent.pop(task["entry_key"], None)
            if removed:
                owner._auto_transfer_wakeup.set()
            return len(removed)

    def clear_history(self) -> int:
        with self._owner._transfer_auto_lock:
            return len(self._remove_locked(AUTO_TRANSFER_HISTORY_STATUSES))

    def claim_next_batch(self) -> Tuple[List[Dict[str, Any]], float]:
        owner = self._owner
        with owner._transfer_auto_lock:
            if getattr(owner, "_auto_transfer_stopping", False):
                owner._auto_transfer_worker = None
                return [], -1
            pending = [
                task
                for task in (owner._auto_transfer_tasks or OrderedDict()).values()
                if task.get("status") in AUTO_TRANSFER_WAITING_STATUSES
            ]
            if not pending:
                owner._auto_transfer_worker = None
                return [], -1
            now = self._time.time()
            due = [task for task in pending if float(task.get("next_run_ts") or 0) <= now]
            if not due:
                return [], min(60.0, min(float(task["next_run_ts"]) for task in pending) - now)
            first = due[0]
            group_key = owner._normalize_text(first.get("group_key"))
            group = [task for task in due if owner._normalize_text(task.get("group_key")) == group_key]
            is_tv_group = owner._normalize_text(first.get("media_type")) == "tv"
            if is_tv_group:
                newest = max(float(task.get("created_ts") or 0) for task in group)
                wait_seconds = owner._auto_transfer_queue_debounce_seconds - (self._time.time() - newest)
                resumed = [task for task in group if task.get("emby_waited")]
                if wait_seconds > 0 and resumed:
                    # A new episode must not extend another episode's Emby deadline.
                    group = resumed
                elif wait_seconds > 0:
                    for task in group:
                        if task["status"] == "pending":
                            task["next_run_ts"] = now + wait_seconds
                            task["message"] = "等待同季入库事件聚合"
                    return [], min(wait_seconds, 1.0)
                batch = group
            else:
                batch = [first]
            now = self._time.time()
            previous = [owner._json_clone(task) for task in batch]
            for task in batch:
                if task["status"] == "retry_wait":
                    task["auto_retry_count"] = task.get("auto_retry_count", 0) + 1
                task["status"] = "in_progress"
                task["active"] = True
                task["message"] = "入库自动字幕处理中"
                task["updated_ts"] = now
                task["next_run_ts"] = 0
            try:
                self._persist_locked()
            except AutoTransferPersistenceError:
                # Nothing was handed to the processor; preserve the retry budget and
                # deadline so a storage outage cannot strand a task in progress.
                for task, original in zip(batch, previous):
                    task.clear()
                    task.update(original)
                raise
            return [owner._json_clone(task) for task in batch], 0

    def summary(self) -> Dict[str, Any]:
        owner = self._owner
        with owner._transfer_auto_lock:
            tasks = list((owner._auto_transfer_tasks or OrderedDict()).values())
            worker_alive = bool(owner._auto_transfer_worker and owner._auto_transfer_worker.is_alive())
        summary = {
            "pending": 0,
            "retry_wait": 0,
            "in_progress": 0,
            "completed": 0,
            "skipped": 0,
            "failed": 0,
            "active": 0,
            "total": len(tasks),
            "worker_alive": worker_alive,
            "persistence_error": getattr(owner, "_auto_transfer_persistence_error", ""),
        }
        for task in tasks:
            status = task.get("status")
            if status in AUTO_TRANSFER_PUBLIC_STATUSES:
                summary[status] += 1
            if is_auto_transfer_task_active(task):
                summary["active"] += 1
        return summary

    def snapshot(self, limit: int = 100) -> Dict[str, Any]:
        owner = self._owner
        with owner._transfer_auto_lock:
            tasks = [owner._json_clone(task) for task in (owner._auto_transfer_tasks or OrderedDict()).values()]
        pending_position = 0
        public_tasks: List[Dict[str, Any]] = []
        for task in tasks[-limit:]:
            if task.get("status") == "pending":
                pending_position += 1
            public_tasks.append(
                public_auto_transfer_task(
                    task,
                    timestamp_iso=owner._timestamp_iso,
                    queue_position=pending_position,
                )
            )
        cache_items = []
        for item in list((owner._auto_season_package_cache or OrderedDict()).values())[-20:]:
            cache_items.append(
                {
                    "key": item.get("key"),
                    "title": item.get("title"),
                    "season": item.get("season"),
                    "subtitle_count": len(item.get("items") or []),
                    "updated_at": item.get("updated_at", ""),
                    "provider": item.get("provider", ""),
                    "source_title": item.get("source_title", ""),
                }
            )
        return {
            "summary": self.summary(),
            "tasks": public_tasks,
            "rate_limits": self._rate_status(),
            "season_package_cache": cache_items,
            "debounce_seconds": owner._auto_transfer_queue_debounce_seconds,
            "rate_limit_scope": "provider",
        }

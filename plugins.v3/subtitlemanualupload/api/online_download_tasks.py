from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from threading import Event, Lock
from time import monotonic
from typing import Callable
from uuid import uuid4


class OnlineDownloadCancelled(ValueError):
    pass


@dataclass
class _DownloadTask:
    kind: str = "download"
    cancelled: Event = field(default_factory=Event)
    status: str = "downloading"
    code: str = ""
    result: dict | None = None
    error: str = ""
    finished: float | None = None


class OnlineDownloadTasks:
    def __init__(self):
        self._lock = Lock()
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="subhd-preview")
        self._tasks: dict[str, _DownloadTask] = {}

    def start(self, download: Callable[[Callable[[str], None]], dict], *, kind="download", join=False) -> str:
        with self._lock:
            self._expire()
            for task_id, task in self._tasks.items():
                if task.finished is None:
                    if join and task.kind == kind and not task.cancelled.is_set():
                        return task_id
                    raise ValueError("已有一项 SubHD 任务在进行，请完成或停止后再试")
            task_id = uuid4().hex
            task = _DownloadTask(kind=kind)
            self._tasks[task_id] = task
            self._worker.submit(self._run, task, download)
            return task_id

    def active(self, kind: str) -> str | None:
        with self._lock:
            return next((
                key for key, task in self._tasks.items()
                if task.kind == kind and task.finished is None and not task.cancelled.is_set()
            ), None)

    def cancel_active(self):
        with self._lock:
            for task in self._tasks.values():
                if task.finished is None:
                    self._cancel(task)

    @staticmethod
    def _cancel(task: _DownloadTask):
        task.cancelled.set()
        task.status = "cancelled"
        task.code = ""

    def get(self, task_id: str, *, cancel: bool = False) -> dict:
        with self._lock:
            self._expire()
            task = self._tasks[task_id]
            if cancel and task.finished is None:
                self._cancel(task)
            return {"status": task.status, "code": task.code, "result": task.result, "error": task.error}

    def _expire(self):
        cutoff = monotonic() - 600
        self._tasks = {
            key: task for key, task in self._tasks.items()
            if task.finished is None or task.finished > cutoff
        }

    def _run(self, task: _DownloadTask, download: Callable):
        def progress(code: str):
            with self._lock:
                if task.cancelled.is_set():
                    raise OnlineDownloadCancelled("已停止等待 SubHD 下载")
                task.status = "wechat" if code else "downloading"
                task.code = code

        result = None
        error = ""
        try:
            progress("")
            result = download(progress)
        except Exception as exc:
            error = getattr(exc, "detail", None) or str(exc) or "SubHD 下载失败"
        finally:
            with self._lock:
                if error:
                    task.status = "cancelled" if task.cancelled.is_set() else "failed"
                    task.error = error
                elif not task.cancelled.is_set():
                    task.status = "complete"
                    task.result = result
                task.code = ""
                task.finished = monotonic()


online_download_tasks = OnlineDownloadTasks()

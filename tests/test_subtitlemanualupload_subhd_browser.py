import importlib
import sys
from concurrent.futures import Future
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from time import monotonic, sleep
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock

import pytest


@pytest.fixture
def subhd_modules(monkeypatch):
    root = Path(__file__).resolve().parents[1] / "plugins.v3" / "subtitlemanualupload"
    package = ModuleType("subhd_v3_testpkg")
    package.__path__ = [str(root)]
    for name, module in {
        package.__name__: package,
        "app.sdk.config": SimpleNamespace(settings=SimpleNamespace(PROXY=None, TZ="Asia/Shanghai")),
        "app.sdk.logging": SimpleNamespace(logger=Mock()),
        "app.schemas.types": SimpleNamespace(NotificationType=SimpleNamespace(Plugin="plugin")),
    }.items():
        monkeypatch.setitem(sys.modules, name, module)
    return (
        importlib.import_module(package.__name__ + ".online_subtitles.subhd_browser"),
        importlib.import_module(package.__name__ + ".api.online_download_tasks"),
    )


@pytest.fixture
def serve_subhd_pages():
    pages = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            content = pages.get(self.path, "").encode()
            self.send_response(200 if content else 404)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", pages
        finally:
            server.shutdown()
            thread.join()


def _wait_for_status(tasks, task_id, status):
    until = monotonic() + 4
    while monotonic() < until:
        result = tasks.get(task_id)
        if result["status"] == status:
            return result
        sleep(0.02)
    raise AssertionError(tasks.get(task_id))


def test_download_task_keeps_verification_and_resumes(subhd_modules):
    _, task_module = subhd_modules
    tasks = task_module.OnlineDownloadTasks()

    def download(progress):
        progress("001234")
        release.result(timeout=4)
        progress("")
        return {"filename": "episode.srt"}

    release = Future()
    task_id = tasks.start(download)
    try:
        assert _wait_for_status(tasks, task_id, "wechat")["code"] == "001234"
        with pytest.raises(ValueError, match="进行"):
            tasks.start(download)
        release.set_result(None)
        assert _wait_for_status(tasks, task_id, "complete")["result"] == {"filename": "episode.srt"}
        assert tasks.get(task_id)["code"] == ""
    finally:
        release.cancel()
        tasks._worker.shutdown()


def test_cancelled_task_discards_verification_and_preview(subhd_modules):
    _, task_module = subhd_modules
    tasks = task_module.OnlineDownloadTasks()
    release = Future()

    def download(progress):
        progress("001234")
        release.result(timeout=4)
        progress("")
        return {"filename": "episode.srt"}

    task_id = tasks.start(download)
    try:
        _wait_for_status(tasks, task_id, "wechat")
        assert tasks.get(task_id, cancel=True)["code"] == ""
        release.set_result(None)
    finally:
        release.cancel()
        tasks._worker.shutdown()
    assert tasks.get(task_id)["status"] == "cancelled"
    assert tasks.get(task_id)["result"] is None


@pytest.mark.parametrize("enabled", [False, True])
def test_expiry_check_respects_saved_reminder_switch(monkeypatch, subhd_modules, enabled):
    browser_module, _ = subhd_modules
    package_name = browser_module.__name__.split(".")[0]
    auth_module = importlib.import_module(package_name + ".api.subhd_auth")
    schema = importlib.import_module(package_name + ".config.config_schema")
    browser = SimpleNamespace(reminder_due=lambda: True)
    starts = []
    monkeypatch.setattr(auth_module, "_browser", lambda owner: browser)
    monkeypatch.setattr(auth_module, "_start", lambda *args, **kwargs: starts.append((args, kwargs)))
    assert schema.normalize_plugin_config({"subhd_expiry_reminder_enabled": True})["subhd_auto_renew_notification"] is False
    config = schema.normalize_plugin_config({"subhd_auto_renew_notification": enabled})
    owner = SimpleNamespace(_subhd_auto_renew_notification=config["subhd_auto_renew_notification"])

    auth_module.check_subhd_expiry(owner)

    assert starts == ([((owner, browser), {"reminder": True})] if enabled else [])


def test_renewal_reminds_once_per_day_in_the_last_72_hours(monkeypatch, tmp_path, subhd_modules):
    browser_module, _ = subhd_modules
    instant = datetime(2027, 1, 3, 11, tzinfo=UTC)

    class TestClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return instant.astimezone(tz)

    monkeypatch.setattr(browser_module, "datetime", TestClock)
    browser = browser_module.SubHDBrowser(tmp_path, "https://subhd.tv", False)
    expires_at = instant + timedelta(days=3, minutes=1)
    browser._save_state({**browser.state(), "expires_at": expires_at.isoformat()})
    assert not browser.reminder_due()
    instant += timedelta(minutes=1)
    assert browser.reminder_due()
    with browser._lock():
        browser.mark_reminded()
    assert not browser.reminder_due()
    instant += timedelta(hours=5)
    assert browser.reminder_due()  # Midnight in MoviePilot's time zone.
    instant = expires_at
    assert not browser.reminder_due()
    browser._record("renew")
    assert not browser.reminder_due()


@pytest.mark.parametrize("scheduled", [False, True])
def test_only_scheduled_renewal_sends_one_code(monkeypatch, subhd_modules, scheduled):
    browser_module, task_module = subhd_modules
    package_name = browser_module.__name__.split(".")[0]
    auth_module = importlib.import_module(package_name + ".api.subhd_auth")
    tasks = task_module.OnlineDownloadTasks()
    monkeypatch.setattr(auth_module, "online_download_tasks", tasks)
    messages = []
    reminders = []

    def renew(progress):
        progress("001234")
        progress("001234")
        progress("002345")
        return {}

    browser = SimpleNamespace(renew=renew, reminder_due=lambda: True, mark_reminded=lambda: reminders.append(True))
    owner = SimpleNamespace(post_message=lambda **kwargs: messages.append(kwargs))
    try:
        task_id = auth_module._start(owner, browser, reminder=scheduled)
        _wait_for_status(tasks, task_id, "complete")
    finally:
        tasks._worker.shutdown()
    assert len(messages) == len(reminders) == int(scheduled)
    if scheduled:
        assert "001234" in messages[0]["text"]
        assert messages[0]["save_history"] is False


@pytest.fixture
def browser_contexts(monkeypatch):
    playwright = pytest.importorskip("playwright.sync_api")
    contexts = []
    with playwright.sync_playwright() as browser_api:
        if not Path(browser_api.chromium.executable_path).is_file():
            pytest.skip("Chromium is unavailable")

        def launch(*, user_data_dir, headless, accept_downloads, **kwargs):
            context = browser_api.chromium.launch_persistent_context(
                user_data_dir, headless=headless, accept_downloads=accept_downloads
            )
            contexts.append(context)
            return context

        monkeypatch.setitem(sys.modules, "cloakbrowser", SimpleNamespace(launch_persistent_context=launch))
        yield contexts


@pytest.mark.parametrize("renew", [False, True])
def test_daily_limit_pauses_background_only_and_preserves_verification(
    monkeypatch, tmp_path, subhd_modules, serve_subhd_pages, browser_contexts, renew,
):
    browser_module, _ = subhd_modules
    origin, pages = serve_subhd_pages
    pages["/"] = '<a href="/a/abc">Subtitle</a>'
    pages["/a/abc"] = """
        <button class="subtitle-prepare-download" onclick="prepare()">Download</button>
        <script>
          function prepare() {
            const tab = window.open("", "_blank")
            setTimeout(() => {
              tab.close()
              alert("今日下载次数已达上限，请明天再来。")
            }, 100)
          }
        </script>
    """
    clock = monotonic()
    monkeypatch.setattr(browser_module, "monotonic", lambda: clock)
    browser = browser_module.SubHDBrowser(tmp_path, origin, False)
    browser._record("main")
    saved = browser.state()
    with pytest.raises(ValueError, match="今日下载次数已达上限"):
        if renew:
            browser.renew(lambda code: None)
        else:
            browser.download(origin + "/a/abc")
    other_job = browser_module.SubHDBrowser(tmp_path, origin, False)
    with pytest.raises(ValueError, match="今日下载次数已达上限"):
        other_job.download(origin + "/a/abc")
    assert len(browser_contexts) == 1
    assert other_job.state() == saved
    pages["/a/abc"] = pages["/a/abc"].replace("今日下载次数已达上限，请明天再来。", "字幕已删除")
    # Manual previews can check server availability even during the pause.
    progress = (lambda code: None) if renew else None
    if not renew:
        clock += browser_module._QUOTA_COOLDOWN
    with pytest.raises(ValueError, match="字幕已删除"):
        other_job.download(origin + "/a/abc", progress)
    assert len(browser_contexts) == 2
    assert other_job.state() == saved


def test_background_download_reuses_only_recent_same_profile_files(
    monkeypatch, tmp_path, subhd_modules, serve_subhd_pages, browser_contexts,
):
    browser_module, _ = subhd_modules
    origin, pages = serve_subhd_pages
    pages["/a/abc"] = '<a class="subtitle-prepare-download" href="/down/abc" target="_blank">Download</a>'
    pages["/down/abc"] = """
        <button class="download-submit" onclick="downloadSubtitle()">Download</button>
        <script>
          function downloadSubtitle() {
            const link = document.createElement('a')
            link.href = URL.createObjectURL(new Blob(['first subtitle']))
            link.download = 'episode.srt'
            link.click()
          }
        </script>
    """
    cache = sys.modules[browser_module.SubHDDownloadCache.__module__]
    clock = cache.time()
    monkeypatch.setattr(cache, "time", lambda: clock)
    browser = browser_module.SubHDBrowser(tmp_path, origin, False)
    url = origin + "/a/abc"
    assert browser.download(url) == ("episode.srt", b"first subtitle")
    clock += 3 * 86400 + 3600
    other_job = browser_module.SubHDBrowser(tmp_path, origin, False)
    pages["/down/abc"] = pages["/down/abc"].replace("first subtitle", "new subtitle")
    assert other_job.download(url)[1] == b"first subtitle"
    assert len(browser_contexts) == 1
    other_profile = browser_module.SubHDBrowser(tmp_path / "second", origin, False)
    assert other_profile.download(url)[1] == b"new subtitle"
    assert other_job.download(url, lambda code: None)[1] == b"new subtitle"
    assert other_job.download(url)[1] == b"new subtitle"
    clock += cache._CACHE_TTL
    pages["/down/abc"] = pages["/down/abc"].replace("new subtitle", "updated subtitle")
    assert other_job.download(url)[1] == b"updated subtitle"
    assert len(browser_contexts) == 4


def test_cache_evicts_oldest_and_discards_oversized_refresh(monkeypatch, tmp_path, subhd_modules):
    browser_module, _ = subhd_modules
    cache = sys.modules[browser_module.SubHDDownloadCache.__module__]
    monkeypatch.setattr(cache, "_CACHE_BYTES", 8)
    monkeypatch.setattr(cache, "_MAX_FILE_BYTES", 5)
    store = cache.SubHDDownloadCache(tmp_path / "main")
    store.store("first", "first.srt", b"1234")
    store.store("second", "second.srt", b"abcd")
    store.store("third", "third.srt", b"test")
    assert store.get("first") is None
    assert store.get("second") == ("second.srt", b"abcd")
    store.store("second", "second.srt", b"too big")
    assert store.get("second") is None
    assert store.get("third") == ("third.srt", b"test")


def test_subhd_single_episodes_do_not_compete_with_season_packs(subhd_modules):
    browser_module, _ = subhd_modules
    matcher = importlib.import_module(browser_module.__package__ + ".matcher")
    single = {"provider": "subhd", "title": "Show.S01E02", "episode": 2}
    assert not matcher.is_auto_season_candidate(single)
    assert matcher.is_auto_season_candidate({**single, "title": "Show.S01E02-E08"})
    assert matcher.is_auto_season_candidate({**single, "title": "示例 第2集至第4集"})
    assert matcher.is_auto_season_candidate({**single, "episode": 0, "title": "Show.S01"})
    assert matcher.is_auto_season_candidate({**single, "provider": "assrt"})


def test_subhd_series_identity_is_not_an_episode_title_keyword(subhd_modules):
    browser_module, _ = subhd_modules
    matcher = importlib.import_module(browser_module.__package__ + ".matcher")
    target = {"media_type": "tv", "title": "星河", "en_title": "Orbit", "season": 1, "episode": 2, "tmdb_id": "321"}

    def conflict(title, **metadata):
        return matcher.automatic_identity_conflict({"provider": "subhd", "title": title, **metadata}, [target])

    assert conflict("Other.Show.S01E02.Into.Orbit")
    assert conflict("An Orbit Around The World S01E02")
    assert not conflict("Orbit.S01E02.HDTV")
    assert not conflict("星河 S01E02")
    assert not conflict("Other.Show.S01E02.Into.Orbit", tmdb_id="321")


def test_browser_waits_for_official_page_then_reuses_profile(
    monkeypatch, tmp_path, subhd_modules, serve_subhd_pages, browser_contexts,
):
    browser_module, _ = subhd_modules
    monkeypatch.setattr(browser_module, "_WECHAT_STATUS_GRACE", 0.1)
    origin, pages = serve_subhd_pages
    pages["/"] = '<a href="/a/abc">Subtitle</a>'
    result = b"1\n00:00:01,000 --> 00:00:02,000\nSubtitle"
    pages["/a/abc"] = '<a class="subtitle-prepare-download" href="/down/abc" target="_blank">Download</a>'
    pages["/down/abc"] = r"""
        <div class="download-wechat" hidden>
          <span class="download-wechat-code">001234</span><span class="download-wechat-message"></span>
        </div>
        <button class="download-submit" disabled>Download</button>
        <script>
          const button = document.querySelector('button')
          const box = document.querySelector('.download-wechat')
          button.onclick = () => {
            const link = document.createElement('a')
            link.href = URL.createObjectURL(new Blob(['1\n00:00:01,000 --> 00:00:02,000\nSubtitle']))
            link.download = 'episode.srt'
            link.click()
          }
          if (localStorage.getItem('verified')) button.disabled = false
          else box.hidden = false
          function completeWechat() {
            localStorage.setItem('verified', 'yes')
            box.hidden = true
            button.disabled = false
          }
        </script>
    """
    seen = []

    def progress(code):
        if code:
            seen.append(code)
            browser_contexts[-1].pages[-1].evaluate("completeWechat()")

    browser = browser_module.SubHDBrowser(tmp_path, origin, False)
    assert browser.download(origin + "/a/abc", progress) == ("episode.srt", result)
    assert seen == ["001234"]
    first_state = browser.state()
    assert first_state["slot"] == "main"
    assert datetime.fromisoformat(first_state["expires_at"]) - datetime.fromisoformat(
        first_state["verified_at"]
    ) == timedelta(days=30)
    seen.clear()
    assert browser.download(origin + "/a/abc", progress) == ("episode.srt", result)
    assert seen == []
    assert browser.state() == first_state
    assert not browser.reminder_due()
    soon = datetime.now(UTC) + timedelta(days=1)
    browser._save_state({**first_state, "expires_at": soon.isoformat()})
    assert browser.reminder_due()
    with browser._lock():
        browser.mark_reminded()
    assert not browser.reminder_due()

    def cancel(code):
        if code:
            raise ValueError("cancelled")

    old_state = browser.state()
    with pytest.raises(ValueError, match="cancelled"):
        browser.renew(cancel)
    assert browser.state() == old_state
    assert browser.renew(progress)["slot"] == "renew"
    seen.clear()
    assert browser.download(origin + "/a/abc", progress) == ("episode.srt", result)
    assert seen == []
    with pytest.raises(ValueError, match="不属于"):
        browser.download("https://example.org/a/abc", progress)

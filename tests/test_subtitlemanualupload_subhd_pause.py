from dataclasses import replace
from datetime import datetime, timezone
from email.message import Message
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.error import HTTPError

import pytest

from test_subtitlemanualupload_auto_retry import queue_env, queued_task  # noqa: F401
from test_subtitlemanualupload_language_workflow import entry_for, serve_zip, subtitle_zip, workflow  # noqa: F401
from test_subtitlemanualupload_subhd_browser import subhd_modules  # noqa: F401
from test_subtitlemanualupload_sup import sup_modules  # noqa: F401


def configure(workflow, *providers):
    for component in (workflow.processor, workflow.season):
        component._collaborators = replace(component._collaborators, search_providers=lambda: list(providers))
    serve_zip(workflow, subtitle_zip(episodes=(1, 2)), ("Show 中英双语",) * 7)
    for result in workflow.online.search.return_value["results"]:
        result.update(provider="subhd", page_url="https://example.invalid/a/one")


@pytest.mark.parametrize("message", ["今日下载次数已达上限", "需要公众号验证", "请求过于频繁", "下载频率过高，请稍后再下"])
def test_explicit_denial_stops_all_remaining_candidates_and_later_jobs(workflow, tmp_path, message):
    configure(workflow, "subhd")
    # Exercise the real source, without contacting the site or spending download quota.
    fetcher = Mock(use_proxy=False)
    fetcher.get_text.return_value = (200, '<a href="/down/one">下载</a>', "https://example.invalid/down/one")
    fetcher.post_json.return_value = {"success": False, "msg": message}
    source = workflow.modules.load("online_subtitles.providers.subhd").SubHDProvider(fetcher)
    workflow.online.download.side_effect = lambda selected: source.download(selected[0])
    results = [workflow.processor.process_entry(entry_for(tmp_path, n), queue_rate_limited=True) for n in range(1, 6)]
    assert all(result["reason_code"] == "download_failed" and "暂停" in result["reason"] for result in results)
    assert len(results[0]["attempts"]) == 1
    fetcher.post_json.assert_called_once()
    workflow.online.search.assert_called_once()
    workflow.online.download.assert_called_once()
    workflow.processor._collaborators.wait_online_rate_limit.assert_called_once()


@pytest.mark.parametrize("season", [False, True])
def test_another_source_outside_original_window_can_still_write(workflow, tmp_path, season):
    configure(workflow, "subhd", "assrt")
    access = workflow.modules.load("online_subtitles.subhd_access")
    workflow.online.search.return_value["results"][-1]["provider"] = "assrt"
    download = workflow.online.download.side_effect

    def respond(selected):
        if selected[0]["provider"] == "subhd":
            raise access.SubHDRestricted("SubHD 今日下载次数已达上限", daily=True)
        return download(selected)

    workflow.online.download.side_effect = respond
    if season:
        results = workflow.season.process_group([entry_for(tmp_path, n) for n in (1, 2)])
        assert [results[key]["status"] for key in ("e1", "e2")] == ["written", "written"]
    else:
        assert workflow.processor.process_entry(entry_for(tmp_path))["status"] == "written"
    assert [call.args[0][0]["provider"] for call in workflow.online.download.call_args_list] == ["subhd", "assrt"]
    workflow.online.search.return_value = {"results": []}
    workflow.processor.process_entry(entry_for(tmp_path, 3))
    assert workflow.online.search.call_args.kwargs["providers"] == ["assrt"]


@pytest.mark.parametrize("error", [ValueError("SubHD 下载验证码校验失败或接口未返回下载地址"), TimeoutError("超时")])
def test_ordinary_failure_keeps_candidate_budget_and_does_not_pause(workflow, tmp_path, error):
    configure(workflow, "subhd")
    workflow.online.download.side_effect = error
    result = workflow.processor.process_entry(entry_for(tmp_path))
    assert len(result["attempts"]) == workflow.online.download.call_count == 5
    assert not workflow.modules.load("online_subtitles.subhd_access").active_pause(workflow.owner)


@pytest.mark.parametrize("endpoint", ["post", "file", "fallback"])
def test_429_during_download_respects_retry_after_and_stops_alternate_links(sup_modules, monkeypatch, endpoint):
    access = sup_modules.load("online_subtitles.subhd_access")
    monkeypatch.setattr(access, "time", lambda: 1000)
    service = sup_modules.load("online_subtitles.service").OnlineSubtitleSearchService()
    provider = service.providers["subhd"]
    fetcher = service.fetcher
    url = "https://example.invalid/down/a"
    headers = Message()
    headers["Retry-After"] = "120"
    fetcher.opener.open = Mock(side_effect=HTTPError(url, 429, "limited", headers, BytesIO(b"")))
    fetcher.get_text = Mock(return_value=(200, '<a href="/down/a">download</a>', url))
    if endpoint == "file":
        fetcher.post_json = Mock(return_value={"success": True, "url": "/sub.zip"})
    with pytest.raises(access.SubHDRestricted, match="429") as error:
        if endpoint == "fallback":
            provider._download_first_valid_link(["1.zip", "2.zip"], url, url)
        else:
            provider.download({"page_url": url})
    assert error.value.pause.retry_at == 1120
    fetcher.opener.open.assert_called_once()


def test_search_429_stops_keywords_and_episode_fallback(workflow, tmp_path):
    configure(workflow, "subhd")
    service = workflow.modules.load("online_subtitles.service").OnlineSubtitleSearchService()
    fetch = Mock(return_value=(429, "", ""))
    service.fetcher.get_text = fetch
    for component in (workflow.processor, workflow.season):
        component._collaborators = replace(component._collaborators, online_service=lambda: service)
    results = workflow.season.process_group([entry_for(tmp_path, n) for n in (1, 2)])
    assert all("429" in result["reason"] for result in results.values())
    fetch.assert_called_once()


@pytest.mark.parametrize("verification", [False, True])
def test_only_source_waits_without_claiming_retry_and_recovers(queue_env, sup_modules, monkeypatch, verification):
    access = sup_modules.load("online_subtitles.subhd_access")
    env = queue_env
    owner = env.owner
    owner._online_provider_ids = ["subhd"]
    owner._auto_transfer_subtitle_strategy = "online_source_only"
    task = queued_task(env)
    env.queue.finish_task(task["id"], {"status": "failed", "reason_code": "download_failed"})
    env.clock.now = task["next_run_ts"]
    monkeypatch.setattr(access, "time", env.clock.time)
    owner._subhd_auto_pause = access.SubHDRestricted("test", verification=verification, daily=not verification).pause
    env.owner._auto_transfer_wakeup.clear()
    saved = env.storage["auto_transfer_queue"]
    public = env.queue.snapshot()["tasks"][0]
    assert "暂停" in public["message"] and public["next_run_at"] == str(owner._subhd_auto_pause.retry_at)
    assert task["next_run_ts"] == env.clock.now and "暂停" not in task["message"]
    batch, wait = env.queue.claim_next_batch()
    assert env.storage["auto_transfer_queue"] is saved
    assert not batch and wait > 0 and task["auto_retry_count"] == 0
    assert task["status"] == "retry_wait"
    access.clear_pause(owner, verified_only=True)
    if verification:
        assert owner._auto_transfer_wakeup.is_set()
    else:
        pause = access.active_pause(owner)
        assert datetime.fromtimestamp(pause.retry_at, timezone.utc).hour == 16
        env.clock.now = pause.retry_at
    assert not access.active_pause(owner)
    assert env.queue.claim_next_batch()[0][0]["auto_retry_count"] == 1


@pytest.mark.parametrize("providers, strategy", [(["subhd", "assrt"], "online_source_only"), (["subhd"], "ai_source_only")])
def test_subhd_does_not_block_other_sources_or_ai(queue_env, sup_modules, providers, strategy):
    owner = queue_env.owner
    owner._online_provider_ids = providers
    owner._auto_transfer_subtitle_strategy = strategy
    owner._subhd_auto_pause = sup_modules.load("online_subtitles.subhd_access").SubHDRestricted("test").pause
    task = queued_task(queue_env)
    assert "暂停" not in queue_env.queue.snapshot()["tasks"][0]["message"]
    assert queue_env.queue.claim_next_batch()[0][0]["id"] == task["id"]


def test_browser_only_pauses_for_download_api_429(subhd_modules):
    browser, _ = subhd_modules
    page = Mock(url="https://example.invalid/down/a")
    listeners = {}
    page.on.side_effect = listeners.__setitem__
    page.locator.return_value.is_visible.return_value = False

    def click(**kwargs):
        listeners["response"](SimpleNamespace(status=429, url="https://example.invalid/api/sub/down", headers={}))

    page.locator.return_value.first.click.side_effect = click
    with pytest.raises(browser.SubHDRestricted, match="429"):
        browser.SubHDBrowser._click_and_read(page, None, Mock())
    page.locator.return_value.first.click.assert_called_once()

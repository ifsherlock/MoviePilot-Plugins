from __future__ import annotations

import types
from unittest.mock import Mock

import pytest

from test_subtitlemanualupload_language_workflow import entry_for, serve_zip, workflow as workflow
from test_subtitlemanualupload_online import FakeWebFetcher
from test_subtitlemanualupload_output_policy import subtitle_pack
from test_subtitlemanualupload_sup import sup_modules as sup_modules

__all__ = ["workflow", "sup_modules"]


def movie_entry(tmp_path, title, year):
    path = tmp_path / f"{title} ({year}).strm"
    path.write_text("https://example.invalid/video", encoding="utf-8")
    return {"id": "movie", "path": str(path), "filename": path.name, "basename": path.stem,
            "label": path.stem, "title": title, "year": str(year), "media_type": "movie",
            "season": 0, "episode": 0, "is_stream": True, "storage": "local"}


@pytest.mark.parametrize("title,year,member", [
    ("Minions", 2015, "Minions.Binky.Nelson.Unpacified.Mini.Movie.2015.chi&eng.ass"),
    ("Black Panther", 2018, "Black.Doves.S02E01.chi&eng.ass"),
    ("X-Men", 2000, "Men.Of.Honor.2000.chi&eng.ass"),
])
def test_native_movie_workflow_rejects_wrong_archive_identity(workflow, tmp_path, title, year, member):
    entry = movie_entry(tmp_path, title, year)
    serve_zip(workflow, subtitle_pack([member]), (f"{title} {year} 中英双语",))
    result = workflow.processor.process_entry(entry)
    assert result["status"] == "failed", result
    assert result["reason_code"] == "identity_mismatch", result
    assert list(tmp_path.glob("*.ass")) == []
    workflow.ai.assert_not_called()


@pytest.mark.parametrize("title,year", [("Minions", 2015), ("Black Panther", 2018), ("X-Men", 2000)])
def test_native_movie_workflow_accepts_correct_archive_identity(workflow, tmp_path, title, year):
    entry = movie_entry(tmp_path, title, year)
    member = f"{title.replace(' ', '.')}.{year}.chi&eng.ass"
    serve_zip(workflow, subtitle_pack([member]), (f"{title} {year} 中英双语",))
    result = workflow.processor.process_entry(entry)
    assert result["status"] == "written", result
    assert len(list(tmp_path.glob("*.ass"))) == 1


def test_x_men_keeps_x_and_ranks_correct_chinese_alias(sup_modules):
    matcher = sup_modules.load("online_subtitles.matcher")
    target = {"title": "X-Men", "aliases": ["X战警"], "year": "2000", "media_type": "movie"}
    wrong = matcher._assess_result_match(title="Men.Of.Honor.2000.720p.BluRay.简繁英", keyword="X-Men 2000", targets=[target])
    right = matcher._assess_result_match(title="X战警 2000", keyword="X-Men 2000", targets=[target])
    assert wrong["identity_status"] == "failed"
    assert wrong["score"] == 0
    assert right["identity_status"] == "strong"
    assert right["score"] > wrong["score"]


@pytest.mark.parametrize("field,value", [("tmdb_id", "999"), ("imdb_id", "tt9999999"), ("douban_id", "999")])
def test_explicit_id_conflicts_override_matching_title(sup_modules, field, value):
    matcher = sup_modules.load("online_subtitles.matcher")
    target = {"title": "Minions", "year": "2015", "media_type": "movie", field: "211672"}
    assert matcher.automatic_identity_conflict({"title": "Minions 2015", field: value}, [target])
    assessed = matcher._assess_result_match(title="Minions 2015", keyword="Minions", targets=[target], attrs={field: value})
    assert assessed["identity_status"] == "failed"


def test_subhd_checks_detail_identity_and_retains_evidence(sup_modules):
    module = sup_modules.load("online_subtitles.providers.subhd")
    html = '<a href="https://www.imdb.com/title/tt2293640/">IMDb</a><a href="/a/test">Minions 2015 中英双语</a>'
    fetcher = types.SimpleNamespace(use_proxy=False, get_text=lambda *a, **k: (200, html, "https://subhd.tv/d/25749813"))
    provider = module.SubHDProvider(fetcher)
    target = {"title": "Minions", "year": "2015", "media_type": "movie", "douban_id": "25749813", "imdb_id": "tt2293640"}
    results = provider._search_detail("25749813", [target], "test")
    assert len(results) == 1
    assert results[0].to_dict()["douban_id"] == "25749813"
    target["imdb_id"] = "tt9999999"
    assert provider._search_detail("25749813", [target], "test") == []


def _series_targets(count=2):
    return [dict(media_type="tv", title="嗜血法医：杀魔新生", original_title="Dexter: New Blood",
                 year=2021, season=1, episode=ep) for ep in range(1, count + 1)]


@pytest.mark.parametrize("season", ["S02", "Season 2", "第二季", "第十二季", "第 2 季"])
def test_subhd_prefers_matching_season_and_never_supplements_from_another(sup_modules, season):
    provider = sup_modules.load("online_subtitles.providers.subhd").SubHDProvider
    search = f"""
        <a href="/d/22222">Dexter: New Blood {season}</a>
        <a href="/d/33333"><img alt="嗜血法医：杀魔新生 Dexter: New Blood"></a>
        <a href="/d/11111">Dexter: New Blood</a>
        <a href="/d/11111">嗜血法医：杀魔新生 第一季</a>
        <a href="/a/season">Dexter: New Blood S01</a>
    """
    detail = """
        <a href="/a/season">Dexter: New Blood S01</a>
        <a href="/a/right">Dexter: New Blood S01E02</a>
        <a href="/a/wrong">Dexter: New Blood S02E01</a>
        <a href="/a/unknown">Dexter: New Blood</a>
    """
    targets = _series_targets()
    keyword = "Dexter: New Blood S01"
    assert provider._relevant_detail_candidates(search, keyword, targets) == ["11111", "33333"]
    fetcher = FakeWebFetcher({"/search/": search, "/d/11111": detail})
    results = provider(fetcher).search(keyword, targets, "batch")
    assert [item.result_id for item in results] == ["season", "right"]
    assert len(fetcher.requested) == 2 and fetcher.requested[-1].endswith("/d/11111")


def test_subhd_duplicate_posters_and_rows_share_one_target_context(sup_modules, monkeypatch):
    module = sup_modules.load("online_subtitles.providers.subhd")
    build = Mock(wraps=module._build_target_match_context)
    assess = Mock(wraps=module._assess_result_match)
    monkeypatch.setattr(module, "_build_target_match_context", build)
    monkeypatch.setattr(module, "_assess_result_match", assess)
    search = '<a href="/d/12345"><img alt="Dexter: New Blood"></a>' * 80
    search += '<a href="/a/all">Dexter: New Blood S01</a>' * 40
    detail = ''.join(f'<a href="/a/ep{n}">Dexter: New Blood S01E0{n}</a>' for n in (1, 2, 3))
    fetcher = FakeWebFetcher({"/search/": search, "/d/12345": detail})
    targets = [{**t, "aliases": [f"Alias {i}" for i in range(40)]} for t in _series_targets(10)]
    results = module.SubHDProvider(fetcher).search("Dexter: New Blood S01", targets, "batch")
    assert [r.result_id for r in results] == ["all", "ep1", "ep2", "ep3"]
    assert len(fetcher.requested) == 2
    build.assert_called_once_with(targets)
    assert assess.call_count == 5


@pytest.mark.parametrize("label,count", [("S01E01", 1), ("S01", 5), ("S01", 41)])
def test_subhd_exact_or_sufficient_results_skip_detail(sup_modules, label, count):
    provider = sup_modules.load("online_subtitles.providers.subhd").SubHDProvider
    search = '<a href="/d/12345">Dexter: New Blood</a>'
    search += ''.join(f'<a href="/a/r{i}">Dexter: New Blood {label}</a>' for i in range(count))
    fetcher = FakeWebFetcher({"/search/": search})
    results = provider(fetcher).search("Dexter: New Blood S01E01", _series_targets(1), "episode")
    assert len(results) == min(count, 40)
    assert len(fetcher.requested) == 1


def test_western_series_keywords_keep_original_and_chinese_titles(sup_modules):
    builder = sup_modules.load("online_subtitles.keyword_builder")
    media = dict(_series_targets()[0], original_language="en", translations=[
        {"iso_639_1": "pt", "data": {"title": "Dexter: Sangue Novo"}},
        {"iso_639_1": "ko", "data": {"title": "덱스터: 뉴 블러드"}},
    ])
    assert builder.build_search_keywords(media, _series_targets(), "batch") == [
        "Dexter: New Blood S01", "嗜血法医：杀魔新生 S01",
    ]


def split_packages(workflow, episodes=(1,), include_pair=True):
    names = lambda suffix: [f"Show.S01E{episode:02d}.{suffix}.ass" for episode in episodes]
    packs = [subtitle_pack(names("chi")), subtitle_pack(names("chi&eng"))] if include_pair else [subtitle_pack(names("chi"))]
    workflow.online.search.return_value = {"results": [
        {"provider": "assrt", "result_id": str(i), "title": "Show 双语", "score": 95-i, "downloadable": True}
        for i in range(len(packs))
    ]}
    workflow.online.download.side_effect = lambda chosen: [{"provider": "assrt", "source_name": "Show.zip", "content": packs[int(chosen[0]["result_id"])], "result": chosen[0]}]


@pytest.mark.parametrize("strict", [False, True])
@pytest.mark.parametrize("mode", ["best", "chinese_all"])
@pytest.mark.parametrize("include_pair", [False, True])
def test_optional_fallback_compares_actual_files_across_packages(workflow, tmp_path, strict, mode, include_pair):
    workflow.owner._auto_subtitle_language_fallback = True
    workflow.owner._auto_subtitle_language_strict = strict
    workflow.owner._auto_subtitle_language_priority = ["chi&eng", "chi"]
    workflow.owner._auto_multi_subtitle_mode = mode
    split_packages(workflow, include_pair=include_pair)
    result = workflow.processor.process_entry(entry_for(tmp_path))
    assert result["status"] == "written", result
    expected = {"Show.S01E01.中英双语.zh-CN.ass"} if include_pair else {"Show.S01E01.chi.ass"}
    if include_pair and mode == "chinese_all":
        expected.add("Show.S01E01.chi.ass")
    assert {path.name for path in tmp_path.glob("*.ass")} == expected
    workflow.ai.assert_not_called()


def test_fallback_never_adds_unselected_language(workflow, tmp_path):
    workflow.owner._auto_subtitle_language_fallback = True
    split_packages(workflow, include_pair=False)
    result = workflow.processor.process_entry(entry_for(tmp_path))
    assert result["status"] == "failed"
    assert list(tmp_path.glob("*.ass")) == []
    workflow.ai.assert_not_called()


def test_fallback_still_searches_for_pair_when_single_already_exists(workflow, tmp_path):
    workflow.owner._auto_subtitle_language_fallback = True
    workflow.owner._auto_subtitle_language_priority = ["chi&eng", "chi"]
    entry = entry_for(tmp_path)
    entry["subtitles"] = [{"language_suffix": "chi"}]
    split_packages(workflow)
    assert workflow.processor.process_entry(entry)["status"] == "written"
    assert (tmp_path / "Show.S01E01.中英双语.zh-CN.ass").is_file()


def test_season_fallback_compares_and_caches_both_languages(workflow, tmp_path):
    workflow.owner._auto_subtitle_language_fallback = True
    workflow.owner._auto_subtitle_language_priority = ["chi&eng", "chi"]
    workflow.owner._auto_multi_subtitle_mode = "chinese_all"
    entries = [entry_for(tmp_path, 1), entry_for(tmp_path, 2)]
    split_packages(workflow, episodes=(1, 2))
    result = workflow.season.search_write_package(entries)
    assert result["status"] == "written", result
    assert len(list(tmp_path.glob("*.ass"))) == 4
    for path in tmp_path.glob("*.ass"):
        path.unlink()
    workflow.owner._auto_season_package_cache.clear()
    assert workflow.season.write_from_cache(entries)["status"] == "written"
    assert len(list(tmp_path.glob("*.ass"))) == 4
    assert workflow.online.download.call_count == 2


def test_parse_failure_keeps_earlier_download_stage(workflow, tmp_path):
    serve_zip(workflow, b"bad", ("Show 双语", "Show 双语"))
    workflow.online.download.side_effect = [TimeoutError("下载超时"), [{"provider": "assrt", "source_name": "Show.zip", "content": b"bad"}]]
    result = workflow.processor.process_entry(entry_for(tmp_path))
    assert result["status"] == "failed"
    assert result["reason_code"] == "parse_failed"
    assert [item["stage"] for item in result["attempts"]] == ["download_failed", "parse_failed"]
    assert "下载超时" in result["reason"]
    assert "解析失败" in result["reason"]


def test_fallback_config_defaults_and_round_trip(sup_modules):
    schema = sup_modules.load("config.config_schema")
    runtime = sup_modules.load("config.config_runtime")
    assert schema.normalize_plugin_config({})["auto_subtitle_language_fallback"] is False
    owner = types.SimpleNamespace()
    runtime.apply_runtime_config(owner, schema.normalize_plugin_config({"auto_subtitle_language_fallback": True}))
    assert owner._auto_subtitle_language_fallback is True
    config = runtime.build_save_config_payload(owner)
    assert config["auto_subtitle_language_fallback"] is True


@pytest.mark.parametrize("strict", [False, True])
def test_selected_english_fallback_is_written_without_unrequested_ai(workflow, tmp_path, strict):
    workflow.owner._auto_subtitle_language_fallback = True
    workflow.owner._auto_subtitle_language_strict = strict
    workflow.owner._auto_subtitle_language_priority = ["chi&eng", "eng"]
    workflow.online.search.return_value = {"results": [{"provider": "assrt", "title": "Show 英文", "score": 95}]}
    workflow.online.download.side_effect = lambda chosen: [{
        "provider": "assrt", "source_name": "Show.S01E01.eng.srt",
        "content": b"1\n00:00:01,000 --> 00:00:02,000\nHello there.\n", "result": chosen[0],
    }]
    result = workflow.processor.process_entry(entry_for(tmp_path))
    assert result["status"] == "written", result
    assert (tmp_path / "Show.S01E01.eng.srt").is_file()
    workflow.ai.assert_not_called()


def test_empty_candidate_keeps_earlier_timeout_even_with_same_title(workflow, tmp_path):
    serve_zip(workflow, b"", ("Show 双语", "Show 双语"))
    workflow.online.download.side_effect = [TimeoutError("下载超时"), []]
    result = workflow.processor.process_entry(entry_for(tmp_path))
    assert result["reason_code"] == "download_failed"
    assert [item["stage"] for item in result["attempts"]] == ["download_failed", "no_subtitle"]
    assert "下载超时" in result["reason"]


@pytest.mark.parametrize("member", ["S01E01.chi&eng.srt", "第1集.chi&eng.srt", "01.chi&eng.srt"])
def test_episode_without_series_title_is_not_a_conflict(workflow, tmp_path, member):
    serve_zip(workflow, subtitle_pack([member]))
    result = workflow.processor.process_entry(entry_for(tmp_path))
    assert result["status"] == "written", result
    assert (tmp_path / "Show.S01E01.中英双语.zh-CN.srt").is_file()


@pytest.mark.parametrize("member", ["2000", "X.Men.2000.Special.Edition", "XMen.2000"])
def test_movie_release_name_variations(workflow, tmp_path, member):
    serve_zip(workflow, subtitle_pack([member + ".chi&eng.srt"]), ("X-Men 2000 中英双语",))
    result = workflow.processor.process_entry(movie_entry(tmp_path, "X-Men", 2000))
    assert result["status"] == "written", result


@pytest.mark.parametrize("member", ["S01E02", "S02E01", "Other.Series.S01E01"])
def test_short_release_check_keeps_episode_and_title_guards(workflow, tmp_path, member):
    serve_zip(workflow, subtitle_pack([member + ".chi&eng.srt"]))
    result = workflow.processor.process_entry(entry_for(tmp_path))
    assert result["reason_code"] == "identity_mismatch"
    assert not list(tmp_path.glob("*.srt"))


def test_member_check_reuses_search_alias(workflow, tmp_path):
    entry = movie_entry(tmp_path, "X战警", 2000)
    target = {**entry, "tmdb_aliases": ["X-Men"]}
    serve_zip(workflow, subtitle_pack(["X.Men.2000.chi&eng.srt"]), ("X战警 2000 中英双语",))
    assert workflow.processor.search_write_subtitle(entry, target)["status"] == "written"


@pytest.mark.parametrize("priority", [["chi&eng"], ["chi&eng", "chi"], ["chi"]])
def test_no_extra_packages_after_first_choice(workflow, tmp_path, priority):
    workflow.owner._auto_subtitle_language_priority = priority
    workflow.owner._auto_subtitle_language_fallback = True
    serve_zip(workflow, subtitle_pack([f"Show.S01E01.{priority[0]}.srt"]), ("Show 双语",) * 5)
    result = workflow.processor.process_entry(entry_for(tmp_path))
    assert result["status"] == "written", result
    assert workflow.online.download.call_count == 1


def test_pair_outranks_single_and_reports_actual_package(workflow, tmp_path):
    workflow.owner._auto_subtitle_language_priority = ["chi", "chi&eng"]
    workflow.owner._auto_subtitle_language_fallback = True
    split_packages(workflow)
    workflow.online.search.return_value["results"][1]["title"] = "Show 双语 B"
    result = workflow.processor.process_entry(entry_for(tmp_path))
    assert result["result"] == "Show 双语 B"
    assert {path.name for path in tmp_path.glob("*.ass")} == {"Show.S01E01.中英双语.zh-CN.ass"}


@pytest.mark.parametrize("pair", [False, True])
def test_fallback_keeps_existing_single_file(workflow, tmp_path, pair):
    workflow.owner._auto_subtitle_language_priority = ["chi&eng", "chi"]
    workflow.owner._auto_subtitle_language_fallback = True
    workflow.owner._auto_multi_subtitle_mode = "chinese_all"
    entry = entry_for(tmp_path)
    original = tmp_path / "Show.S01E01.chi.ass"
    original.write_bytes(b"keep me")
    split_packages(workflow, include_pair=pair)
    result = workflow.processor.process_entry(entry)
    assert result["status"] == ("written" if pair else "skipped")
    assert original.read_bytes() == b"keep me"
    assert not list(tmp_path.glob("*.mp-timeline-bk"))
    assert (tmp_path / "Show.S01E01.中英双语.zh-CN.ass").exists() == pair


@pytest.mark.parametrize("sup_modules", ["plugins.v3"], indirect=True)
def test_subhd_season_selects_package_before_single_episode_candidates(workflow, tmp_path):
    entries = [entry_for(tmp_path, 1), entry_for(tmp_path, 2)]
    package = subtitle_pack(["Show.S01E01.chi&eng.ass", "Show.S01E02.chi&eng.ass"])
    serve_zip(workflow, package)
    workflow.online.search.return_value = {"results": [
        {"provider": "subhd", "title": "Show.S01E01 中英双语", "score": 99, "episode": 1},
        {"provider": "subhd", "title": "Show.S01 中英双语", "score": 95, "episode": 0},
    ]}
    result = workflow.season.search_write_package(entries)
    assert result["status"] == "written", result
    assert workflow.online.download.call_count == 1
    assert workflow.online.download.call_args.args[0][0]["episode"] == 0
    assert len(list(tmp_path.glob("*.ass"))) == 2


def test_bad_season_does_not_replace_cache(workflow, tmp_path):
    entries = [entry_for(tmp_path, 1), entry_for(tmp_path, 2)]
    serve_zip(workflow, subtitle_pack(["Another.S01E01.chi&eng.srt"]))
    result = workflow.season.search_write_package(entries)
    assert result["reason_code"] == "identity_mismatch"
    assert workflow.season.load_cache(entries[0]) is None

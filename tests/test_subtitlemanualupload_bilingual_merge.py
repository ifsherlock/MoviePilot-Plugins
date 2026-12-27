from __future__ import annotations

import importlib
import sys
import types
from pathlib import Path

import pytest

from test_subtitlemanualupload_sup import sup_modules  # noqa: F401
from test_subtitlemanualupload_language_workflow import entry_for, subtitle_zip, workflow  # noqa: F401
from test_subtitlemanualupload_cache import load_plugin_module, plugin_submodule


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(params=["plugins.v2", "plugins.v3"])
def subtitle_package(request, monkeypatch):
    package_name = f"subtitle_bilingual_merge_{request.param.replace('.', '_')}"
    package = types.ModuleType(package_name)
    package.__path__ = [str(ROOT / request.param / "subtitlemanualupload")]
    monkeypatch.setitem(sys.modules, package_name, package)
    return package_name


def load_module(package_name, module_name):
    if module_name.startswith("auto_transfer."):
        root = Path(sys.modules[package_name].__path__[0])
        for subpackage, folder in (("auto_transfer", "auto_transfer"), ("online_subtitles", "online_subtitles")):
            full_name = f"{package_name}.{subpackage}"
            if full_name not in sys.modules:
                package = types.ModuleType(full_name)
                package.__path__ = [str(root / folder)]
                sys.modules[full_name] = package
    return importlib.import_module(f"{package_name}.{module_name}")


def write_srt(path: Path, entries):
    blocks = []
    for index, (start, end, text) in enumerate(entries, start=1):
        blocks.append(f"{index}\n{start} --> {end}\n{text}\n")
    path.write_text("\n".join(blocks), encoding="utf-8")


def test_srt_merge_pairs_overlaps_and_keeps_unmatched_lines(subtitle_package, tmp_path):
    pytest.importorskip("pysubs2")
    merger = load_module(subtitle_package, "matching.bilingual_merge")
    chinese = tmp_path / "chinese.srt"
    english = tmp_path / "english.srt"
    output = tmp_path / "merged.srt"
    write_srt(chinese, [
        ("00:00:01,000", "00:00:02,600", "你好\n下一行"),
        ("00:00:05,000", "00:00:06,000", "再见"),
    ])
    write_srt(english, [
        ("00:00:01,300", "00:00:02,300", "Hello\nnext line"),
        ("00:00:03,000", "00:00:03,500", "Unmatched English"),
    ])

    result = merger.merge_subtitle_files(chinese, english, output)

    import pysubs2

    merged = pysubs2.load(str(output), format_="srt", encoding="utf-8")
    assert result == {"paired": 1, "unmatched": 2, "events": 3}
    assert merged.events[0].start == 1000
    assert merged.events[0].end == 2600
    assert merged.events[0].plaintext == "你好\n下一行\nHello\nnext line"
    assert merged.events[1].plaintext == "Unmatched English"
    assert merged.events[2].plaintext == "再见"


def test_bilingual_merge_wraps_long_lines_and_preserves_source_marks(subtitle_package):
    layout = load_module(subtitle_package, "matching.subtitle_text_formatting")

    chinese = layout.normalize_subtitle_block(
        "这是一个用于验证字幕自动换行的很长中文句子，超过单行显示宽度后继续显示！！"
    )
    english = layout.normalize_subtitle_block(
        "This is a long English subtitle sentence that should wrap cleanly between words!!!"
    )
    formatted = f"{chinese}\n{english}"

    lines = formatted.splitlines()
    assert len(lines) >= 4
    assert all(layout._display_width(line) <= layout.MAX_SUBTITLE_LINE_WIDTH for line in lines)
    assert "，" in formatted
    assert "！！" in formatted
    assert "!!!" in formatted
    assert "This is" in formatted
    assert "Thisis" not in formatted
    assert not any(line.startswith(tuple("，。！？、；：,.!?;:")) for line in lines)


@pytest.mark.parametrize("output_format", ["srt", "ass"])
def test_long_bilingual_merge_wraps_without_changing_source_punctuation(
    subtitle_package, tmp_path, output_format
):
    pytest.importorskip("pysubs2")
    merger = load_module(subtitle_package, "matching.bilingual_merge")
    layout = load_module(subtitle_package, "matching.subtitle_text_formatting")
    chinese_text = "你到底在做什么？这句话很长，需要自动换行继续显示！！"
    english_text = "What on earth are you doing right now? This sentence should wrap between complete words!!!"
    chinese = tmp_path / "chinese.srt"
    english = tmp_path / "english.srt"
    output = tmp_path / f"merged.{output_format}"
    write_srt(chinese, [("00:00:01,000", "00:00:06,000", chinese_text)])
    write_srt(english, [("00:00:01,000", "00:00:06,000", english_text)])

    result = merger.merge_subtitle_files(chinese, english, output)

    import pysubs2

    merged = pysubs2.load(str(output), format_=output_format, encoding="utf-8")
    assert result == {"paired": 1, "unmatched": 0, "events": 1 if output_format == "srt" else 2}
    if output_format == "srt":
        assert merged.events[0].plaintext == (
            f"{layout.normalize_subtitle_block(chinese_text)}\n"
            f"{layout.normalize_subtitle_block(english_text)}"
        )
        rendered_blocks = [
            layout.normalize_subtitle_block(chinese_text),
            layout.normalize_subtitle_block(english_text),
        ]
    else:
        rendered_blocks = [event.plaintext for event in merged.events]
        assert rendered_blocks == [
            layout.normalize_subtitle_block(chinese_text),
            layout.normalize_subtitle_block(english_text),
        ]

    assert sum(block.count("？") for block in rendered_blocks) == chinese_text.count("？")
    assert sum(block.count("！！") for block in rendered_blocks) == chinese_text.count("！！")
    assert sum(block.count("?") for block in rendered_blocks) == english_text.count("?")
    assert sum(block.count("!!!") for block in rendered_blocks) == english_text.count("!!!")
    assert "".join(rendered_blocks[0].splitlines()) == chinese_text
    assert " ".join(rendered_blocks[1].splitlines()) == english_text
    assert all(
        layout._display_width(line) <= layout.MAX_SUBTITLE_LINE_WIDTH
        for block in rendered_blocks
        for line in block.splitlines()
    )


def test_ass_merge_keeps_each_source_timing_and_separate_style(subtitle_package, tmp_path):
    pytest.importorskip("pysubs2")
    merger = load_module(subtitle_package, "matching.bilingual_merge")
    chinese = tmp_path / "chinese.srt"
    english = tmp_path / "english.srt"
    output = tmp_path / "merged.ass"
    write_srt(chinese, [("00:00:01,000", "00:00:04,000", "中文整句")])
    write_srt(english, [
        ("00:00:01,100", "00:00:02,000", "English first"),
        ("00:00:02,000", "00:00:03,900", "English second"),
    ])

    result = merger.merge_subtitle_files(chinese, english, output)

    import pysubs2

    merged = pysubs2.load(str(output), format_="ass", encoding="utf-8")
    assert result == {"paired": 1, "unmatched": 1, "events": 3}
    assert merged.info["PlayResX"] == "1920"
    assert merged.styles["Chinese"].marginv > merged.styles["English"].marginv
    assert [(event.start, event.end, event.style) for event in merged.events] == [
        (1000, 4000, "Chinese"),
        (1100, 2000, "English"),
        (2000, 3900, "English"),
    ]
    assert merged.events[0].text == "中文整句"
    assert [event.text for event in merged.events[1:]] == ["English first", "English second"]


def test_srt_pairs_one_english_cue_and_keeps_following_split_line(subtitle_package, tmp_path):
    pytest.importorskip("pysubs2")
    merger = load_module(subtitle_package, "matching.bilingual_merge")
    chinese = tmp_path / "chinese.srt"
    english = tmp_path / "english.srt"
    output = tmp_path / "merged.srt"
    write_srt(chinese, [("00:00:01,000", "00:00:04,000", "中文整句")])
    write_srt(english, [
        ("00:00:01,100", "00:00:02,000", "English first"),
        ("00:00:02,000", "00:00:03,900", "English second"),
    ])

    result = merger.merge_subtitle_files(chinese, english, output)

    import pysubs2

    merged = pysubs2.load(str(output), format_="srt", encoding="utf-8")
    assert result == {"paired": 1, "unmatched": 1, "events": 2}
    assert (merged.events[0].start, merged.events[0].end) == (1000, 4000)
    assert merged.events[0].plaintext == "中文整句\nEnglish first"
    assert (merged.events[1].start, merged.events[1].end) == (2000, 3900)
    assert merged.events[1].plaintext == "English second"


def test_merge_rejects_subtitle_without_dialogue(subtitle_package, tmp_path):
    pytest.importorskip("pysubs2")
    merger = load_module(subtitle_package, "matching.bilingual_merge")
    empty = tmp_path / "empty.srt"
    english = tmp_path / "english.srt"
    write_srt(empty, [("00:00:01,000", "00:00:02,000", r"{\an8}")])
    write_srt(english, [("00:00:01,000", "00:00:02,000", "Hello")])

    with pytest.raises(ValueError, match="有效的文字和时间轴"):
        merger.merge_subtitle_files(empty, english, tmp_path / "merged.srt")


def test_tiny_boundary_overlap_remains_unmatched(subtitle_package, tmp_path):
    pytest.importorskip("pysubs2")
    merger = load_module(subtitle_package, "matching.bilingual_merge")
    chinese = tmp_path / "chinese.srt"
    english = tmp_path / "english.srt"
    write_srt(chinese, [("00:00:01,000", "00:00:02,000", "中文")])
    write_srt(english, [("00:00:01,990", "00:00:02,500", "English")])

    result = merger.merge_subtitle_files(chinese, english, tmp_path / "merged.srt")

    assert result == {"paired": 0, "unmatched": 2, "events": 2}


def test_auto_merge_expands_bilingual_preference_to_chinese_and_english(subtitle_package):
    candidates = load_module(subtitle_package, "auto_transfer.auto_transfer_candidates")
    owner = types.SimpleNamespace(
        _auto_merge_chinese_english=True,
        _auto_subtitle_language_fallback=False,
        _auto_subtitle_language_priority=["chi&eng"],
        _auto_subtitle_language_strict=False,
    )

    assert candidates.auto_transfer_language_priority(owner) == ["chi&eng", "chi", "cht", "eng"]
    assert candidates.fallback_languages(owner) == ["chi&eng", "chi", "cht", "eng"]
    assert candidates.auto_transfer_required_languages(owner) == ["chi&eng", "chi", "cht", "eng"]


def test_auto_merge_stays_off_when_existing_config_has_no_flag(subtitle_package):
    candidates = load_module(subtitle_package, "auto_transfer.auto_transfer_candidates")
    owner = types.SimpleNamespace(
        _auto_subtitle_language_fallback=False,
        _auto_subtitle_language_priority=["chi&eng"],
    )

    assert candidates.fallback_languages(owner) == []
    assert candidates.auto_transfer_language_priority(owner) == ["chi&eng"]


def test_auto_merge_config_defaults_off_and_round_trips(sup_modules):
    schema = sup_modules.load("config.config_schema")
    runtime = sup_modules.load("config.config_runtime")
    assert schema.normalize_plugin_config({})["auto_merge_chinese_english"] is False
    owner = types.SimpleNamespace()
    runtime.apply_runtime_config(owner, schema.normalize_plugin_config({"auto_merge_chinese_english": True}))

    assert owner._auto_merge_chinese_english is True
    assert runtime.build_save_config_payload(owner)["auto_merge_chinese_english"] is True


def test_merge_preview_api_adds_merged_subtitle_to_existing_session(subtitle_package, tmp_path, monkeypatch):
    logger_module = types.ModuleType("app.sdk.logging")
    logger_module.logger = types.SimpleNamespace(info=lambda *args: None, warning=lambda *args: None)
    legacy_logger_module = types.ModuleType("app.log")
    legacy_logger_module.logger = logger_module.logger
    sdk_package = types.ModuleType("app.sdk")
    sdk_package.__path__ = []
    app_package = types.ModuleType("app")
    app_package.__path__ = []
    monkeypatch.setitem(sys.modules, "app", app_package)
    monkeypatch.setitem(sys.modules, "app.sdk", sdk_package)
    monkeypatch.setitem(sys.modules, "app.sdk.logging", logger_module)
    monkeypatch.setitem(sys.modules, "app.log", legacy_logger_module)
    catalog_package = types.ModuleType(f"{subtitle_package}.catalog")
    catalog_package.__path__ = [str(Path(sys.modules[subtitle_package].__path__[0]) / "catalog")]
    target_resolver = types.ModuleType(f"{subtitle_package}.catalog.target_resolver")
    target_resolver.auto_fill_missing_targets = lambda *args, **kwargs: None
    target_resolver.suggest_target = lambda *args, **kwargs: None
    monkeypatch.setitem(sys.modules, f"{subtitle_package}.catalog", catalog_package)
    monkeypatch.setitem(sys.modules, f"{subtitle_package}.catalog.target_resolver", target_resolver)
    api_module = load_module(subtitle_package, "api.upload_api")
    session_dir = tmp_path / "sessions" / "session-one"
    session_dir.mkdir(parents=True)
    chinese = session_dir / "chinese.srt"
    english = session_dir / "english.srt"
    write_srt(chinese, [("00:00:01,000", "00:00:02,000", "你好")])
    write_srt(english, [("00:00:01,000", "00:00:02,000", "Hello")])
    payload = {
        "targets": [{"id": "episode-one", "basename": "Episode.01", "media_type": "tv"}],
        "uploads": [
            {"upload_id": "zh", "source_name": "Show.chi.srt", "stored_path": str(chinese), "ext": ".srt"},
            {"upload_id": "en", "source_name": "Show.eng.srt", "stored_path": str(english), "ext": ".srt"},
        ],
    }
    persisted = {}
    services = types.SimpleNamespace()
    services.upload_session = lambda: types.SimpleNamespace(
        load_session=lambda session_id, normalize_text: (session_dir, persisted[session_id]),
        write_session=lambda session_id, updated: persisted.__setitem__(session_id, updated),
    )
    services.writer = lambda: types.SimpleNamespace(build_destination_name=lambda target, item:
        f"{target['basename']}.中英双语.zh-CN{item['ext']}")
    services.target_resolver = lambda: types.SimpleNamespace(target_from_entry=lambda entry: entry)
    persisted["session-one"] = payload
    owner = types.SimpleNamespace(
        services=services,
        _normalize_text=lambda value: str(value or "").strip(),
        _normalize_language_suffix=lambda value: str(value or "und").lower(),
        _hash_text=lambda value: __import__("hashlib").sha256(value.encode()).hexdigest(),
        _brief_ids=lambda values: ",".join(map(str, values)),
        _extract_episode_hint=lambda *_: None,
        _detect_language_profile=lambda name, raw: (
            {"suffix": "chi", "label": "中文"} if ".chi." in name.lower()
            else {"suffix": "eng", "label": "英文"}
        ),
        _ok=lambda data, message="ok": {"success": True, "data": data, "message": message},
    )
    api = api_module.UploadApi(owner)

    class FakeRequest:
        async def json(self):
            return {
                "session_id": "session-one",
                "chinese_upload_id": "zh",
                "english_upload_id": "en",
                "target_id": "episode-one",
                "output_format": ".srt",
            }

    import asyncio
    result = asyncio.run(api.merge_bilingual_subtitles(FakeRequest()))

    assert result["data"]["item"]["language_suffix"] == "chi&eng"
    assert result["data"]["item"]["output_name"] == "Episode.01.中英双语.zh-CN.srt"
    assert len(persisted["session-one"]["uploads"]) == 3
    assert Path(persisted["session-one"]["uploads"][-1]["stored_path"]).exists()


def test_auto_transfer_merges_separate_chinese_and_english_candidates(workflow, tmp_path):
    workflow.owner._auto_merge_chinese_english = True
    workflow.owner._auto_subtitle_language_priority = ["chi&eng"]
    workflow.owner._auto_subtitle_language_fallback = False
    workflow.online.search.return_value = {"results": [
        {"provider": "assrt", "result_id": "zh", "title": "Show 中文", "score": 95, "downloadable": True},
        {"provider": "assrt", "result_id": "en", "title": "Show 英文", "score": 94, "downloadable": True},
    ]}

    def download(selected):
        result_id = selected[0]["result_id"]
        if result_id == "zh":
            return [{
                "provider": "assrt",
                "source_name": "Show.S01E01.chi.srt",
                "content": "1\n00:00:01,000 --> 00:00:02,000\n你好。\n".encode(),
                "result": selected[0],
            }]
        return [{
            "provider": "opensubtitles",
            "source_name": "Show.S01E01.eng.srt",
            "content": b"1\n00:00:01,100 --> 00:00:02,100\nHello.\n",
            "result": selected[0],
        }]

    workflow.online.download.side_effect = download
    result = workflow.processor.process_entry(entry_for(tmp_path))

    assert result["status"] == "written", result
    assert result["written_count"] == 1
    output_path = Path(result["written"][0]["output_path"])
    assert output_path.suffix == ".ass"
    assert output_path.exists()
    output_text = output_path.read_text(encoding="utf-8")
    assert "你好。" in output_text
    assert "Hello." in output_text


def test_auto_merge_does_not_write_only_one_language(workflow, tmp_path):
    workflow.owner._auto_merge_chinese_english = True
    workflow.owner._auto_subtitle_language_priority = ["chi&eng"]
    workflow.online.search.return_value = {"results": [
        {"provider": "assrt", "result_id": "en", "title": "Show 英文", "score": 95, "downloadable": True},
    ]}
    workflow.online.download.side_effect = lambda selected: [{
        "provider": "assrt",
        "source_name": "Show.S01E01.eng.srt",
        "content": b"1\n00:00:01,000 --> 00:00:02,000\nHello.\n",
        "result": selected[0],
    }]

    result = workflow.processor.process_entry(entry_for(tmp_path))

    assert result["status"] == "failed"
    assert not list(tmp_path.glob("*.srt"))


def test_auto_merge_pairs_chinese_and_english_from_one_download_package(workflow, tmp_path):
    workflow.owner._auto_merge_chinese_english = True
    workflow.owner._auto_subtitle_language_priority = ["chi&eng"]
    workflow.owner._auto_subtitle_language_fallback = False
    workflow.online.search.return_value = {"results": [
        {"provider": "assrt", "result_id": "zip", "title": "Show 双语压缩包", "score": 95, "downloadable": True},
    ]}
    workflow.online.download.side_effect = lambda selected: [{
        "provider": "assrt",
        "source_name": "Show.S01E01.zip",
        "content": subtitle_zip(languages=("chi", "eng")),
        "result": selected[0],
    }]

    result = workflow.processor.process_entry(entry_for(tmp_path))

    assert result["status"] == "written", result
    assert result["written_count"] == 1
    output_path = Path(result["written"][0]["output_path"])
    assert output_path.suffix == ".ass"
    assert output_path.exists()
    assert "Style: Chinese," in output_path.read_text(encoding="utf-8")

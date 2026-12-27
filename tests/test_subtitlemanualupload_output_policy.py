from __future__ import annotations

import io
import zipfile
from pathlib import Path
from unittest.mock import Mock

import pytest

from test_subtitlemanualupload_language_workflow import entry_for, serve_zip, workflow  # noqa: F401
from test_subtitlemanualupload_sup import IDX_CONTENT, SUP_CONTENT, VOBSUB_CONTENT, StubHttpException, sup_modules  # noqa: F401


def expected_output_suffix(suffix):
    normalized = suffix.lower().removesuffix(".default")
    default = ".default" if suffix.lower().endswith(".default") else ""
    normalized = normalized.replace("chs&", "chi&")
    labels = {
        "chi&eng": "中英双语.zh-CN",
        "chi&jp": "中日双语.zh-CN",
        "chi&kr": "中韩双语.zh-CN",
        "cht&eng": "中英双语.zh-TW",
    }
    return f"{labels.get(normalized, normalized)}{default}"


def subtitle_pack(names):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for name in names:
            dialogue = "這是繁體字幕，請確認轉換結果。"
            if "eng" in name:
                dialogue += "\nHello there."
            text = f"1\n00:00:01,000 --> 00:00:02,000\n{dialogue}\n"
            if name.endswith(".ass"):
                dialogue = dialogue.replace("\n", r"\N")
                text = "[Script Info]\n[Events]\n" + f"Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,{dialogue}\n"
            archive.writestr(name, text)
    return output.getvalue()


def enable_conversion(workflow):
    workflow.owner._traditional_to_simplified = True
    workflow.owner._subtitle_writer()._convert_subtitle_file_to_simplified = (
        workflow.modules.load("matching.tongwen").convert_subtitle_file_to_simplified
    )


@pytest.mark.parametrize("source", ["upload", "online"])
@pytest.mark.parametrize("suffix", ["chs", "chs&eng", "chs&jp", "chi&eng", "chi.default", "chs&eng.default"])
def test_explicit_suffix_survives_session_apply_and_conversion(workflow, tmp_path, source, suffix):
    enable_conversion(workflow)
    workflow.owner._auto_default_subtitle = True
    entry = entry_for(tmp_path)
    session_id = "manual-session"
    session_dir = workflow.upload.get_session_root() / session_id
    session_dir.mkdir()
    uploads = workflow.upload.extract_subtitle_files(
        "Show.cht&eng.srt", "1\n00:00:01,000 --> 00:00:02,000\n這是繁體字幕\nHello there.\n".encode(), session_dir,
    )
    workflow.upload.write_session(session_id, {"uploads": uploads, "targets": [entry], "source": source})
    writer = workflow.owner._subtitle_writer()
    writer._session_loader = lambda sid: workflow.upload.load_session(sid, normalize_text=workflow.owner._normalize_text)
    item = {"upload_id": uploads[0]["upload_id"], "target_id": entry["id"], "ext": ".srt", "language_suffix": suffix}

    preview_name = writer.build_destination_name(entry, item)
    result, _ = writer.apply_upload_session(session_id=session_id, items=[item], locked_skipped=[])

    expected = f"Show.S01E01.{expected_output_suffix(suffix)}.srt"
    assert preview_name == expected
    assert result["count"] == 1
    assert result["written"][0]["output_name"] == expected
    assert "这是繁体字幕" in (tmp_path / expected).read_text(encoding="utf-8")
    assert list(tmp_path.glob("*.srt")) == [tmp_path / expected]


@pytest.mark.parametrize("simplify", [False, True])
@pytest.mark.parametrize("traditional_only", [False, True])
@pytest.mark.parametrize("strict", [False, True])
def test_chinese_all_selects_one_format_per_output_language(workflow, tmp_path, simplify, traditional_only, strict):
    workflow.owner._auto_multi_subtitle_mode = "chinese_all"
    workflow.owner._auto_subtitle_language_strict = strict
    workflow.owner._auto_subtitle_language_priority = ["chi&eng", "chi", "cht"]
    if simplify:
        enable_conversion(workflow)
    scripts = ["cht"] if traditional_only else ["chi", "cht"]
    names = [f"Show.S01E01.{script}{pair}.{ext}" for script in scripts for pair in ("", "&eng") for ext in ("srt", "ass")]
    names.append("Show.S01E01.chi&jp.ass")
    serve_zip(workflow, subtitle_pack(names))

    result = workflow.processor.process_entry(entry_for(tmp_path))

    expected_scripts = ["chi"] if simplify else scripts
    expected = {
        f"Show.S01E01.{expected_output_suffix(f'{script}{pair}')}.ass"
        for script in expected_scripts
        for pair in ("", "&eng")
    }
    assert result["status"] == "written", result
    assert {path.name for path in tmp_path.glob("*.ass")} == expected
    assert list(tmp_path.glob("*.srt")) == []
    for path in tmp_path.glob("*.ass"):
        assert ("这是繁体字幕" if simplify else "這是繁體字幕") in path.read_text(encoding="utf-8")
    workflow.ai.assert_not_called()


def test_simplified_source_precedes_converted_bilingual_format(workflow, tmp_path):
    enable_conversion(workflow)
    workflow.owner._auto_multi_subtitle_mode = "chinese_all"
    serve_zip(workflow, subtitle_pack(["Show.S01E01.cht&eng.ass", "Show.S01E01.chi&eng.srt"]))

    result = workflow.processor.process_entry(entry_for(tmp_path))

    assert result["status"] == "written", result
    assert list(tmp_path.glob("*.ass")) == []
    assert [path.name for path in tmp_path.glob("*.srt")] == ["Show.S01E01.中英双语.zh-CN.srt"]


def test_issue20_four_bilingual_variants_become_one(workflow, tmp_path):
    enable_conversion(workflow)
    workflow.owner._auto_multi_subtitle_mode = "chinese_all"
    workflow.owner._auto_subtitle_language_priority = ["chi&eng", "chi", "cht", "eng"]
    serve_zip(workflow, subtitle_pack([
        f"Show.S01E01.{script}&eng.{ext}" for script in ("chi", "cht") for ext in ("ass", "srt")
    ]))

    result = workflow.processor.process_entry(entry_for(tmp_path))

    assert result["status"] == "written", result
    assert [path.name for path in tmp_path.glob("*.ass")] == ["Show.S01E01.中英双语.zh-CN.ass"]
    assert list(tmp_path.glob("*.srt")) == []


def test_multi_mode_requires_bilingual_separately_for_each_episode(workflow, tmp_path):
    workflow.owner._auto_multi_subtitle_mode = "chinese_all"
    workflow.owner._auto_subtitle_language_priority = ["chi&eng", "chi"]
    serve_zip(workflow, subtitle_pack([
        "Show.S01E01.chi&eng.srt", "Show.S01E01.chi.srt", "Show.S01E02.chi.srt",
    ]))

    result = workflow.season.search_write_package([entry_for(tmp_path, 1), entry_for(tmp_path, 2)])

    assert result["status"] == "written", result
    assert result["coverage_complete"] is False
    assert result["missing_target_ids"] == ["e2"]
    assert {path.name for path in tmp_path.glob("*.srt")} == {"Show.S01E01.中英双语.zh-CN.srt", "Show.S01E01.chi.srt"}
    workflow.ai.assert_not_called()


def test_all_mode_retains_explicit_format_variants(workflow, tmp_path):
    workflow.owner._auto_multi_subtitle_mode = "all"
    serve_zip(workflow, subtitle_pack(["Show.S01E01.chi&eng.ass", "Show.S01E01.chi&eng.srt"]))

    result = workflow.processor.process_entry(entry_for(tmp_path))

    assert result["status"] == "written", result
    assert (tmp_path / "Show.S01E01.中英双语.zh-CN.ass").is_file()
    assert (tmp_path / "Show.S01E01.中英双语.zh-CN.srt").is_file()


def test_chinese_all_respects_format_preference(workflow, tmp_path):
    workflow.owner._auto_multi_subtitle_mode = "chinese_all"
    workflow.owner._auto_subtitle_format_priority = [".srt", ".ass"]
    serve_zip(workflow, subtitle_pack(["Show.S01E01.chi&eng.ass", "Show.S01E01.chi&eng.srt"]))

    result = workflow.processor.process_entry(entry_for(tmp_path))

    assert result["status"] == "written", result
    assert list(tmp_path.glob("*.ass")) == []
    assert (tmp_path / "Show.S01E01.中英双语.zh-CN.srt").is_file()


@pytest.mark.parametrize("files", [{"sup": SUP_CONTENT}, {"idx": IDX_CONTENT, "sub": VOBSUB_CONTENT}])
def test_chinese_all_does_not_relabel_bitmap_or_drop_vobsub_pair(workflow, tmp_path, files):
    enable_conversion(workflow)
    workflow.owner._auto_multi_subtitle_mode = "chinese_all"
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for ext, content in files.items():
            archive.writestr(f"Show.S01E01.cht&eng.{ext}", content)
    serve_zip(workflow, output.getvalue())

    result = workflow.processor.process_entry(entry_for(tmp_path))

    assert result["status"] == "written", result
    for ext, content in files.items():
        assert (tmp_path / f"Show.S01E01.中英双语.zh-TW.{ext}").read_bytes() == content
        assert not (tmp_path / f"Show.S01E01.中英双语.zh-CN.{ext}").exists()
    workflow.ai.assert_not_called()


def test_preserved_suffix_still_sanitizes_untrusted_input(workflow, tmp_path):
    writer = workflow.owner._subtitle_writer()
    entry = entry_for(tmp_path)

    name = writer.build_destination_name(entry, {"language_suffix": "../CHS&ENG\\bad", "ext": ".srt"})

    assert Path(name).name == name
    assert "/" not in name and "\\" not in name


def test_duplicate_explicit_suffix_rejected_before_writing(workflow, tmp_path):
    entry = entry_for(tmp_path)
    writer = workflow.owner._subtitle_writer()
    session = tmp_path / "duplicate-session"
    session.mkdir()
    uploads = workflow.upload.extract_subtitle_files("Show.chi.srt", b"1\n00:00:01,000 --> 00:00:02,000\nHello\n", session)
    item = {"upload_id": uploads[0]["upload_id"], "target_id": entry["id"], "ext": ".srt", "language_suffix": "chs&eng"}

    with pytest.raises(StubHttpException, match="重复映射"):
        writer.build_write_operations([item, dict(item)], {upload["upload_id"]: upload for upload in uploads}, {entry["id"]: entry})
    assert list(tmp_path.glob("*.srt")) == []


def auto_write_with_ai_result(workflow, session, entries, names, ai_result):
    owner = workflow.owner
    owner._auto_subtitle_language_priority = ["chi", "eng"]
    owner._auto_subtitle_language_strict = False
    owner._auto_multi_subtitle_mode = "all"
    session.mkdir()
    uploads = workflow.upload.extract_subtitle_files("Show.zip", subtitle_pack(names), session)
    module = workflow.modules.load("auto_transfer.auto_transfer_write")
    strategy = module.AutoTransferWriteStrategy(owner, collaborators=module.AutoTransferWriteCollaborators(
        target_from_entry=lambda entry: entry,
        detect_language_profile=lambda name, raw: workflow.modules.language.detect_language_profile(
            name, raw, workflow.modules.formats.SUBTITLE_EXTS,
        ),
        write_operations_to_disk=owner._subtitle_writer().write_operations_to_disk,
        prepare_online_ai_subtitle_overrides=lambda **kwargs: (
            [], [{"target_id": entry["id"]} for entry in kwargs["target_entries"]],
        ),
        submit_autosub_for_entries=Mock(return_value=ai_result),
        select_subtitle_items=lambda *args: strategy.select_subtitle_items(*args),
    ))
    return strategy.write_prepared_uploads_for_entries(
        target_entries=entries, prepared_uploads=uploads, session_dir=session,
    )


@pytest.mark.parametrize("outcome,status,reason_code", [
    ("failed", "failed", "ai_submit_failed"),
    ("skipped", "skipped", "ai_skipped"),
    ("empty", "failed", "ai_submit_failed"),
    ("added", "written", ""),
])
def test_auto_write_reports_ai_submission_outcome(workflow, tmp_path, outcome, status, reason_code):
    entry = entry_for(tmp_path)
    ai_result = {} if outcome == "empty" else {outcome: [{"path": entry["path"], "reason": "测试提交结果"}]}

    result = auto_write_with_ai_result(
        workflow, tmp_path / "session", [entry], ["Show.S01E01.eng.srt"], ai_result,
    )

    assert result["status"] == status
    assert result["reason_code"] == reason_code
    assert result["completed_count"] == (1 if outcome == "added" else 0)
    assert result["missing_target_ids"] == ([] if outcome == "added" else ["e1"])
    assert result["coverage_complete"] is (outcome == "added")
    if outcome == "failed":
        assert "测试提交结果" in result["reason"]
    assert list(tmp_path.glob("*.srt")) == []


def test_auto_write_coverage_counts_each_target_once(workflow, tmp_path):
    entries = [entry_for(tmp_path, 1), entry_for(tmp_path, 2)]
    ai_result = {
        "added": [{"path": entries[0]["path"]}],
        "failed": [{"path": entries[1]["path"], "reason": "提交失败"}],
    }

    result = auto_write_with_ai_result(workflow, tmp_path / "session", entries, [
        "Show.S01E01.chi.srt", "Show.S01E01.eng.srt", "Show.S01E02.eng.srt",
    ], ai_result)

    assert result["status"] == "written"
    assert result["written_count"] == result["ai_count"] == result["completed_count"] == 1
    assert result["missing_target_ids"] == ["e2"]
    assert result["coverage_complete"] is False
    assert (tmp_path / "Show.S01E01.chi.srt").is_file()

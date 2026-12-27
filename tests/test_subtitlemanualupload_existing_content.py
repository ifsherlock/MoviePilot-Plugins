from pathlib import Path
from unittest.mock import Mock

import pytest

from test_subtitlemanualupload_language_workflow import entry_for, serve_zip, subtitle_zip, workflow  # noqa: F401
from test_subtitlemanualupload_sup import IDX_CONTENT, VOBSUB_CONTENT, make_vobsub_uploads, sup_modules  # noqa: F401


TEXT = "1\n00:00:01,000 --> 00:00:02,000\n这是字幕。\nHello there.\n".encode()


def existing(entry, suffix, content):
    path = Path(entry["path"]).with_suffix(suffix)
    path.write_bytes(content)
    entry.setdefault("subtitles", []).append({"path": str(path), "size": len(content), "language_suffix": "chi"})
    return path


def watch_refresh(workflow):
    refresh = Mock()
    workflow.owner._emby_refresh_after_subtitle_write = True
    workflow.owner.services.emby_refresh = lambda: refresh
    return refresh.refresh_for_videos


def test_duplicate_stops_after_first_package_without_write_or_refresh(workflow, tmp_path):
    entry = entry_for(tmp_path)
    original = existing(entry, ".chs.srt", TEXT)
    refresh = watch_refresh(workflow)
    serve_zip(workflow, subtitle_zip(), ("Show 双语 A", "Show 双语 B"))

    result = workflow.processor.process_entry(entry)

    assert result["status"] == "skipped" and result["reason_code"] == "already_exists"
    assert result["skipped_target_ids"] == [entry["id"]]
    assert result["written_count"] == 0 and result["written_by_target"] == {}
    assert set(tmp_path.glob("Show.*")) == {Path(entry["path"]), original}
    workflow.online.download.assert_called_once()
    workflow.ai.assert_not_called()
    workflow.owner._remove_ext_marks.assert_not_called()
    workflow.owner._invalidate_match_history_cache.assert_not_called()
    workflow.owner.services.subtitle_inventory().invalidate_directory.assert_not_called()
    refresh.assert_not_called()


def test_season_only_writes_changed_episode_and_checks_size_first(workflow, tmp_path, monkeypatch):
    entries = [entry_for(tmp_path, number) for number in (1, 2)]
    existing(entries[0], ".chs.srt", TEXT)
    different_size = existing(entries[1], ".old.srt", TEXT + b"!")
    existing(entries[1], ".chs.srt", TEXT[:-1] + b"!")
    refresh = watch_refresh(workflow)
    serve_zip(workflow, subtitle_zip(episodes=(1, 2)))
    original_open = Path.open

    def guarded_open(path, *args, **kwargs):
        assert path != different_size, "size mismatch should not read file contents"
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", guarded_open)
    result = workflow.season.search_write_package(entries)

    assert result["status"] == "written" and result["written_count"] == 1
    assert result["skipped_target_ids"] == ["e1"]
    assert list(result["written_by_target"]) == ["e2"]
    assert result["written_by_target"]["e2"]["output_name"] == "Show.S01E02.中英双语.zh-CN.srt"
    assert result["coverage_complete"] and result["completed_count"] == 2
    assert result["missing_target_ids"] == []
    assert not (tmp_path / "Show.S01E01.中英双语.zh-CN.srt").exists()
    assert (tmp_path / "Show.S01E02.中英双语.zh-CN.srt").read_bytes() == TEXT
    refresh.assert_called_once_with([entries[1]])


def test_only_final_output_counts_and_manual_write_is_unchanged(workflow, tmp_path):
    entry = entry_for(tmp_path)
    original = existing(entry, ".old.srt", TEXT)
    writer = workflow.owner._subtitle_writer()
    workflow.owner._traditional_to_simplified = True
    converted = TEXT + b"simplified\n"
    writer._convert_subtitle_file_to_simplified = lambda src, dst: bool(dst.write_bytes(src.read_bytes() + b"simplified\n"))
    serve_zip(workflow, subtitle_zip())

    # Same input, different final output: keep the converted file.
    result = workflow.processor.process_entry(entry)
    destination = tmp_path / "Show.S01E01.中英双语.zh-CN.srt"
    assert result["status"] == "written" and destination.read_bytes() == converted
    destination.unlink()
    original.write_bytes(converted)
    entry["subtitles"][0]["size"] = len(converted)

    result = workflow.processor.process_entry(entry)
    assert result["reason_code"] == "already_exists" and not destination.exists()
    assert result["simplified_count"] == 0

    session = tmp_path / "manual"
    session.mkdir()
    upload = workflow.upload.extract_subtitle_files("Show.chi.eng.srt", TEXT, session)[0]
    item = {"upload_id": upload["upload_id"], "target_id": entry["id"], "language_suffix": "chi&eng"}
    operations = writer.build_write_operations([item], {upload["upload_id"]: upload}, {entry["id"]: entry})
    written, _, _ = writer.write_operations_to_disk(session_dir=session, operations=operations, fix_timeline=True)
    assert len(written) == 1 and destination.read_bytes() == original.read_bytes()


@pytest.mark.parametrize("case", ["pair", "different_stems", "different_bytes", "missing_half", "protected_half"])
def test_vobsub_is_kept_or_written_as_one_pair(workflow, tmp_path, case):
    entry = entry_for(tmp_path)
    writer = workflow.owner._subtitle_writer()
    uploads = make_vobsub_uploads(tmp_path)
    item = {"upload_id": "sub", "target_id": entry["id"], "language_suffix": "chi"}
    operations = writer.build_write_operations([item], uploads, {entry["id"]: entry})
    existing(entry, ".chi.idx" if case == "protected_half" else ".old.idx", IDX_CONTENT)
    if case not in {"missing_half", "protected_half"}:
        content = VOBSUB_CONTENT[:-1] + b"!" if case == "different_bytes" else VOBSUB_CONTENT
        existing(entry, ".other.sub" if case == "different_stems" else ".old.sub", content)
    written, _, _ = writer.write_operations_to_disk(
        session_dir=tmp_path, operations=operations, auto_targets={entry["id"]: entry},
        preserve_existing=case == "protected_half",
    )
    if case in {"pair", "protected_half"}:
        assert not written and all(op.get("already_exists") for op in operations)
        assert not (tmp_path / "Show.S01E01.chi.sub").exists()
    else:
        assert len(written) == 2
        assert (tmp_path / "Show.S01E01.chi.idx").read_bytes() == IDX_CONTENT
        assert (tmp_path / "Show.S01E01.chi.sub").read_bytes() == VOBSUB_CONTENT


def test_no_ai_for_duplicate_target_in_multi_mode(workflow, tmp_path):
    entry = entry_for(tmp_path)
    existing(entry, ".chs.srt", TEXT)
    workflow.owner._auto_subtitle_language_strict = False
    workflow.owner._auto_subtitle_language_priority = ["chi", "eng"]
    workflow.owner._auto_multi_subtitle_mode = "all"
    serve_zip(workflow, subtitle_zip(languages=("chi", "eng")))
    result = workflow.processor.search_write_subtitle(entry)
    assert result["reason_code"] == "already_exists" and result["ai_count"] == 0
    workflow.ai.assert_not_called()


def test_one_new_and_one_duplicate_for_same_target_counts_as_written(workflow, tmp_path):
    entry = entry_for(tmp_path)
    existing(entry, ".old.srt", TEXT)
    workflow.owner._auto_multi_subtitle_mode = "all"
    workflow.owner._auto_subtitle_language_priority = ["chi&eng", "chi"]
    serve_zip(workflow, subtitle_zip(languages=("chi.eng", "chi")))
    original_fix = workflow.owner._run_timeline_fix

    def adjust_one(**kwargs):
        result = original_fix(**kwargs)
        if workflow.owner._run_timeline_fix.call_count == 2:
            kwargs["output_path"].write_bytes(TEXT + b"changed")
        return result

    workflow.owner._run_timeline_fix = Mock(side_effect=adjust_one)
    result = workflow.season.search_write_package([entry])
    assert result["status"] == "written" and result["skipped_target_ids"] == []
    assert result["written_count"] == result["completed_count"] == 1
    assert Path(result["written_by_target"]["e1"]["output_path"]).read_bytes() == TEXT + b"changed"


def test_missing_episode_remains_pending_when_only_match_is_duplicate(workflow, tmp_path):
    entries = [entry_for(tmp_path, number) for number in (1, 2)]
    existing(entries[0], ".old.srt", TEXT)
    serve_zip(workflow, subtitle_zip(episodes=(1,)))
    result = workflow.season.search_write_package(entries)
    assert result["skipped_target_ids"] == ["e1"] and result["missing_target_ids"] == ["e2"]
    assert result["completed_count"] == 1 and not result["coverage_complete"]
    assert result["written_count"] == 0 and result["reason_code"] == "already_exists"


@pytest.mark.parametrize("from_cache", [False, True])
def test_season_group_does_not_redownload_or_misattribute_existing_episode(workflow, tmp_path, from_cache):
    entries = [entry_for(tmp_path, n) for n in (1, 2)]
    existing(entries[0], ".简中英双语.zh-CN.srt", TEXT)
    serve_zip(workflow, subtitle_zip(episodes=(1, 2)))
    if from_cache:
        workflow.season.search_write_package(entries)
        (tmp_path / "Show.S01E02.中英双语.zh-CN.srt").unlink()
    result = workflow.season.process_group(entries)
    assert result["e1"]["reason_code"] == "already_exists" and result["e1"]["written_count"] == 0
    assert result["e2"]["written"][0]["output_name"] == "Show.S01E02.中英双语.zh-CN.srt"
    workflow.online.download.assert_called_once()
    workflow.online.search.assert_called_once()

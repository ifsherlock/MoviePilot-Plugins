from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from test_subtitlemanualupload_sup import StubHttpException, make_bitmap_writer, make_target, sup_modules  # noqa: F401


@pytest.fixture
def batch(sup_modules, tmp_path):
    writer, owner, convert = make_bitmap_writer(sup_modules, tmp_path)
    owner._traditional_to_simplified = False
    owner._timeline_result_blocks_auto_write = sup_modules.writer.timeline_result_blocks_auto_write
    owner._timeline_rejection_message = sup_modules.writer.timeline_rejection_message
    owner._emby_refresh_after_subtitle_write = True
    refresh = Mock()
    owner.services.emby_refresh = lambda: refresh
    session = tmp_path / "session"
    session.mkdir()
    uploads, targets, items, destinations = {}, {}, [], {}
    for name in ("S01E01", "S01E02", "S01E03"):
        target = make_target(tmp_path, name)
        targets[name] = target
        source = session / f"{name}.srt"
        source.write_text(f"1\n00:00:01,000 --> 00:00:02,000\n原軸 {name}\n", encoding="utf-8")
        uploads[name] = dict(upload_id=name, stored_path=str(source), source_name=source.name, ext=".srt")
        items.append(dict(upload_id=name, target_id=name, language_suffix="chi.default", ext=".srt"))
        destinations[name] = Path(target["path"]).with_suffix(".chi.default.srt")
    writer._session_loader.return_value = session, dict(uploads=list(uploads.values()), targets=list(targets.values()))

    def align(*, video_path, output_path, **kwargs):
        output_path.write_bytes(b"SHIFTED")
        ep = video_path.stem
        return sup_modules.timeline.TimelineFixResult(
            enabled=True, applied=ep != "S01E01", base="audio:webrtc", reason="test", offset_seconds=5,
            scale_factor=1, score=0.5, confidence="low" if ep == "S01E01" else "high",
            risk_flags=["ambiguous_peak"] if ep == "S01E02" else [],
        )

    owner._run_timeline_fix = align
    return SimpleNamespace(writer=writer, owner=owner, convert=convert, refresh=refresh, session=session,
                           uploads=uploads, targets=targets, items=items, dest=destinations)


def test_manual_batch_preserves_original_when_new_and_protects_existing(batch):
    d = batch.dest
    d["S01E01"].write_bytes(b"existing")
    locked = [{"target_id": "S01E04", "reason": "目标已锁定"}]
    result, message = batch.writer.apply_upload_session(
        session_id="test", items=batch.items, locked_skipped=locked, fix_timeline=True,
    )
    assert result["count"] == 2
    assert "智能调轴 1 个" in message and "低可信保留原轴 1 个" in message and "跳过同名字幕 1 个" in message
    assert d["S01E01"].read_bytes() == b"existing"
    assert "原軸 S01E02" in d["S01E02"].read_text(encoding="utf-8")
    assert d["S01E03"].read_bytes() == b"SHIFTED"
    assert not list(d["S01E01"].parent.glob("*.mp-timeline-bk"))
    assert result["skipped"][0] == locked[0]
    assert result["skipped"][1]["target_id"] == "S01E01" and "同名" in result["skipped"][1]["reason"]
    timeline = result["written"][0]["timeline"]
    assert timeline["kept_original"] and not timeline["applied"] and timeline["risk_flags"] == ["ambiguous_peak"]
    assert [t["id"] for t in batch.refresh.refresh_for_videos.call_args.args[0]] == ["S01E02", "S01E03"]
    assert not batch.session.exists()


def test_history_batch_skips_uncertain_even_if_destination_name_changes(batch):
    ops = batch.writer.build_write_operations(batch.items, batch.uploads, batch.targets)
    for op in ops:
        path = op["destination_path"]
        if op is ops[0]:
            path = path.with_suffix(".original.srt")
        path.write_bytes(b"EXISTING")
        op["source_path"] = path
    batch.writer.run_existing_timeline_fix(batch.session, ops)
    assert not batch.dest["S01E01"].exists()
    assert ops[0]["source_path"].read_bytes() == batch.dest["S01E02"].read_bytes() == b"EXISTING"
    assert batch.dest["S01E03"].read_bytes() == b"SHIFTED"
    assert [p.name for p in batch.dest["S01E01"].parent.glob("*.mp-timeline-bk")] == ["S01E03.chi.default.srt.mp-timeline-bk"]
    assert [c.kwargs["status"] for c in batch.owner._set_timeline_task.call_args_list if c.kwargs.get("timeline_result")] == [
        "skipped", "skipped", "completed",
    ]
    batch.owner._remove_ext_marks.assert_called_once_with(ops[2]["video_path"])


@pytest.mark.parametrize("another_language", [False, True])
def test_single_video_still_rejects_low_confidence(batch, another_language):
    items = batch.items[:1]
    if another_language:
        items.append(dict(batch.items[1], target_id="S01E01", language_suffix="eng"))
    batch.dest["S01E01"].write_bytes(b"existing")
    with pytest.raises(StubHttpException) as error:
        batch.writer.apply_upload_session(session_id="test", items=items, locked_skipped=[], fix_timeline=True)
    assert error.value.status_code == 409
    assert batch.dest["S01E01"].read_bytes() == b"existing"
    batch.refresh.refresh_for_videos.assert_not_called()


def test_manual_original_still_converts_and_rechecks_existing_at_write(batch):
    def convert(source, output):
        output.write_text(source.read_text(encoding="utf-8").replace("原軸", "原轴"), encoding="utf-8")
        if source.stem == "S01E02":
            batch.dest["S01E01"].write_bytes(b"new file")
        return True

    batch.owner._traditional_to_simplified = True
    batch.convert.side_effect = convert
    result, message = batch.writer.apply_upload_session(
        session_id="test", items=batch.items[:2], locked_skipped=[], fix_timeline=True,
    )
    assert result["count"] == 1 and "繁转简 1 个" in message
    assert batch.dest["S01E01"].read_bytes() == b"new file"
    assert "原轴 S01E02" in batch.dest["S01E02"].read_text(encoding="utf-8")


def test_auto_batch_keeps_low_confidence_guard_and_explicit_override(batch):
    ops = batch.writer.build_write_operations(batch.items, batch.uploads, batch.targets)
    args = dict(session_dir=batch.session, operations=ops, fix_timeline=True, auto_targets=batch.targets)
    with pytest.raises(StubHttpException) as error:
        batch.writer.write_operations_to_disk(**args)
    assert error.value.status_code == 409
    assert all(not d.exists() for d in batch.dest.values())
    written, _, _ = batch.writer.write_operations_to_disk(**args, force_low_confidence=True)
    assert len(written) == 3
    assert all(d.read_bytes() == b"SHIFTED" for d in batch.dest.values())


def test_all_low_existing_skips_without_refresh_or_backups(batch):
    batch.owner._traditional_to_simplified = True
    for name in ("S01E01", "S01E02"):
        batch.dest[name].write_bytes(b"existing")
    result, _ = batch.writer.apply_upload_session(
        session_id="test", items=batch.items[:2], locked_skipped=[], fix_timeline=True,
    )
    assert result["count"] == 0 and len(result["skipped"]) == 2
    assert not list(batch.dest["S01E01"].parent.glob("*.mp-timeline-bk"))
    batch.refresh.refresh_for_videos.assert_not_called()
    batch.owner._remove_ext_marks.assert_not_called()
    batch.convert.assert_not_called()

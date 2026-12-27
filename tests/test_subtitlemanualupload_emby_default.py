from pathlib import Path

import pytest

from test_subtitlemanualupload_existing_content import TEXT, existing
from test_subtitlemanualupload_language_workflow import entry_for, serve_zip, subtitle_zip, workflow  # noqa: F401
from test_subtitlemanualupload_sup import make_vobsub_uploads, sup_modules  # noqa: F401


@pytest.mark.parametrize('enabled', [False, True])
def test_default_per_episode_follows_first_selected_track(workflow, tmp_path, enabled):
    workflow.owner._auto_default_subtitle = enabled
    workflow.owner._auto_multi_subtitle_mode = 'all'
    workflow.owner._auto_subtitle_language_priority = ['chi&eng', 'chi']
    entries = [entry_for(tmp_path, n) for n in (1, 2)]
    serve_zip(workflow, subtitle_zip(episodes=(1, 2), languages=('chi', 'chi.eng')))
    result = workflow.season.search_write_package(entries)
    assert result['written_count'] == 4
    marker = '.default' if enabled else ''
    for entry in entries:
        video = Path(entry['path'])
        assert video.with_suffix(f'.中英双语.zh-CN{marker}.srt').read_bytes() == TEXT
        assert video.with_suffix('.chi.srt').is_file()
    assert len(list(tmp_path.glob('*.default.srt'))) == (2 if enabled else 0)


def test_existing_default_is_respected(workflow, tmp_path):
    workflow.owner._auto_default_subtitle = True
    entry = entry_for(tmp_path)
    original = existing(entry, '.eng.DEFAULT.ass', b'custom subtitle')
    serve_zip(workflow, subtitle_zip())
    result = workflow.processor.search_write_subtitle(entry)
    assert result['written_by_target']['e1']['output_name'] == 'Show.S01E01.中英双语.zh-CN.srt'
    assert original.read_bytes() == b'custom subtitle'


def test_default_does_not_duplicate_existing_content(workflow, tmp_path):
    workflow.owner._auto_default_subtitle = True
    entry = entry_for(tmp_path)
    original = existing(entry, '.custom.srt', TEXT)
    serve_zip(workflow, subtitle_zip())
    result = workflow.processor.search_write_subtitle(entry)
    assert result['reason_code'] == 'already_exists'
    assert list(tmp_path.glob('*.srt')) == [original]


@pytest.mark.parametrize('automatic', [False, True])
def test_default_on_both_vobsub_files(workflow, tmp_path, automatic):
    workflow.owner._auto_default_subtitle = automatic
    entry = entry_for(tmp_path)
    writer = workflow.owner._subtitle_writer()
    targets = {entry['id']: entry}
    item = {'upload_id': 'sub', 'target_id': entry['id'], 'language_suffix': 'chs' if automatic else 'chs.default'}
    operations = writer.build_write_operations([item], make_vobsub_uploads(tmp_path), targets)
    written, _, _ = writer.write_operations_to_disk(
        session_dir=tmp_path, operations=operations, auto_targets=targets if automatic else None,
    )
    assert {item['output_name'] for item in written} == {'Show.S01E01.chs.default.idx', 'Show.S01E01.chs.default.sub'}
    assert all(Path(item['output_path']).is_file() for item in written)


def test_default_setting_round_trip(workflow):
    schema = workflow.modules.load('config.config_schema')
    runtime = workflow.modules.load('config.config_runtime')
    assert schema.normalize_plugin_config({})['auto_default_subtitle'] is False
    for enabled in (True, False):
        runtime.apply_runtime_config(workflow.owner, schema.normalize_plugin_config({'auto_default_subtitle': enabled}))
        saved = runtime.build_save_config_payload(workflow.owner)
        assert schema.normalize_plugin_config(saved)['auto_default_subtitle'] is enabled
        assert workflow.owner._auto_default_subtitle is enabled


def test_protected_default_pair_is_not_overwritten_with_stale_inventory(workflow, tmp_path):
    workflow.owner._auto_default_subtitle = True
    entry = entry_for(tmp_path)
    targets = {entry['id']: entry}
    writer = workflow.owner._subtitle_writer()
    item = {'upload_id': 'sub', 'target_id': entry['id'], 'language_suffix': 'chi'}
    operations = writer.build_write_operations([item], make_vobsub_uploads(tmp_path), targets)
    original = tmp_path / 'Show.S01E01.chi.default.idx'
    original.write_bytes(b'custom index')
    written, _, _ = writer.write_operations_to_disk(
        session_dir=tmp_path, operations=operations, auto_targets=targets, preserve_existing=True,
    )
    assert not written and all(op.get('already_exists') for op in operations)
    assert original.read_bytes() == b'custom index'
    assert not original.with_suffix('.sub').exists()

import subprocess
from pathlib import Path

import pytest


@pytest.fixture(params=['plugins.v2', 'plugins.v3'])
def src(request):
    return Path(__file__).resolve().parents[1] / request.param / 'subtitlemanualupload' / 'src'


def test_embedded_subtitle_labels(src):
    subprocess.run(['node', '--input-type=module'], cwd=src, check=True, encoding='utf-8', input="""
        import assert from 'node:assert/strict'
        import { embeddedSubtitleLabel as label } from './utils/targetState.js'

        assert.equal(label({ path: 'movie.mkv' }), '')
        assert.equal(label({ path: 'movie.strm' }), '内嵌未探测')
        assert.equal(label({ embedded_status: 'ready' }), '内嵌未探测')
        for (const [status, expected] of Object.entries({
          unknown: '内嵌未探测', missing: '内嵌未探测 · Emby 未入库',
          unavailable: '内嵌未探测 · Emby 查询异常', ambiguous: '内嵌未探测 · 无法确认版本',
        })) {
          assert.equal(label({ embedded_status: status, embedded_subtitles: [] }), expected)
        }

        const ready = (...tracks) => label({ embedded_status: 'ready', embedded_subtitles: tracks })
        const english = { codec: 'PGS', language_suffix: 'eng', is_chinese: false }
        const pgs = { codec: 'hdmv_pgs_subtitle', is_chinese: true, usable: false }
        const text = { codec: 'ass', is_chinese: true, usable: true }
        assert.equal(ready({language_suffix: 'und'}), '内嵌 1 条 · 语言未确认')
        assert.equal(ready(), '无内嵌字幕')
        assert.equal(ready(english), '内嵌 1 条 · 无中文')
        assert.equal(ready(english, pgs), '内嵌 2 条 · 中文 PGS 1 条')
        assert.equal(ready(text, { ...pgs, codec: 'PGS' }, english), '内嵌 3 条 · 中文 2 条（含 PGS 1 条）')
    """)


def test_desktop_and_mobile_separate_external_subtitles(src):
    for path in ('components/TargetDetailPanel.vue', 'mobile/MobileTargetCard.vue'):
        component = (src / path).read_text(encoding='utf-8')
        assert 'embeddedSubtitleLabel(' in component
        assert '暂无外挂字幕' in component
        assert '暂无字幕' not in component

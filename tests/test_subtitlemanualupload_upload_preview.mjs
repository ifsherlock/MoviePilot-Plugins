import assert from 'node:assert/strict'
import { createRequire } from 'node:module'

const require = createRequire(new URL('../plugins.v2/subtitlemanualupload/package.json', import.meta.url))
const { ref } = require('vue')

for (const version of ['plugins.v2', 'plugins.v3']) {
  const { useUploadPreview } = await import(new URL(`../${version}/subtitlemanualupload/src/composables/useUploadPreview.js`, import.meta.url))
  const { compactTargetName, timelineResultText } = await import(new URL(`../${version}/subtitlemanualupload/src/utils/formatters.js`, import.meta.url))
  const basename = `很长的片名 - S04E02 - ${'Video.'.repeat(30)}1080p`
  const episode = { id: 'two', media_type: 'tv', season: 4, episode: 2, basename }
  const targets = [{ id: 'one', basename: 'Episode.01' }, episode]
  assert.equal(compactTargetName(episode), `S04E02 · 很长的片名 - ${'Video.'.repeat(30)}1080p`)
  assert.equal(compactTargetName({ ...episode, basename: 'S04E021' }), 'S04E02 · S04E021')
  assert.equal(episode.basename, basename)
  assert.equal(timelineResultText({ timeline: { enabled: true, applied: false, kept_original: true } }),
    '调轴低可信，已保留原始时间轴')
  let submitted
  const state = useUploadPreview({
    pluginApi: ref({ applyUpload: async payload => {
      submitted = payload
      return { data: { count: payload.items.length, written: [] } }
    }, mergeBilingualSubtitles: async payload => ({
      data: {
        item: {
          upload_id: 'merged-pair',
          source_name: 'Episode.中英双语.srt',
          target_id: payload.target_id,
          ext: payload.output_format,
          language_suffix: 'chi&eng',
          detected_label: '中英双语',
        },
      },
      message: '已生成中英双语字幕',
    }) }),
    unwrapResponse: response => response.data,
    errorMessage: error => error.message,
    error: ref(''),
    message: ref(''),
    selectedTargets: ref(targets),
    visibleTargets: ref(targets),
    selectedMedia: ref({}),
    selectedSeason: ref(1),
    isLocked: () => false,
    lockedTargetPayload: () => [],
    loadTargets: async () => {},
    timelineAvailable: ref(true),
    timelineNeedsRiskyConfirm: ref(false),
    confirmRiskyTimelineOffset: () => true,
    isStreamTarget: () => false,
    compactTargetName,
    seasonLabel: String,
    buildOutputName: (target, item) => `${target.basename}.${item.language_suffix}${item.ext}`,
  })
  state.openUploadDialog(targets, 'Upload')
  state.preview.value = {
    session_id: 'sup-session',
    items: [
      { upload_id: 'chinese', target_id: 'one', ext: '.srt', language_suffix: 'chi', selected: true },
      { upload_id: 'english', target_id: 'one', ext: '.srt', language_suffix: 'eng', selected: true },
      { upload_id: 'sup-one', target_id: 'one', ext: '.sup', language_suffix: 'und', selected: true },
      { upload_id: 'sup-two', target_id: 'two', ext: '.sup', language_suffix: 'und', selected: false },
    ],
  }
  state.normalizePreviewItems()
  assert.equal(state.mergeChineseUploadId.value, 'chinese')
  assert.equal(state.mergeEnglishUploadId.value, 'english')
  await state.mergeBilingualSubtitles()
  assert.equal(state.preview.value.items.find(item => item.upload_id === 'merged-pair').selected, true)
  assert.equal(state.preview.value.items.find(item => item.upload_id === 'chinese').selected, false)
  assert.equal(state.preview.value.items.find(item => item.upload_id === 'english').selected, false)
  state.batchLanguageSuffix.value = 'und'
  state.applyBatchLanguageSuffix('chi&eng')
  assert.equal(state.preview.value.items.find(item => item.upload_id === 'merged-pair').output_name, 'Episode.01.chi&eng.srt')
  assert.equal(state.preview.value.items.find(item => item.upload_id === 'merged-pair').language_suffix, 'chi&eng')
  assert.equal(state.preview.value.items.find(item => item.upload_id === 'english').language_suffix, 'eng')

  state.applyBatchLanguageSuffix('')
  assert.equal(state.preview.value.items.find(item => item.upload_id === 'merged-pair').language_suffix, 'chi&eng')
  state.updateLanguageSuffix('sup-one', 'chi')
  await state.applyUpload()
  assert.equal(submitted.items.length, 2)
  assert.equal(submitted.items.find(item => item.upload_id === 'sup-one').language_suffix, 'chi')
  assert.equal(submitted.items.find(item => item.upload_id === 'sup-one').ext, '.sup')
  assert.equal(submitted.items.find(item => item.upload_id === 'sup-one').target_id, 'one')
  assert.equal(submitted.items.find(item => item.upload_id === 'sup-one').upload_id, 'sup-one')
  assert.equal(submitted.items.find(item => item.upload_id === 'merged-pair').language_suffix, 'chi&eng')
  assert.equal(submitted.session_id, 'sup-session')
}
console.log('V2/V3 upload preview suffix and submission checks passed')

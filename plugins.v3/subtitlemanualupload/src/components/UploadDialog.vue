<script setup>
import { ref } from 'vue'
import FileLabel from './FileLabel.vue'

defineProps({
  modelValue: { type: Boolean, default: false },
  mobile: { type: Boolean, default: false },
  error: { type: String, default: '' },
  uploadTitle: { type: String, default: '' },
  hasPreviewItems: { type: Boolean, default: false },
  allSelectedPreviewTargetsAreStream: { type: Boolean, default: false },
  hasSelectedPreviewStreamTargets: { type: Boolean, default: false },
  timelineAvailable: { type: Boolean, default: false },
  applying: { type: Boolean, default: false },
  canApply: { type: Boolean, default: false },
  dragging: { type: Boolean, default: false },
  preparing: { type: Boolean, default: false },
  rarPythonAvailable: { type: Boolean, default: false },
  rarAvailable: { type: Boolean, default: false },
  archiveStatus: { type: Object, default: () => ({}) },
  rarDependencyStatus: { type: Object, default: () => ({}) },
  timelineMissing: { type: String, default: '' },
  files: { type: Array, default: () => [] },
  preview: { type: Object, default: null },
  batchLanguageSuffix: { type: String, default: '' },
  mergingBilingual: { type: Boolean, default: false },
  canMergeBilingual: { type: Boolean, default: false },
  mergeChineseUploadId: { type: String, default: '' },
  mergeEnglishUploadId: { type: String, default: '' },
  mergeOutputFormat: { type: String, default: '.srt' },
  mergeableChineseItems: { type: Array, default: () => [] },
  mergeableEnglishItems: { type: Array, default: () => [] },
  targetSelectItems: { type: Array, default: () => [] },
  uploadTargets: { type: Array, default: () => [] },
  fixTimeline: { type: Boolean, default: false },
  formatBytes: { type: Function, required: true },
  rarDependencyModeLabel: { type: Function, required: true },
  buildOutputName: { type: Function, required: true },
})

const emit = defineEmits([
  'update:modelValue',
  'update:fixTimeline',
  'update:batchLanguageSuffix',
  'reset-upload-preview',
  'apply-upload',
  'pick-files',
  'drop',
  'dragover',
  'dragleave',
  'remove-file',
  'apply-batch-language-suffix',
  'toggle-preview-item',
  'update-preview-target',
  'update-language-suffix',
  'update-merge-chinese',
  'update-merge-english',
  'update-merge-format',
  'merge-bilingual',
])

const fileInputRef = ref(null)
const languageSuffixPresets = [
  'chi', 'chs', 'cht', 'eng', 'jp', 'kr',
  'chi&eng', 'chs&eng', 'cht&eng',
  'chi&jp', 'chs&jp', 'cht&jp',
  'chi&kr', 'cht&kr', 'eng&jp', 'und',
]

function openFileDialog() {
  fileInputRef.value?.click()
}

function updateBatchLanguageSuffix(value) {
  const suffix = String(value || '').trim()
  emit('update:batchLanguageSuffix', suffix)
  if (suffix) emit('apply-batch-language-suffix', suffix)
}

function onPickFiles(event) {
  emit('pick-files', event)
  if (event.target) {
    event.target.value = ''
  }
}
</script>

<template>
  <VDialog
    :model-value="modelValue"
    :fullscreen="mobile"
    :scrollable="mobile"
    max-width="980"
    @update:model-value="$emit('update:modelValue', $event)"
  >
    <VCard
      class="upload-dialog"
      :class="{ 'smu-mobile-dialog-card': mobile }"
      :rounded="mobile ? 0 : 'xl'"
    >
      <VCardTitle class="dialog-title">
        <FileLabel :text="uploadTitle || '上传字幕'" />
        <VBtn icon="mdi-close" aria-label="关闭上传" variant="text" @click="$emit('update:modelValue', false)" />
      </VCardTitle>
      <VDivider />
      <VCardActions v-if="!mobile || hasPreviewItems" class="dialog-actions dialog-actions-top">
        <VBtn v-if="!mobile" variant="text" @click="$emit('update:modelValue', false)">关闭</VBtn>
        <VSpacer v-if="!mobile" />
        <VBtn
          v-if="hasPreviewItems"
          variant="tonal"
          :icon="mobile ? 'mdi-folder-refresh-outline' : false"
          title="重新选择文件"
          aria-label="重新选择文件"
          :text="mobile ? undefined : '重新选择文件'"
          @click="$emit('reset-upload-preview')"
        />
        <VTooltip
          v-if="hasPreviewItems"
          location="top"
          :text="allSelectedPreviewTargetsAreStream ? 'STRM 资源暂不支持智能调轴。' : (hasSelectedPreviewStreamTargets ? 'STRM 目标会跳过调轴，其余本地视频正常处理。' : '写入前会分析视频/字幕时间轴，可能占用 CPU 并造成短暂卡顿。')"
        >
          <template #activator="{ props: tooltipProps }">
            <div
              v-bind="tooltipProps"
              class="timeline-action"
            >
              <VSwitch
                :mobile-layout="false"
                :model-value="fixTimeline"
                color="primary"
                density="comfortable"
                hide-details
                :disabled="!timelineAvailable || allSelectedPreviewTargetsAreStream"
                :label="mobile ? '调轴' : hasSelectedPreviewStreamTargets ? '智能调轴（STRM跳过）' : '智能调轴'"
                @update:model-value="$emit('update:fixTimeline', $event)"
              />
            </div>
          </template>
        </VTooltip>
        <VBtn
          v-if="hasPreviewItems"
          color="success"
          variant="flat"
          :disabled="!canApply"
          :loading="applying"
          @click="$emit('apply-upload')"
        >
          写入字幕
        </VBtn>
      </VCardActions>
      <VDivider />
      <VCardText class="upload-body">
        <p v-if="mobile && hasSelectedPreviewStreamTargets" class="text-caption mb-2">STRM 资源会跳过智能调轴。</p>
        <VAlert v-if="error" class="mb-3" type="error" variant="tonal" density="compact" :text="error" />
        <div
          v-if="!hasPreviewItems"
          class="dropzone"
          :class="{ dragging }"
          @drop="$emit('drop', $event)"
          @dragover="$emit('dragover', $event)"
          @dragleave="$emit('dragleave', $event)"
        >
          <div class="dropzone-icon">SRT / ASS / SUP / ZIP / RAR / 7Z</div>
          <div class="dropzone-title">{{ mobile ? '添加字幕或压缩包' : '把字幕或压缩包拖到这里' }}</div>
          <div class="dropzone-text">
            支持字幕文件、ZIP、RAR、7Z；RAR / 7Z 默认使用容器内 unar 解压。
          </div>
          <VBtn
            color="primary"
            variant="flat"
            :disabled="preparing"
            :loading="preparing"
            @click="openFileDialog"
          >
            选择文件
          </VBtn>
          <input
            ref="fileInputRef"
            class="hidden-input"
            type="file"
            multiple
            accept=".srt,.ass,.ssa,.sbv,.sub,.sup,.idx,.vtt,.webvtt,.smi,.sami,.ttml,.dfxp,.zip,.rar,.7z"
            @change="onPickFiles"
          >
        </div>

        <div v-if="!hasPreviewItems" class="support-row">
          <span :class="{ ok: rarAvailable }">压缩包解压器：{{ rarAvailable ? archiveStatus.rar_tool || 'unar 可用' : '未检测到 unar' }}</span>
          <span :class="{ ok: rarPythonAvailable }">rarfile：{{ rarPythonAvailable ? '已安装' : '备用依赖未安装' }}</span>
          <span :class="{ ok: rarDependencyStatus.state === 'ready' }">
            处理方式：{{ rarDependencyModeLabel(archiveStatus.dependency_mode) }}
          </span>
          <span :class="{ ok: timelineAvailable }">
            智能调轴：{{ timelineAvailable ? '可用' : `缺少 ${timelineMissing || '依赖'}` }}
          </span>
        </div>

        <div v-if="!hasPreviewItems && files.length" class="file-list">
          <div v-for="file in files" :key="`${file.name}-${file.size}`" class="file-row">
            <div>
              <strong><FileLabel :text="file.name" /></strong>
              <span>{{ formatBytes(file.size) }}</span>
            </div>
            <VBtn size="small" variant="text" color="error" @click="$emit('remove-file', file)">移除</VBtn>
          </div>
        </div>

        <div v-if="hasPreviewItems" class="preview-list">
          <div class="preview-head">
            <div>
              <div v-if="!mobile" class="section-kicker">海拉鲁字幕大师</div>
              <h3>确认集数与输出文件名</h3>
            </div>
            <div class="batch-language">
              <VCombobox
                :mobile-layout="false"
                :model-value="batchLanguageSuffix"
                :items="languageSuffixPresets"
                :return-object="false"
                label="批量语言后缀"
                clearable
                variant="outlined"
                density="comfortable"
                hide-details
                @update:model-value="updateBatchLanguageSuffix"
                @keyup.enter="$emit('apply-batch-language-suffix')"
              />
              <VBtn
                variant="tonal"
                color="primary"
                :disabled="!batchLanguageSuffix.trim()"
                @click="$emit('apply-batch-language-suffix')"
              >
                应用到全部
              </VBtn>
            </div>
          </div>
          <div class="bilingual-merge">
            <div class="bilingual-merge-title">
              <strong>合成中英双语字幕</strong>
              <span>按两份字幕的时间重叠配对，未配对的字幕也会保留。</span>
            </div>
            <VSelect
              :mobile-layout="false"
              :model-value="mergeChineseUploadId"
              :items="mergeableChineseItems"
              label="中文字幕"
              variant="outlined"
              density="comfortable"
              hide-details
              @update:model-value="$emit('update-merge-chinese', $event)"
            />
            <VSelect
              :mobile-layout="false"
              :model-value="mergeEnglishUploadId"
              :items="mergeableEnglishItems"
              label="英文字幕"
              variant="outlined"
              density="comfortable"
              hide-details
              @update:model-value="$emit('update-merge-english', $event)"
            />
            <VSelect
              :mobile-layout="false"
              :model-value="mergeOutputFormat"
              :items="[{ title: 'SRT（通用）', value: '.srt' }, { title: 'ASS（独立样式）', value: '.ass' }]"
              label="输出格式"
              variant="outlined"
              density="comfortable"
              hide-details
              @update:model-value="$emit('update-merge-format', $event)"
            />
            <VBtn
              color="primary"
              variant="tonal"
              :disabled="!canMergeBilingual"
              :loading="mergingBilingual"
              @click="$emit('merge-bilingual')"
            >
              生成双语字幕
            </VBtn>
          </div>
          <div
            v-for="item in preview.items"
            :key="item.upload_id"
            class="preview-row"
            :class="{ disabled: item.selected === false }"
          >
            <VCheckbox
              :model-value="item.selected !== false"
              density="compact"
              hide-details
              @update:model-value="value => $emit('toggle-preview-item', item.upload_id, value)"
            />
            <div class="subtitle-source">
              <strong><FileLabel :text="item.source_name" /></strong>
              <span v-if="item.archive_name"><FileLabel :text="`来自 ${item.archive_name}`" /></span>
              <span>{{ item.detected_label || '未知语言' }}</span>
            </div>
            <VSelect
              :mobile-layout="false"
              :model-value="item.target_id"
              :items="targetSelectItems"
              label="对应集数"
              variant="outlined"
              density="comfortable"
              hide-details
              :disabled="item.selected === false"
              @update:model-value="value => $emit('update-preview-target', item.upload_id, value)"
            >
              <template #selection="{ item: option }">
                <span class="text-truncate" :title="option.title">{{ option.title }}</span>
              </template>
              <template #item="{ item: option, props: optionProps }">
                <VListItem v-bind="optionProps">
                  <template #title><span class="target-option">{{ option.title }}</span></template>
                </VListItem>
              </template>
            </VSelect>
            <VTextField
              :mobile-layout="false"
              :model-value="item.language_suffix"
              label="语言后缀"
              variant="outlined"
              density="comfortable"
              hide-details
              :disabled="item.selected === false"
              @update:model-value="value => $emit('update-language-suffix', item.upload_id, value)"
            />
            <div class="output-name">
              <span>改名为</span>
              <strong><FileLabel :text="item.output_name || buildOutputName(uploadTargets.find(target => target.id === item.target_id), item) || '待选择目标'" /></strong>
            </div>
          </div>
        </div>
      </VCardText>
    </VCard>
  </VDialog>
</template>

<style scoped>
.upload-dialog {
  background: var(--smu-dialog-bg);
  color: var(--smu-text);
  backdrop-filter: blur(16px);
}

.dialog-title {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.bilingual-merge {
  display: grid;
  grid-template-columns: minmax(180px, 1fr) minmax(180px, 1fr) 150px auto;
  align-items: end;
  gap: 10px;
  margin: 14px 0;
  padding: 14px;
  border: 1px solid rgba(var(--v-theme-primary), 0.2);
  border-radius: 14px;
  background: rgba(var(--v-theme-primary), 0.04);
}

.bilingual-merge-title {
  grid-column: 1 / -1;
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 10px;
}

.bilingual-merge-title span {
  color: var(--smu-text-muted);
  font-size: 0.82rem;
}

@media (max-width: 700px) {
  .bilingual-merge {
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  }

  .bilingual-merge-title,
  .bilingual-merge > :nth-child(4),
  .bilingual-merge > :nth-child(5) {
    grid-column: 1 / -1;
  }
}

.target-option,
.upload-body {
  white-space: normal;
  overflow-wrap: anywhere;
}

.dialog-actions {
  padding: 12px 18px;
}

.dialog-actions-top {
  flex-wrap: wrap;
  gap: 8px;
  background: var(--smu-dialog-bar-bg);
}

.timeline-action {
  display: flex;
  align-items: center;
}

.dropzone {
  position: relative;
  display: grid;
  gap: 10px;
  justify-items: center;
  padding: 30px 18px;
  border: 1px dashed var(--smu-border-active);
  border-radius: 24px;
  background: var(--smu-card-bg-soft);
  text-align: center;
  transition: transform 0.18s ease, border-color 0.18s ease, background 0.18s ease;
}

.dropzone.dragging {
  transform: translateY(-1px);
  border-color: var(--smu-accent);
  background: var(--smu-card-bg-active);
}

.dropzone-icon {
  padding: 6px 10px;
  border-radius: 999px;
  background: var(--smu-accent);
  color: var(--smu-accent-text);
  font-size: 12px;
  font-weight: 900;
}

.dropzone-title {
  font-size: 18px;
  font-weight: 900;
}

.dropzone-text,
.support-row,
.file-row span,
.subtitle-source span,
.output-name span {
  color: var(--smu-text-muted);
  font-size: 12px;
}

.hidden-input {
  display: none;
}

.support-row {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 12px;
}

.support-row span {
  padding: 5px 9px;
  border-radius: 999px;
  background: var(--smu-card-bg-soft);
}

.support-row span.ok {
  background: var(--smu-success-soft);
  color: var(--smu-success-text);
}

.file-list,
.preview-list {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 10px;
  margin-top: 16px;
}

.file-row,
.preview-row {
  border: 1px solid var(--smu-border);
  border-radius: 18px;
  background: var(--smu-card-bg);
}

.file-row {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  align-items: center;
  padding: 10px 12px;
}

.file-row div,
.subtitle-source,
.output-name {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 4px;
  min-width: 0;
}

.preview-head {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  align-items: center;
}

.section-kicker {
  color: var(--smu-accent);
  font-size: 12px;
  font-weight: 900;
  letter-spacing: 0.12em;
  text-transform: uppercase;
}

.batch-language {
  display: grid;
  grid-template-columns: minmax(180px, 1fr) auto;
  gap: 10px;
  align-items: center;
  min-width: min(100%, 360px);
}

.preview-row {
  display: grid;
  grid-template-columns: auto minmax(160px, 1fr) minmax(210px, 1fr) 116px minmax(180px, 1fr);
  gap: 10px;
  align-items: center;
  padding: 12px;
}

.preview-row.disabled {
  opacity: 0.58;
}

.preview-row > * {
  min-width: 0;
}

@media (max-width: 900px) {
  .upload-dialog .dialog-title,
  .upload-dialog .upload-body,
  .upload-dialog .dialog-actions-top {
    padding: 10px 12px;
  }

  .upload-dialog .dialog-title {
    font-size: 1.05rem;
  }

  .preview-row {
    grid-template-columns: auto minmax(0, 1fr);
  }

  .preview-row > :nth-child(n + 3) {
    grid-column: 1 / -1;
  }

  .preview-head {
    display: grid;
    grid-template-columns: minmax(0, 1fr);
  }

  .batch-language {
    min-width: 0;
    grid-template-columns: minmax(0, 1fr) auto;
  }

  .upload-dialog .dialog-actions-top {
    justify-content: space-between;
  }

  .timeline-action {
    flex: 0 0 auto;
  }

  .dialog-actions-top button,
  .batch-language button {
    padding-inline: 8px;
    min-width: 0;
    min-height: 40px;
    letter-spacing: normal;
  }
}
</style>

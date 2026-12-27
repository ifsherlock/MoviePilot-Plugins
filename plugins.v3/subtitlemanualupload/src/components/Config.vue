<script setup>
import { onMounted, ref } from 'vue'
import '../styles/theme.css'
import MultiSelect from './MultiSelect.vue'
import { onlineProviderItems, defaultOnlineProviderIds } from '../utils/onlineResult'
import SubHDAuthSettings from './SubHDAuthSettings.vue'

const props = defineProps({
  api: { type: Object, default: () => ({}) },
  pluginId: { type: String, default: 'SubtitleManualUpload' },
  initialConfig: {
    type: Object,
    default: () => ({}),
  },
  saving: { type: Boolean, default: false },
})

const emit = defineEmits(['save', 'close'])
const configError = ref('')
const draggingAutoLanguage = ref('')
const dropTargetAutoLanguage = ref('')
const manualStrmPathPlaceholder = `/vol2/1000/raid/2/links2
/vol1/1000/media-strm`
const localConfig = ref({
  enabled: false,
  show_sidebar_nav: true,
  online_providers: [...defaultOnlineProviderIds],
  online_use_proxy: false,
  traditional_to_simplified: false,
  auto_default_subtitle: false,
  emby_refresh_after_subtitle_write: false,
  auto_search_on_transfer: false,
  auto_transfer_retry_enabled: false,
  auto_transfer_retry_interval_hours: 24,
  auto_transfer_retry_max_attempts: 3,
  auto_skip_chinese_media_on_transfer: true,
  auto_transfer_subtitle_strategy: 'online_then_ai_source',
  trust_transfer_history_paths: false,
  manual_strm_enabled: false,
  manual_strm_paths: '',
  auto_search_on_manual_strm: false,
  auto_multi_subtitle_mode: 'best',
  auto_subtitle_language_priority: ['chi&eng', 'chi&jp', 'chi&kr', 'other_bilingual', 'chi', 'cht', 'eng'],
  auto_subtitle_language_strict: false,
  auto_subtitle_language_fallback: false,
  auto_merge_chinese_english: false,
  auto_subtitle_format_priority: ['.ass', '.srt', '.ssa', '.vtt'],
  auto_ass_to_srt_for_ai: true,
  timeline_max_offset_seconds: 120,
  timeline_min_offset_seconds: 0.2,
  timeline_vad_mode: 'webrtc',
  timeline_allow_risky_offset: false,
  subhd_url: 'https://subhd.tv',
  subhd_auto_renew_notification: false,
  subdl_api_key: '',
  subtitlecat_include_translations: false,
  assrt_url: 'https://2.assrt.net',
  assrt_api_key: '',
  assrt_api_url: 'https://api.assrt.net',
  opensubtitles_url: 'https://www.opensubtitles.com',
  opensubtitles_api_key: '',
  opensubtitles_api_url: 'https://api.opensubtitles.com/api/v1',
  opensubtitles_username: '',
  opensubtitles_password: '',
  ai_link_enabled: true,
  rar_dependency_mode: 'none',
  rar_tool_path: '/usr/bin/unar',
})


const rarDependencyModes = [
  { title: '不处理，仅检测', value: 'none' },
  { title: '加载插件时尝试容器内安装 unar', value: 'container_install' },
  { title: '使用宿主机映射文件', value: 'mapped_binary' },
]

const autoStrategyItems = [
  { title: '在线匹配优先，AI 来源兜底', value: 'online_then_ai_source' },
  { title: '只用在线匹配来源', value: 'online_source_only' },
  { title: '只用 AI 来源生成', value: 'ai_source_only' },
]

const autoMultiSubtitleModes = [
  { title: '按偏好选择最佳', value: 'best' },
  { title: '中文/双语全部入库', value: 'chinese_all' },
  { title: '全部入库', value: 'all' },
]

const autoLanguageItems = [
  { title: '中英双语', value: 'chi&eng' },
  { title: '中日双语', value: 'chi&jp' },
  { title: '中韩双语', value: 'chi&kr' },
  { title: '其他中外双语', value: 'other_bilingual' },
  { title: '简中', value: 'chi' },
  { title: '繁中', value: 'cht' },
  { title: '英文', value: 'eng' },
  { title: '日文', value: 'jpn' },
  { title: '韩文', value: 'kor' },
]
const defaultAutoLanguages = ['chi&eng', 'chi&jp', 'chi&kr', 'other_bilingual', 'chi', 'cht', 'eng']

const autoFormatItems = [
  { title: 'ASS', value: '.ass' },
  { title: 'SRT', value: '.srt' },
  { title: 'SSA', value: '.ssa' },
  { title: 'VTT', value: '.vtt' },
  { title: 'WebVTT', value: '.webvtt' },
  { title: 'SBV', value: '.sbv' },
  { title: 'SUB', value: '.sub' },
  { title: 'SUP', value: '.sup' },
  { title: 'VobSub (IDX)', value: '.idx' },
  { title: 'SMI', value: '.smi' },
  { title: 'SAMI', value: '.sami' },
  { title: 'TTML', value: '.ttml' },
  { title: 'DFXP', value: '.dfxp' },
]

const timelineVadItems = [
  { title: 'WebRTC VAD（推荐）', value: 'webrtc' },
  { title: 'RMS 能量阈值（降级）', value: 'rms' },
]

function normalizeProviders(value) {
  const allowed = onlineProviderItems.map(item => item.value)
  const providers = Array.isArray(value) ? value.filter(item => allowed.includes(item)) : []
  return Array.isArray(value) ? Array.from(new Set(providers)) : [...defaultOnlineProviderIds]
}

function normalizeRootUrl(value, fallback) {
  const text = String(value || '').trim().replace(/\/+$/, '')
  return /^https?:\/\//i.test(text) ? text : fallback
}


function normalizePositiveNumber(value, fallback) {
  const number = Number(value)
  return Number.isFinite(number) && number > 0 ? number : fallback
}

function normalizeAutoStrategy(value) {
  const aliases = {
    search_first: 'online_then_ai_source',
    search_only: 'online_source_only',
    ai_only: 'ai_source_only',
    ai_first: 'ai_source_only',
  }
  const normalized = aliases[value] || value
  return autoStrategyItems.some(item => item.value === normalized)
    ? normalized
    : 'online_then_ai_source'
}

function normalizeList(value, allowed, fallback) {
  const raw = Array.isArray(value) ? value : String(value || '').split(/[\s,，/|]+/)
  const result = []
  raw.forEach(item => {
    const normalized = String(item || '').trim().toLowerCase()
    if (allowed.includes(normalized) && !result.includes(normalized)) {
      result.push(normalized)
    }
  })
  fallback.forEach(item => {
    if (!result.includes(item)) result.push(item)
  })
  return result
}

function normalizeLanguages(value) {
  if (value == null) return [...defaultAutoLanguages]
  const allowed = autoLanguageItems.map(item => item.value)
  const raw = Array.isArray(value) ? value : String(value).split(/[\s,，/|]+/)
  const result = []
  raw.forEach(item => {
    const key = String(item || '').trim().toLowerCase()
    const expanded = ['bilingual', '双语'].includes(key) ? defaultAutoLanguages.slice(0, 4) : [key === 'cht&eng' ? 'chi&eng' : key]
    expanded.forEach(language => {
      if (allowed.includes(language) && !result.includes(language)) result.push(language)
    })
  })
  return result
}

function autoLanguageTitle(value) {
  return autoLanguageItems.find(item => item.value === value)?.title || value
}

function setAutoLanguageRank(language, value) {
  const priority = [...localConfig.value.auto_subtitle_language_priority]
  const currentIndex = priority.indexOf(language)
  const rank = Number(value)
  if (!Number.isInteger(rank) || rank < 1 || rank > priority.length || currentIndex < 0) return

  priority.splice(currentIndex, 1)
  priority.splice(rank - 1, 0, language)
  localConfig.value.auto_subtitle_language_priority = priority
}

function moveAutoLanguage(source, target) {
  const priority = [...localConfig.value.auto_subtitle_language_priority]
  const sourceIndex = priority.indexOf(source)
  const targetIndex = priority.indexOf(target)
  if (sourceIndex < 0 || targetIndex < 0 || sourceIndex === targetIndex) return

  const [language] = priority.splice(sourceIndex, 1)
  priority.splice(targetIndex, 0, language)
  localConfig.value.auto_subtitle_language_priority = priority
}

function startDraggingAutoLanguage(language, event) {
  draggingAutoLanguage.value = language
  event.dataTransfer.effectAllowed = 'move'
  event.dataTransfer.setData('text/plain', language)
}

function finishDraggingAutoLanguage() {
  draggingAutoLanguage.value = ''
  dropTargetAutoLanguage.value = ''
}

function dropAutoLanguage(language, event) {
  event.preventDefault()
  moveAutoLanguage(draggingAutoLanguage.value || event.dataTransfer.getData('text/plain'), language)
  finishDraggingAutoLanguage()
}

function normalizeMultilinePaths(value) {
  const raw = Array.isArray(value) ? value : String(value || '').split(/\r?\n/)
  const paths = []
  raw.forEach(item => {
    const path = String(item || '').trim().replace(/[\\/]+$/, '')
    if (!path || paths.includes(path)) return
    paths.push(path)
  })
  return paths.join('\n')
}

function normalizeConfig(input) {
  const assrtApiKey = String(input?.assrt_api_key || '').trim()
  const opensubtitlesApiKey = String(input?.opensubtitles_api_key || '').trim()
  const opensubtitlesUsername = String(input?.opensubtitles_username || '').trim()
  const opensubtitlesPassword = String(input?.opensubtitles_password || '').trim()
  const providers = normalizeProviders(input?.online_providers)
  const autoStrategy = normalizeAutoStrategy(input?.auto_transfer_subtitle_strategy)
  return {
    enabled: Boolean(input?.enabled),
    show_sidebar_nav: input?.show_sidebar_nav !== false,
    online_providers: providers,
    online_use_proxy: Boolean(input?.online_use_proxy),
    online_proxy_migrated: true,
    traditional_to_simplified: Boolean(input?.traditional_to_simplified),
    auto_default_subtitle: input?.auto_default_subtitle === true,
    emby_refresh_after_subtitle_write: Boolean(input?.emby_refresh_after_subtitle_write),
    auto_search_on_transfer: Boolean(input?.auto_search_on_transfer),
    auto_transfer_retry_enabled: Boolean(input?.auto_transfer_retry_enabled),
    auto_transfer_retry_interval_hours: Number(input?.auto_transfer_retry_interval_hours ?? 24),
    auto_transfer_retry_max_attempts: Number(input?.auto_transfer_retry_max_attempts ?? 3),
    auto_skip_chinese_media_on_transfer: input?.auto_skip_chinese_media_on_transfer !== false,
    auto_transfer_subtitle_strategy: autoStrategy,
    trust_transfer_history_paths: Boolean(input?.trust_transfer_history_paths),
    manual_strm_enabled: Boolean(input?.manual_strm_enabled),
    manual_strm_paths: normalizeMultilinePaths(input?.manual_strm_paths),
    auto_search_on_manual_strm: Boolean(input?.auto_search_on_manual_strm),
    auto_multi_subtitle_mode: autoMultiSubtitleModes.some(item => item.value === input?.auto_multi_subtitle_mode)
      ? input.auto_multi_subtitle_mode
      : 'best',
    auto_subtitle_language_priority: normalizeLanguages(input?.auto_subtitle_language_priority),
    auto_subtitle_language_strict: Boolean(input?.auto_subtitle_language_strict),
    auto_subtitle_language_fallback: Boolean(input?.auto_subtitle_language_fallback),
    auto_merge_chinese_english: Boolean(input?.auto_merge_chinese_english),
    auto_subtitle_format_priority: normalizeList(
      input?.auto_subtitle_format_priority,
      autoFormatItems.map(item => item.value),
      ['.ass', '.srt', '.ssa', '.vtt'],
    ),
    auto_ass_to_srt_for_ai: input?.auto_ass_to_srt_for_ai !== false,
    timeline_max_offset_seconds: Math.min(300, Math.max(1, Math.round(normalizePositiveNumber(input?.timeline_max_offset_seconds, 120)))),
    timeline_min_offset_seconds: normalizePositiveNumber(input?.timeline_min_offset_seconds, 0.2),
    timeline_vad_mode: timelineVadItems.some(item => item.value === input?.timeline_vad_mode) ? input.timeline_vad_mode : 'webrtc',
    timeline_allow_risky_offset: Boolean(input?.timeline_allow_risky_offset),
    subhd_url: normalizeRootUrl(input?.subhd_url, 'https://subhd.tv'),
    subhd_auto_renew_notification: input?.subhd_auto_renew_notification === true,
    subdl_api_key: String(input?.subdl_api_key || '').trim(),
    subtitlecat_include_translations: Boolean(input?.subtitlecat_include_translations),
    assrt_url: normalizeRootUrl(input?.assrt_url, 'https://2.assrt.net'),
    assrt_api_key: assrtApiKey,
    assrt_api_url: normalizeRootUrl(input?.assrt_api_url, 'https://api.assrt.net'),
    opensubtitles_url: normalizeRootUrl(input?.opensubtitles_url, 'https://www.opensubtitles.com'),
    opensubtitles_api_key: opensubtitlesApiKey,
    opensubtitles_api_url: normalizeRootUrl(input?.opensubtitles_api_url, 'https://api.opensubtitles.com/api/v1'),
    opensubtitles_username: opensubtitlesUsername,
    opensubtitles_password: opensubtitlesPassword,
    ai_link_enabled: input?.ai_link_enabled !== false,
    rar_dependency_mode: ['none', 'container_install', 'mapped_binary'].includes(input?.rar_dependency_mode)
      ? input.rar_dependency_mode
      : 'none',
    rar_tool_path: String(input?.rar_tool_path || '/usr/bin/unar').trim() || '/usr/bin/unar',
  }
}

function saveConfig() {
  const normalized = normalizeConfig(localConfig.value)
  if (normalized.auto_subtitle_language_strict && !normalized.auto_subtitle_language_priority.length) {
    configError.value = '仅接受所选语言时，请至少选择一种语言。'
    return
  }
  if (normalized.auto_merge_chinese_english && !normalized.auto_subtitle_language_priority.includes('chi&eng')) {
    configError.value = '自动合成分开的中英字幕时，请在语言优先级中选择中英双语。'
    return
  }
  if (!Number.isInteger(normalized.auto_transfer_retry_interval_hours)
      || normalized.auto_transfer_retry_interval_hours < 1 || normalized.auto_transfer_retry_interval_hours > 720
      || !Number.isInteger(normalized.auto_transfer_retry_max_attempts)
      || normalized.auto_transfer_retry_max_attempts < 1 || normalized.auto_transfer_retry_max_attempts > 10) {
    configError.value = '重试间隔请输入 1–720 的整数，最多重试次数请输入 1–10 的整数。'
    return
  }
  if (normalized.opensubtitles_username.includes('@')) {
    configError.value = '请输入用户名而非邮箱！'
    return
  }
  configError.value = ''
  emit('save', normalized)
}

onMounted(() => {
  localConfig.value = normalizeConfig(props.initialConfig)
})
</script>

<template>
  <div class="subtitlemanualupload-config">
    <div class="config-toolbar-sticky">
      <VToolbar density="comfortable" color="transparent">
        <div class="text-subtitle-1 ms-3 config-toolbar-title" title="海拉鲁字幕大师配置">海拉鲁字幕大师配置</div>
        <VSpacer />
        <VBtn
          href="https://github.com/ifsherlock/MoviePilot-Plugins/blob/main/docs/SubtitleManualUpload%E5%8A%9F%E8%83%BD%E4%BD%BF%E7%94%A8%E6%95%99%E5%AD%A6.md"
          target="_blank"
          rel="noopener noreferrer"
          icon="mdi-book-open-page-variant"
          title="使用教程"
          aria-label="使用教程"
          variant="text"
          color="primary"
        />
        <VBtn icon="mdi-content-save" variant="text" color="primary" :loading="props.saving" aria-label="保存配置" @click="saveConfig" />
        <VBtn icon="mdi-close" variant="text" :disabled="props.saving" aria-label="关闭配置" @click="emit('close')" />
      </VToolbar>
      <VDivider />
    </div>

    <div class="config-shell">
      <VCard rounded="xl" elevation="0" class="config-card">
        <VCardText>
          <VAlert
            v-if="configError"
            class="mb-4"
            type="error"
            variant="tonal"
            density="compact"
            :text="configError"
          />
          <div class="config-section">
            <div class="config-section-title">基础设置</div>
          </div>
          <div class="config-grid">
            <VSwitch
              v-model="localConfig.enabled"
              label="启用插件"
              color="primary"
              hide-details
            />
            <VSwitch
              v-model="localConfig.show_sidebar_nav"
              label="显示侧边栏入口"
              color="primary"
              hide-details
            />
            <VSwitch
              v-model="localConfig.ai_link_enabled"
              label="启用 AI 字幕联动"
              color="warning"
              hide-details
            />
            <VSwitch
              v-model="localConfig.traditional_to_simplified"
              label="写入前繁体转简体"
              color="success"
              hide-details
            />
            <VSwitch
              v-model="localConfig.auto_default_subtitle"
              label="自动写入时标记为 Emby 默认字幕"
              color="info"
              hint="每个视频只标记首选字幕，如 片名.chi.default.srt。已有默认字幕时保留原选择，手动入库仍按自定义后缀。"
              persistent-hint
            />
            <VSwitch
              v-model="localConfig.emby_refresh_after_subtitle_write"
              label="写入后扫描 Emby 外挂字幕"
              color="info"
              hint="优先启动神医助手外挂字幕扫描任务；未找到任务时触发 Emby 全库刷新。"
              persistent-hint
            />
            <VSwitch
              v-model="localConfig.auto_search_on_transfer"
              label="入库后自动搜索匹配字幕"
              color="info"
              hide-details
            />
            <VSwitch
              v-model="localConfig.auto_transfer_retry_enabled"
              label="未成功时自动重试"
              color="info"
              hint="未找到字幕或下载失败时重试；中文资源和已有合适字幕不重试。"
              persistent-hint
            />
            <VTextField
              :mobile-layout="false"
              v-if="localConfig.auto_transfer_retry_enabled"
              v-model.number="localConfig.auto_transfer_retry_interval_hours"
              label="重试间隔（小时）"
              type="number"
              min="1"
              max="720"
              variant="outlined"
              density="comfortable"
              hide-details
            />
            <VTextField
              :mobile-layout="false"
              v-if="localConfig.auto_transfer_retry_enabled"
              v-model.number="localConfig.auto_transfer_retry_max_attempts"
              label="最多重试次数"
              type="number"
              min="1"
              max="10"
              hint="不含首次处理"
              persistent-hint
              variant="outlined"
              density="comfortable"
            />
            <VSwitch
              v-model="localConfig.auto_skip_chinese_media_on_transfer"
              label="入库自动处理跳过中文资源"
              color="success"
              hide-details
            />
            <VSwitch
              v-model="localConfig.trust_transfer_history_paths"
              label="信任整理历史路径"
              color="warning"
              hint="CD2、网盘挂载、SMB 等慢路径可开启，刷新资源清单时不逐条访问文件。"
              persistent-hint
            />
            <VSwitch
              v-model="localConfig.manual_strm_enabled"
              label="监控额外 STRM 目录"
              color="info"
              hint="开启后展开目录配置，并实时监控 .strm、NFO 和同目录字幕变化。"
              persistent-hint
            />
            <VTextarea
              :mobile-layout="false"
              v-if="localConfig.manual_strm_enabled"
              v-model="localConfig.manual_strm_paths"
              label="额外 STRM 本地目录"
              :placeholder="manualStrmPathPlaceholder"
              rows="3"
              auto-grow
              hint="每行一个 MoviePilot 容器内可见的绝对路径；不读取 .strm 内容。"
              persistent-hint
              variant="outlined"
              density="comfortable"
              class="config-grid-wide"
            />
            <VSwitch
              v-if="localConfig.manual_strm_enabled"
              v-model="localConfig.auto_search_on_manual_strm"
              label="额外 STRM 实时变化后自动搜索字幕"
              color="success"
              hint="只处理新增或变更的 STRM，已处理且未变化的文件不会重复搜索。"
              persistent-hint
            />
            <VSelect
              :mobile-layout="false"
              v-model="localConfig.auto_transfer_subtitle_strategy"
              :items="autoStrategyItems"
              label="入库后字幕处理策略"
              variant="outlined"
              density="comfortable"
              hide-details
            />
            <VSelect
              :mobile-layout="false"
              v-model="localConfig.auto_multi_subtitle_mode"
              :items="autoMultiSubtitleModes"
              label="自动多字幕处理"
              :hint="localConfig.auto_multi_subtitle_mode === 'chinese_all' ? '每种中文/双语语言保留一种优选格式；繁转简后合并重复版本；开启单语保底后还可跨包补齐所选语言。' : ''"
              :persistent-hint="localConfig.auto_multi_subtitle_mode === 'chinese_all'"
              variant="outlined"
              density="comfortable"
            />
            <MultiSelect
              v-model="localConfig.auto_subtitle_language_priority"
              :items="autoLanguageItems"
              label="语言优先级"
              variant="outlined"
              density="comfortable"
              hint="选了双语，已有字幕须满足所选双语之一，否则补充搜索；多选按顺序优先，找不到时不回退单语或 AI。"
              persistent-hint
            />
            <details v-if="localConfig.auto_subtitle_language_priority.length" class="language-priority-details">
              <summary>
                <span class="language-priority-summary">
                  <span>调整语言顺序</span>
                  <span class="language-priority-summary-hint">
                    {{ localConfig.auto_subtitle_language_priority.length }} 项已选，序号 1 优先
                  </span>
                </span>
                <v-icon icon="mdi-chevron-down" size="18" class="language-priority-chevron" aria-hidden="true" />
              </summary>
              <div class="language-priority-order">
                <div
                  v-for="(language, index) in localConfig.auto_subtitle_language_priority"
                  :key="language"
                  class="language-priority-row"
                  :class="{ 'is-drop-target': dropTargetAutoLanguage === language, 'is-dragging': draggingAutoLanguage === language }"
                  @dragover.prevent="dropTargetAutoLanguage = language"
                  @drop="dropAutoLanguage(language, $event)"
                >
                  <button
                    type="button"
                    class="language-priority-drag-handle"
                    :aria-label="'拖动' + autoLanguageTitle(language) + '调整顺序'"
                    title="拖动调整顺序"
                    draggable="true"
                    @dragstart="startDraggingAutoLanguage(language, $event)"
                    @dragend="finishDraggingAutoLanguage"
                  >
                    <v-icon icon="mdi-drag" size="18" aria-hidden="true" />
                  </button>
                  <span class="language-priority-name">{{ autoLanguageTitle(language) }}</span>
                  <input
                    :value="index + 1"
                    :aria-label="`${autoLanguageTitle(language)}序号`"
                    type="number"
                    min="1"
                    :max="localConfig.auto_subtitle_language_priority.length"
                    step="1"
                    class="language-priority-rank"
                    @change="setAutoLanguageRank(language, $event.target.value)"
                  >
                </div>
              </div>
            </details>
            <VSwitch
              v-model="localConfig.auto_subtitle_language_strict"
              label="仅接受所选语言"
              color="info"
              hint="未选择双语时，开启此项才限制为所选语言；无匹配不回退或提交 AI 翻译。双语默认必需，单语保底须单独开启。"
              persistent-hint
            />
            <VSwitch
              v-model="localConfig.auto_subtitle_language_fallback"
              label="允许所选单语保底"
              color="info"
              hint="默认关闭。须同时勾选双语和单语；开启后按所选顺序比较候选包，双语缺失时允许所选单语保底，严格模式也适用。"
              persistent-hint
            />
            <VSwitch
              v-model="localConfig.auto_merge_chinese_english"
              label="自动合成分开的中英字幕"
              color="info"
              hint="默认关闭。找不到现成中英双语时，自动分别匹配中文和英文字幕，按时间重叠合成一份 chi&eng。只处理同一集的文字字幕，优先语言中需选择中英双语。"
              persistent-hint
            />
            <MultiSelect
              v-model="localConfig.auto_subtitle_format_priority"
              :items="autoFormatItems"
              label="格式优先级"
              variant="outlined"
              density="comfortable"
              hint="默认：ASS、SRT、SSA、VTT"
              persistent-hint
            />
            <VSwitch
              v-model="localConfig.auto_ass_to_srt_for_ai"
              label="英文 ASS 转临时 SRT 后提交 AI"
              color="info"
              hide-details
            />
          </div>

          <VDivider class="my-5" />

          <div class="config-section">
            <div>
              <div class="config-section-title">在线字幕搜索</div>
              <p>先选择启用的字幕源，再填写对应平台的设置。站点暂时不可用时，可在搜索页手动跳转。</p>
            </div>
          </div>

          <div class="online-source-settings">
            <div class="config-grid two-column online-source-general">
              <MultiSelect
                v-model="localConfig.online_providers"
                :items="onlineProviderItems"
                label="启用字幕源"
                variant="outlined"
                density="comfortable"
                hide-details
              />
              <VSelect
                :mobile-layout="false"
                v-model="localConfig.online_use_proxy"
                :items="[
                  { title: '不使用系统代理', value: false },
                  { title: '使用 MoviePilot 系统代理', value: true },
                ]"
                label="API 请求代理"
                variant="outlined"
                density="comfortable"
                hide-details
              />
            </div>
            <p class="provider-note online-source-help">填写密钥后，仍需在上方“启用字幕源”中勾选对应平台，并保存设置。</p>

            <section class="provider-settings" aria-labelledby="provider-subhd-title">
              <div class="provider-heading">
                <h3 id="provider-subhd-title">SubHD</h3>
                <p>无需 API Key</p>
              </div>
              <div class="provider-body">
                <div class="config-grid">
                  <VTextField
                    :mobile-layout="false"
                    v-model="localConfig.subhd_url"
                    label="SubHD 站点地址"
                    placeholder="https://subhd.tv"
                    variant="outlined"
                    density="comfortable"
                    hide-details
                  />
                </div>
                <SubHDAuthSettings v-if="props.api.get" :api="props.api" :plugin-id="props.pluginId" />
                <VSwitch
                  v-model="localConfig.subhd_auto_renew_notification"
                  class="mt-3"
                  label="自动发送 SubHD 续期提醒"
                  hint="到期前 3 天内，每天 19:00（MoviePilot 时区）发送一次验证数字，有效期约 5 分钟。"
                  persistent-hint
                  density="compact"
                />
              </div>
            </section>
            <section class="provider-settings" aria-labelledby="provider-subtitlecat-title">
              <div class="provider-heading">
                <h3 id="provider-subtitlecat-title">SubtitleCat</h3>
                <p>无需 API Key</p>
              </div>
              <div class="provider-body">
                <div class="config-grid">
                  <VSwitch
                    v-model="localConfig.subtitlecat_include_translations"
                    label="接受已有中文站点翻译"
                    hint="默认只搜索原字幕；开启后另列站点翻译，不会发起在线翻译任务。"
                    persistent-hint
                    color="primary"
                  />
                </div>
              </div>
            </section>
            <section class="provider-settings" aria-labelledby="provider-subdl-title">
              <div class="provider-heading">
                <h3 id="provider-subdl-title">SubDL</h3>
                <p>需要 API Key</p>
              </div>
              <div class="provider-body">
                <div class="config-grid">
                  <VTextField
                    :mobile-layout="false"
                    v-model="localConfig.subdl_api_key"
                    label="SubDL API Key"
                    placeholder="粘贴从 SubDL 账户获取的密钥"
                    type="password"
                    autocomplete="new-password"
                    variant="outlined"
                    density="comfortable"
                    hide-details
                  />
                </div>
                <p class="provider-note">
                  <a href="https://subdl.com/panel/api" target="_blank" rel="noopener noreferrer" class="provider-help-link">获取 API Key ↗</a>
                  <span>注册或登录 SubDL 后，在 API 管理页获取密钥。</span>
                </p>
              </div>
            </section>
            <section class="provider-settings" aria-labelledby="provider-assrt-title">
              <div class="provider-heading">
                <h3 id="provider-assrt-title">射手网（伪） / ASSRT</h3>
                <p>需要 API Key</p>
              </div>
              <div class="provider-body">
                <div class="config-grid">
                  <VTextField
                    :mobile-layout="false"
                    v-model="localConfig.assrt_api_key"
                    label="射手网(伪) API Key"
                    placeholder="未填写时默认不启用伪射手自动搜索"
                    variant="outlined"
                    density="comfortable"
                    type="password"
                    autocomplete="new-password"
                    hide-details
                  />
                </div>
                <div class="config-grid two-column">
                  <VTextField
                    :mobile-layout="false"
                    v-model="localConfig.assrt_api_url"
                    label="射手网(伪) API 地址"
                    placeholder="https://api.assrt.net"
                    variant="outlined"
                    density="comfortable"
                    hide-details
                  />
                  <VTextField
                    :mobile-layout="false"
                    v-model="localConfig.assrt_url"
                    label="射手网(伪) 手动搜索地址"
                    placeholder="https://2.assrt.net"
                    variant="outlined"
                    density="comfortable"
                    hide-details
                  />
                </div>
              </div>
            </section>
            <section class="provider-settings" aria-labelledby="provider-opensubtitles-title">
              <div class="provider-heading">
                <h3 id="provider-opensubtitles-title">OpenSubtitles</h3>
                <p>搜索需要 API Key；下载需账号</p>
              </div>
              <div class="provider-body">
                <div class="config-grid">
                  <VTextField
                    :mobile-layout="false"
                    v-model="localConfig.opensubtitles_api_key"
                    label="OpenSubtitles API Key"
                    placeholder="用于搜索多语言字幕"
                    variant="outlined"
                    density="comfortable"
                    type="password"
                    autocomplete="new-password"
                    hide-details
                  />
                </div>
                <div class="config-grid two-column">
                  <VTextField
                    :mobile-layout="false"
                    v-model="localConfig.opensubtitles_username"
                    label="OpenSubtitles 用户名（可选）"
                    placeholder="下载时用于后台登录换取 token"
                    variant="outlined"
                    density="comfortable"
                    autocomplete="username"
                    hide-details="auto"
                    :error="localConfig.opensubtitles_username.includes('@')"
                    :error-messages="localConfig.opensubtitles_username.includes('@') ? '请输入用户名而非邮箱！' : ''"
                  />
                  <VTextField
                    :mobile-layout="false"
                    v-model="localConfig.opensubtitles_password"
                    label="OpenSubtitles 密码（可选）"
                    placeholder="下载时用于后台登录换取 token"
                    variant="outlined"
                    density="comfortable"
                    type="password"
                    autocomplete="new-password"
                    hide-details
                  />
                </div>
                <div class="config-grid two-column">
                  <VTextField
                    :mobile-layout="false"
                    v-model="localConfig.opensubtitles_api_url"
                    label="OpenSubtitles API 地址"
                    placeholder="https://api.opensubtitles.com/api/v1"
                    variant="outlined"
                    density="comfortable"
                    hide-details
                  />
                  <VTextField
                    :mobile-layout="false"
                    v-model="localConfig.opensubtitles_url"
                    label="OpenSubtitles 手动搜索地址"
                    placeholder="https://www.opensubtitles.com"
                    variant="outlined"
                    density="comfortable"
                    hide-details
                  />
                </div>
                <p class="provider-note">下载时使用用户名和密码登录。下载后的英文字幕，可提交给 AI 字幕生成翻译。</p>
              </div>
            </section>
          </div>

          <VDivider class="my-5" />

          <div class="config-section">
            <div>
              <div class="config-section-title">智能调轴</div>
              <p>控制写入前可接受的全局偏移范围；超过 120 秒通常意味着错集、错版本或整季包映射错误。</p>
            </div>
          </div>

          <div class="config-grid two-column">
            <VTextField
              :mobile-layout="false"
              v-model.number="localConfig.timeline_max_offset_seconds"
              label="智能调轴最大偏移秒数"
              type="number"
              min="1"
              max="300"
              suffix="秒"
              hint="默认 120；不建议超过 120 秒。超过 120 秒的手动操作会再次确认，自动入库不放行高风险结果。"
              persistent-hint
              variant="outlined"
              density="comfortable"
            />
            <VTextField
              :mobile-layout="false"
              v-model.number="localConfig.timeline_min_offset_seconds"
              label="最小应用阈值"
              type="number"
              min="0.1"
              step="0.1"
              suffix="秒"
              hint="低于该阈值时仅复制字幕，不做时间轴改写。"
              persistent-hint
              variant="outlined"
              density="comfortable"
            />
            <VSelect
              :mobile-layout="false"
              v-model="localConfig.timeline_vad_mode"
              :items="timelineVadItems"
              label="音频 VAD 模式"
              variant="outlined"
              density="comfortable"
              hide-details
            />
            <VSwitch
              v-model="localConfig.timeline_allow_risky_offset"
              label="全局允许高风险偏移"
              color="warning"
              hint="不建议开启。开启后后端会允许 120 秒以上结果；手动操作仍会显示风险确认。"
              persistent-hint
            />
          </div>

          <VDivider class="my-5" />

          <div class="config-section">
            <div>
              <div class="config-section-title">RAR / 7Z 解压器</div>
              <p>RAR / 7Z 默认使用 MoviePilot 容器内的 <code>/usr/bin/unar</code>。</p>
            </div>
          </div>

          <div class="config-grid">
            <VSelect
              :mobile-layout="false"
              v-model="localConfig.rar_dependency_mode"
              :items="rarDependencyModes"
              label="压缩包解压器处理方式"
              variant="outlined"
              density="comfortable"
              hide-details
            />
            <VTextField
              :mobile-layout="false"
              v-model="localConfig.rar_tool_path"
              label="容器内映射路径"
              placeholder="/usr/bin/unar"
              variant="outlined"
              density="comfortable"
              hide-details
            />
          </div>
          <VAlert
            class="mt-4"
            type="info"
            variant="tonal"
            text="当前 MoviePilot 容器内置 unar 时无需额外安装；如使用映射文件，请把 unar 映射到容器内 /usr/bin/unar。插件不会主动重启 Docker 容器。"
          />
        </VCardText>
      </VCard>
    </div>
  </div>
</template>

<style scoped>
.config-toolbar-sticky {
  position: sticky;
  top: 0;
  z-index: 4;
  background: rgb(var(--v-theme-surface));
  box-shadow: 0 2px 6px rgba(0, 0, 0, 0.08);
}

.config-shell {
  padding: 20px;
}

.config-card {
  border: 1px solid var(--smu-border);
  background: var(--smu-card-bg-strong);
  backdrop-filter: blur(12px);
  box-shadow: var(--smu-shadow);
}

.config-grid {
  display: grid;
  gap: 16px;
}

.online-source-settings {
  container-type: inline-size;
}

.online-source-general {
  margin-bottom: 8px;
}

.provider-settings {
  display: grid;
  grid-template-columns: 184px minmax(0, 1fr);
  gap: 24px;
  padding: 24px 0;
  border-top: 1px solid var(--smu-border);
}

.provider-settings:last-child {
  padding-bottom: 0;
}

.provider-heading h3 {
  margin: 0;
  color: var(--smu-text);
  font-size: 15px;
  font-weight: 700;
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.provider-heading p,
.provider-note {
  margin: 6px 0 0;
  color: var(--smu-text-muted);
  font-size: 13px;
  line-height: 1.6;
  overflow-wrap: anywhere;
}

.online-source-help {
  margin: 0 0 24px;
}

.provider-body {
  display: grid;
  align-content: start;
  gap: 16px;
  min-width: 0;
}

.provider-body .config-grid {
  align-items: start;
}

.provider-body .provider-note {
  margin: -4px 0 0;
}

.provider-help-link {
  display: inline-flex;
  align-items: center;
  min-height: 44px;
  margin-right: 12px;
  color: rgb(var(--v-theme-primary));
  font-weight: 600;
  text-decoration: underline;
  text-underline-offset: 3px;
}

.provider-help-link:focus-visible {
  outline: 2px solid currentColor;
  outline-offset: 3px;
}

@container (max-width: 720px) {
  .provider-settings {
    grid-template-columns: minmax(0, 1fr);
    gap: 16px;
  }

  .online-source-settings .config-grid.two-column {
    grid-template-columns: minmax(0, 1fr);
  }
}

.language-priority-details {
  border: 1px solid var(--smu-border);
  border-radius: 6px;
}

.language-priority-details > summary {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 18px;
  align-items: center;
  gap: 12px;
  min-height: 44px;
  padding: 8px 12px;
  border-radius: inherit;
  cursor: pointer;
  list-style: none;
  font-size: 13px;
  font-weight: 600;
}

.language-priority-details > summary::-webkit-details-marker {
  display: none;
}

.language-priority-details > summary:hover {
  background: rgba(var(--v-theme-on-surface), 0.04);
}

.language-priority-details > summary:focus-visible {
  outline: 2px solid currentColor;
  outline-offset: 2px;
}

.language-priority-summary {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px 12px;
}

.language-priority-details[open] .language-priority-chevron {
  transform: rotate(180deg);
}

.language-priority-summary-hint {
  color: var(--smu-text-muted);
  font-size: 12px;
  font-weight: 400;
}

.language-priority-order {
  display: grid;
  gap: 8px;
  padding: 0 12px 12px;
}

.language-priority-row {
  display: grid;
  grid-template-columns: 28px minmax(0, 1fr) 64px;
  align-items: center;
  gap: 12px;
  min-height: 48px;
}

.language-priority-row.is-drop-target {
  background: rgba(var(--v-theme-primary), 0.08);
}

.language-priority-row.is-dragging {
  opacity: 0.48;
}

.language-priority-drag-handle {
  display: grid;
  width: 28px;
  height: 36px;
  place-items: center;
  border: 0;
  border-radius: 4px;
  background: transparent;
  color: var(--smu-text-muted);
  cursor: grab;
  touch-action: none;
}

.language-priority-drag-handle:hover {
  background: rgba(var(--v-theme-on-surface), 0.06);
  color: var(--smu-text);
}

.language-priority-drag-handle:active {
  cursor: grabbing;
}

.language-priority-drag-handle:focus-visible {
  outline: 2px solid currentColor;
  outline-offset: 1px;
}

.language-priority-name {
  min-width: 0;
  overflow-wrap: anywhere;
}

.language-priority-row > input.language-priority-rank {
  box-sizing: border-box;
  width: 64px;
  height: 32px;
  min-height: 0;
  padding: 0 6px;
  border: 1px solid var(--smu-border);
  border-radius: 4px;
  background: rgb(var(--v-theme-surface));
  color: var(--smu-text);
  font: inherit;
  font-size: 14px;
  text-align: center;
}

.language-priority-rank:focus-visible {
  border-color: rgb(var(--v-theme-primary));
  outline: 2px solid rgba(var(--v-theme-primary), 0.24);
  outline-offset: 1px;
}

.language-priority-rank::-webkit-inner-spin-button,
.language-priority-rank::-webkit-outer-spin-button {
  margin: 0;
  appearance: none;
}

.language-priority-rank {
  appearance: textfield;
}

.config-grid.two-column {
  grid-template-columns: repeat(2, minmax(0, 1fr));
}

.config-section {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 14px;
}

.config-section-title {
  color: var(--smu-text);
  font-size: 15px;
  font-weight: 800;
  letter-spacing: 0.04em;
}

.config-section p {
  margin: 4px 0 0;
  color: var(--smu-text-muted);
  font-size: 12px;
}

.config-toolbar-title {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.dialog-title {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

@media (max-width: 760px) {
  .config-toolbar-sticky button,
  .config-toolbar-sticky a {
    width: 40px;
    height: 40px;
  }

  .config-grid.two-column {
    grid-template-columns: minmax(0, 1fr);
  }

  .config-shell {
    padding: 10px;
    overflow-wrap: anywhere;
  }

  .config-grid > * {
    min-width: 0;
  }

  .config-section {
    align-items: stretch;
    flex-direction: column;
  }

}
</style>

<script setup>
import { computed, nextTick, onMounted, reactive, ref, watch } from 'vue'
import {
  ArrowDown, ArrowUp, Bold, Braces, CheckCircle2, ChevronDown, CircleAlert, CircleHelp, Code,
  EyeOff, Italic, Link, Minus, PanelTop, Pilcrow, RefreshCw, Send, Strikethrough, Table2,
  TableRowsSplit, Underline, Variable, WrapText, X,
} from '@lucide/vue'
import cover from '../assets/titanic-1997.webp'
import { createEditorApi, PLUGIN_ID } from '../editorApi'
import TemplateEditor from './TemplateEditor.vue'
import '../editor.css'

const props = defineProps({
  api: { type: Object, required: true },
  pluginId: { type: String, default: PLUGIN_ID },
})
const emit = defineEmits(['close'])
const client = computed(() => createEditorApi(props.api, props.pluginId))

const modes = [{ id: 'plain', label: '普通模板' }, { id: 'rich', label: 'Rich Message' }]
const samples = [{ id: 'movie', label: '电影' }, { id: 'tv', label: '剧集' }]
const views = [{ id: 'source', label: '源码' }, { id: 'split', label: '分屏' }, { id: 'preview', label: '预览' }]
const formatTools = [
  { icon: Bold, label: '加粗', snippet: ['<b>', '</b>', '文字'] },
  { icon: Italic, label: '斜体', snippet: ['<i>', '</i>', '文字'] },
  { icon: Underline, label: '下划线', snippet: ['<u>', '</u>', '文字'] },
  { icon: Strikethrough, label: '删除线', snippet: ['<s>', '</s>', '文字'] },
  { icon: Code, label: '行内代码', snippet: ['<code>', '</code>', '代码'] },
  { icon: EyeOff, label: '剧透遮挡', snippet: ['<tg-spoiler>', '</tg-spoiler>', '文字'] },
  { icon: Link, label: '链接', snippet: ['<a href="https://example.com">', '</a>', '链接文字'] },
]
const blockTools = [
  { icon: Pilcrow, label: '段落', snippet: ['<p>', '</p>', '文字'] },
  { icon: WrapText, label: '换行', snippet: ['<br>'], plain: ['\\n'] },
  { icon: Minus, label: '分隔线', snippet: ['<hr>'] },
  { icon: Table2, label: '插入表格', snippet: ['<table bordered striped compact>\n  <tr><td>字段</td><td>', '</td></tr>\n</table>', '值'] },
  { icon: TableRowsSplit, label: '插入表格行', snippet: ['<tr><td>字段</td><td>', '</td></tr>', '值'] },
]

const mode = ref('rich')
const sample = ref('movie')
const view = ref('split')
const wrap = ref(true)
const enabled = ref(false)
const canTest = ref(false)
const sampleTime = ref('')
const variables = ref([])
const draft = reactive({ plain: '', rich: '' })
const defaults = reactive({ plain: '', rich: '' })
const saved = reactive({ plain: '', rich: '', enabled: false })
const loaded = ref(false)
const loading = ref(true)
const loadError = ref('')
const preview = ref(null)
const previewState = ref('idle')
const previewError = ref('')
const action = ref('')
const notice = ref(null)
const help = ref(null)
const editors = {}

const sourceVisible = computed(() => view.value !== 'preview')
const previewVisible = computed(() => view.value !== 'source')
const template = computed(() => draft[mode.value])
const displayedPreview = computed(() => {
  const result = preview.value
  return result?.mode === mode.value && result.sample === sample.value ? result.html : null
})
const dirty = computed(() => enabled.value !== saved.enabled || modes.some(item => draft[item.id] !== saved[item.id]))
const editLocked = computed(() => !loaded.value || action.value === 'save' || action.value === 'translate')
const sampleClock = computed(() => sampleTime.value.match(/(?:^|[T\s])(\d{2}:\d{2})/)?.[1] ?? sampleTime.value)
const sampleLabel = computed(() => samples.find(item => item.id === sample.value).label)

async function load() {
  loading.value = true
  loadError.value = ''
  try {
    const data = await client.value.editor()
    for (const { id } of modes) {
      draft[id] = saved[id] = data[id + '_template']
      defaults[id] = data['default_' + id + '_template'] ?? draft[id]
    }
    enabled.value = saved.enabled = data.enabled === true
    variables.value = data.variables ?? []
    canTest.value = data.can_test === true
    sampleTime.value = String(data.sample_time ?? '')
    loaded.value = true
  } catch (error) {
    loadError.value = '加载模板失败：' + error.message
  } finally {
    loading.value = false
  }
}

onMounted(load)

watch([loaded, template, mode, sample], ([ready, text, targetMode, targetSample], _previous, cleanup) => {
  if (!ready) return
  previewState.value = 'pending'
  previewError.value = ''
  let current = true
  const timer = setTimeout(async () => {
    try {
      const html = await client.value.preview({ template: text, mode: targetMode, sample: targetSample })
      if (!current) return
      preview.value = { mode: targetMode, sample: targetSample, html }
      previewState.value = 'valid'
    } catch (error) {
      if (!current) return
      previewError.value = '预览失败：' + error.message
      previewState.value = 'invalid'
    }
  }, 230)
  cleanup(() => {
    current = false
    clearTimeout(timer)
  })
}, { flush: 'sync' })

function updateDraft(targetMode, value) {
  draft[targetMode] = value
  notice.value = null
}

async function withEditor(callback) {
  if (editLocked.value) return
  if (!sourceVisible.value) {
    view.value = 'split'
    await nextTick()
  }
  callback(editors[mode.value])
}

function insert(...snippet) {
  return withEditor(editor => editor?.insert(...snippet))
}

function insertVariable(event) {
  const name = event.target.value
  event.target.value = ''
  if (name) insert('{{ ' + name + ' }}')
}

function toggleEnabled() {
  enabled.value = !enabled.value
  notice.value = null
}

function resetCurrentTemplate() {
  updateDraft(mode.value, defaults[mode.value])
  help.value.close()
}

async function runAction(key, errorLabel, callback) {
  if (!loaded.value || action.value) return
  action.value = key
  notice.value = null
  try {
    notice.value = { text: await callback(), error: false }
  } catch (error) {
    notice.value = { text: errorLabel + '：' + error.message, error: true }
  } finally {
    action.value = ''
  }
}

function translate() {
  return runAction('translate', '转译失败', async () => {
    draft.rich = await client.value.translate(draft.plain)
    mode.value = 'rich'
    return '已转译为 Rich Message，保存后生效'
  })
}

function save() {
  return runAction('save', '保存失败', async () => {
    const otherMode = mode.value === 'rich' ? 'plain' : 'rich'
    const enabledValue = enabled.value
    const targets = [mode.value, otherMode].filter(id => (
      draft[id] !== saved[id] || (id === 'rich' && enabledValue !== saved.enabled)
    ))
    if (!targets.length) targets.push(mode.value)
    for (const id of targets) {
      const text = draft[id]
      try {
        await client.value.save({ template: text, mode: id, enabled: enabledValue })
      } catch (error) {
        const earlier = id !== targets[0] ? '，另一种模板已保存' : ''
        const label = modes.find(item => item.id === id).label
        throw new Error(label + earlier + '。' + error.message)
      }
      saved[id] = text
      if (id === 'rich') saved.enabled = enabledValue
    }
    return '已保存'
  })
}

function test() {
  if (!canTest.value || previewState.value !== 'valid') return
  const body = { template: template.value, mode: mode.value, sample: sample.value }
  return runAction('test', '试发失败', async () => {
    const message = await client.value.test(body)
    return message || '已试发到你的 Telegram 私聊'
  })
}

function openPreviewLink(event) {
  const link = event.target.closest('a[href]')
  if (!link) return
  event.preventDefault()
  if (/^https?:\/\//i.test(link.getAttribute('href'))) window.open(link.href, '_blank', 'noopener,noreferrer')
}

function saveShortcut(event) {
  if (!(event.ctrlKey || event.metaKey) || event.key.toLowerCase() !== 's') return
  event.preventDefault()
  save()
}
</script>

<template>
  <section class="rdn" aria-label="neo通知模板" @keydown="saveShortcut">
    <div class="rdn-shell">
      <header class="rdn-header">
        <div class="rdn-marker" aria-hidden="true"><Braces :size="20" /><span>··</span></div>
        <div class="rdn-heading">
          <h1>neo通知模板</h1>
          <p>资源下载 · 临时插件</p>
        </div>
        <button type="button" class="rdn-button rdn-icon rdn-close" title="关闭" aria-label="关闭" @click="emit('close')">
          <X :size="17" />
        </button>
      </header>

      <div class="rdn-options">
        <div class="rdn-switches" role="group" aria-label="模板类型">
          <button
            type="button"
            class="rdn-segment"
            :aria-pressed="mode === 'plain'"
            :disabled="editLocked"
            @click="mode = 'plain'"
          >普通模板</button>
          <div class="rdn-rich-switch" :class="{ 'rdn-picked': mode === 'rich' }">
            <button
              type="button"
              class="rdn-segment"
              :aria-pressed="mode === 'rich'"
              :disabled="editLocked"
              @click="mode = 'rich'"
            >Rich Message</button>
            <button
              type="button"
              class="rdn-enable"
              role="switch"
              aria-label="启用富文本下载通知"
              :aria-checked="enabled"
              :title="enabled ? '已启用富文本通知，点击停用' : '富文本通知已停用，点击启用'"
              :disabled="editLocked"
              @click="toggleEnabled"
            ><span></span></button>
          </div>
        </div>
        <div class="rdn-option-actions">
          <button type="button" class="rdn-button" :disabled="!loaded || !!action" @click="translate">
            <RefreshCw :size="14" />
            {{ action === 'translate' ? '正在转译…' : '按普通模板重新转译' }}
          </button>
          <button type="button" class="rdn-button" @click="help.showModal()">
            <CircleHelp :size="14" />语法说明
          </button>
        </div>
      </div>

      <div class="rdn-toolbar">
        <div class="rdn-format" role="group" aria-label="编辑工具">
          <div class="rdn-tool-group">
            <button
              v-for="tool in formatTools" :key="tool.label" type="button" class="rdn-button rdn-icon"
              :title="mode === 'plain' ? tool.label + '（仅用于 Rich Message）' : tool.label"
              :aria-label="tool.label" :disabled="editLocked || mode === 'plain'"
              @mousedown.prevent @click="insert(...tool.snippet)"
            ><component :is="tool.icon" :size="14" /></button>
          </div>
          <div class="rdn-tool-group rdn-tool-block">
            <button
              v-for="tool in blockTools" :key="tool.label" type="button" class="rdn-button rdn-icon"
              :title="mode === 'plain' && !tool.plain ? tool.label + '（仅用于 Rich Message）' : tool.label"
              :aria-label="tool.label" :disabled="editLocked || (mode === 'plain' && !tool.plain)"
              @mousedown.prevent @click="insert(...(mode === 'plain' ? tool.plain : tool.snippet))"
            ><component :is="tool.icon" :size="14" /></button>
            <button
              type="button" class="rdn-button rdn-icon" title="上移当前行" aria-label="上移当前行"
              :disabled="editLocked" @mousedown.prevent @click="withEditor(editor => editor?.moveLine('up'))"
            ><ArrowUp :size="13" /></button>
            <button
              type="button" class="rdn-button rdn-icon" title="下移当前行" aria-label="下移当前行"
              :disabled="editLocked" @mousedown.prevent @click="withEditor(editor => editor?.moveLine('down'))"
            ><ArrowDown :size="13" /></button>
            <button
              type="button" class="rdn-button rdn-icon" title="自动折行" aria-label="自动折行"
              :aria-pressed="wrap" @click="wrap = !wrap"
            ><PanelTop :size="14" /></button>
          </div>
          <label class="rdn-variables">
            <Variable :size="15" aria-hidden="true" />
            <select aria-label="插入变量" :disabled="editLocked || !variables.length" @change="insertVariable">
              <option value="" disabled selected>插入变量</option>
              <option v-for="item in variables" :key="item.name" :value="item.name">
                {{ item.label ? item.label + ' · ' + item.name : item.name }}
              </option>
            </select>
            <ChevronDown :size="12" aria-hidden="true" />
          </label>
        </div>
        <div class="rdn-switches rdn-views" role="group" aria-label="显示方式">
          <button
            v-for="item in views" :key="item.id" type="button" class="rdn-segment"
            :aria-pressed="view === item.id" @click="view = item.id"
          >{{ item.label }}</button>
        </div>
      </div>

      <main class="rdn-workspace" :class="'rdn-view-' + view">
        <div v-if="!loaded" class="rdn-empty">
          <template v-if="loading">正在读取通知模板…</template>
          <template v-else>
            <p role="alert">{{ loadError }}</p>
            <button type="button" class="rdn-button rdn-raised" @click="load">重试</button>
          </template>
        </div>
        <div v-if="loaded" v-show="sourceVisible" class="rdn-source">
          <TemplateEditor
            v-for="item in modes" v-show="mode === item.id" :key="item.id"
            :ref="component => { editors[item.id] = component }"
            :model-value="draft[item.id]"
            :label="item.label + '源码'"
            :wrap="wrap" :read-only="editLocked" :visible="sourceVisible && mode === item.id"
            @update:model-value="updateDraft(item.id, $event)"
          />
        </div>
        <div v-if="loaded" v-show="previewVisible" class="rdn-preview">
          <div class="rdn-preview-header">
            <div class="rdn-switches" role="group" aria-label="预览样例">
              <button
                v-for="item in samples" :key="item.id" type="button" class="rdn-segment"
                :aria-pressed="sample === item.id" @click="sample = item.id"
              >{{ item.label }}</button>
            </div>
            <span class="rdn-preview-label">{{ mode === 'rich' ? 'Telegram Rich 预览' : '普通通知预览' }}</span>
            <button
              type="button" class="rdn-button rdn-icon rdn-expand"
              :title="view === 'preview' ? '返回分屏' : '放大预览'"
              :aria-label="view === 'preview' ? '返回分屏' : '放大预览'"
              @click="view = view === 'preview' ? 'split' : 'preview'"
            ><PanelTop :size="15" /></button>
          </div>
          <div class="rdn-preview-scroll" :aria-busy="previewState === 'pending'">
            <div v-if="previewState === 'invalid'" class="rdn-preview-empty rdn-error">{{ previewError }}</div>
            <article v-else-if="displayedPreview !== null" class="rdn-message">
              <img :src="cover" alt="《泰坦尼克号》剧照" width="476" height="210">
              <div v-if="displayedPreview" class="rdn-message-body" v-html="displayedPreview" @click="openPreviewLink"></div>
              <div v-else class="rdn-message-body rdn-preview-label">当前模板没有生成正文</div>
              <div v-if="sampleClock" class="rdn-message-time">{{ sampleClock }}</div>
            </article>
            <div v-else class="rdn-preview-empty">正在生成预览…</div>
          </div>
        </div>
      </main>

      <div class="rdn-status">
        <div class="rdn-validation" :class="{ 'rdn-valid': previewState === 'valid', 'rdn-error': previewState === 'invalid' || loadError }" role="status">
          <CheckCircle2 v-if="previewState === 'valid'" :size="15" />
          <CircleAlert v-else-if="previewState === 'invalid' || loadError" :size="15" />
          <span v-if="previewState === 'invalid'">{{ previewError }}</span>
          <span v-else-if="previewState === 'valid'">语法检测通过</span>
          <span v-else-if="loading">正在加载模板…</span>
          <span v-else-if="loadError">模板加载失败</span>
          <span v-else>正在检测语法…</span>
        </div>
        <div v-if="notice" class="rdn-notice" :class="notice.error ? 'rdn-error' : 'rdn-valid'" role="status">{{ notice.text }}</div>
        <div v-else-if="dirty" class="rdn-notice" role="status">有未保存的更改</div>
      </div>

      <footer class="rdn-footer">
        <div class="rdn-test-group">
          <button
            type="button" class="rdn-button rdn-raised"
            :disabled="!loaded || !canTest || previewState !== 'valid' || !!action"
            aria-describedby="rdn-test-note"
            @click="test"
          ><Send :size="14" />{{ action === 'test' ? '试发中…' : '试发 Telegram · ' + sampleLabel }}</button>
          <span id="rdn-test-note" class="rdn-test-note">
            {{ canTest ? '发到你的私聊，使用普通提醒' : '请先在个人资料绑定 Telegram 私聊' }}
          </span>
        </div>
        <div class="rdn-footer-actions">
          <button type="button" class="rdn-button" @click="emit('close')">取消</button>
          <button type="button" class="rdn-button rdn-save" :disabled="!loaded || !!action" @click="save">
            {{ action === 'save' ? '保存中…' : '保存' }}
          </button>
        </div>
      </footer>
    </div>

    <dialog ref="help" class="rdn-help" aria-label="模板语法说明">
      <div class="rdn-help-header">
        <h2>语法说明</h2>
        <button type="button" class="rdn-button rdn-icon" title="关闭说明" aria-label="关闭说明" @click="help.close()">
          <X :size="16" />
        </button>
      </div>
      <p>临时插件，用以复刻 MoviePilot-NEO 的通知模板富文本通知。当前支持资源下载通知，内置普通模板与富消息模板。</p>
      <p>通过「插入变量」取用下载信息。字段可能为空时，可用 Jinja（模板语法）条件控制是否显示。</p>
      <code v-text="'{% if site_name %}{{ site_name | e }}{% endif %}'"></code>
      <p>普通模板用 <code>title</code> 和 <code>text</code> 填写标题和正文，正文中的 <code>\n</code> 表示换行。</p>
      <p>Telegram HTML（消息格式标签）常用标签包括 <code>&lt;b&gt;</code>、<code>&lt;i&gt;</code>、<code>&lt;u&gt;</code>、<code>&lt;s&gt;</code>、<code>&lt;code&gt;</code>、<code>&lt;a&gt;</code> 和 <code>&lt;tg-spoiler&gt;</code>。富文本可用 <code>&lt;table&gt;</code>、<code>&lt;tr&gt;</code> 和 <code>&lt;td&gt;</code> 排列表格。</p>
      <p>试发使用当前模板和电影或剧集样例。声音和振动取决于 Telegram 与手机设置。富文本开关和模板更改在保存后生效。</p>
      <div class="rdn-help-actions">
        <button
          type="button" class="rdn-button rdn-raised"
          :disabled="editLocked || template === defaults[mode]"
          @click="resetCurrentTemplate"
        >恢复当前默认模板</button>
        <button type="button" class="rdn-button" @click="help.close()">关闭</button>
      </div>
    </dialog>
  </section>
</template>

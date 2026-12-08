import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

const require = createRequire(new URL('../plugins.v3/subtitlemanualupload/package.json', import.meta.url))
const { createServer } = require('vite')
const vuePlugin = require('@vitejs/plugin-vue')
const { createSSRApp, h, ref } = require('vue')
const { renderToString } = require('vue/server-renderer')
const root = fileURLToPath(new URL('../plugins.v3/subtitlemanualupload', import.meta.url))
const server = await createServer({
  root,
  configFile: false,
  plugins: [vuePlugin()],
  server: { middlewareMode: true },
  appType: 'custom',
})

try {
  for (const variant of ['plugins.v2', 'plugins.v3']) {
    const base = fileURLToPath(new URL(`../${variant}/subtitlemanualupload/src`, import.meta.url))
    const { default: SearchPanel } = await server.ssrLoadModule(`${base}/components/MediaSearchPanel.vue`)
    const { useAutoTransferQueue } = await server.ssrLoadModule(`${base}/composables/useAutoTransferQueue.js`)
    const queue = useAutoTransferQueue({ pluginApi: ref({}), error: ref(''), message: ref('') })
    for (const [summary, expected] of [
      [{}, '暂无自动入库任务'],
      [{ pending: 2 }, '2 个排队'],
      [{ retry_wait: 2, active: 2 }, '2 个等待重试'],
      [{ completed: 3 }, '3 个完成'],
      [{ failed: 1 }, '1 个失败'],
    ]) {
      queue.applyAutoTransferSummary(summary)
      const app = createSSRApp(SearchPanel, {
        rootTab: 'match',
        matchHistorySummary: '',
        indexSummary: '',
        autoQueueSummaryText: queue.autoQueueSummaryText.value,
      })
      // Render the real plugin component; only third-party display controls are stubbed.
      for (const [name, tag] of Object.entries({
        VCard: 'section', VCardText: 'div', VBtn: 'button', VTextField: 'input', VSelect: 'select',
      })) {
        app.component(name, { setup: (_, { slots }) => () => h(tag, null, slots.default?.()) })
      }
      const html = await renderToString(app)
      const buttons = [...html.matchAll(/<button\b[^>]*>([\s\S]*?)<\/button>/g)].map(match => match[1])
      assert.ok(buttons.some(text => text.includes(`自动入库队列 · ${expected}`)), `${variant}: ${expected}`)
    }
    const { default: QueueDialog } = await server.ssrLoadModule(`${base}/components/AutoTransferQueueDialog.vue`)
    const app = createSSRApp(QueueDialog, {
      modelValue: true,
      autoTransferQueue: { summary: { persistence_error: '自动入库队列保存失败：temporary storage failure' } },
      autoQueueTasks: [{ id: 'waiting', status: 'retry_wait', target_label: 'Movie',
        message: '未找到字幕；等待自动重试', next_run_at: '2026-12-09 12:00', auto_retry_count: 1 }],
    })
    for (const name of ['VDialog', 'VCard', 'VCardTitle', 'VCardText', 'VBtn', 'VTooltip', 'VDivider', 'VAlert']) {
      app.component(name, { setup: (_, { slots }) => () => h('div', null,
        slots.activator ? slots.activator({ props: {} }) : slots.default?.()) })
    }
    const dialogHtml = await renderToString(app)
    assert.ok(dialogHtml.includes('自动入库队列保存失败：temporary storage failure'), `${variant}: persistence error is visible`)
    assert.ok(dialogHtml.includes('等待自动重试'))
    assert.ok(dialogHtml.includes('2026-12-09 12:00'))
    assert.ok(dialogHtml.includes('已自动重试 1 次'))
    assert.ok(!dialogHtml.includes('清空历史'), 'waiting retries are active tasks, not clearable history')
    console.log(`${variant}: queue entry and delayed retry details rendered`)
  }
} finally {
  await server.close()
}

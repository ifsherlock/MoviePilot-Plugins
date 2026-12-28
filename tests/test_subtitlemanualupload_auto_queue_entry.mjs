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
    async function renderQueue(model) {
      const app = createSSRApp(QueueDialog, {
        modelValue: true,
        autoTransferQueue: model.autoTransferQueue.value,
        autoQueueTasks: model.autoQueueTasks.value,
        autoQueueWaitingCount: model.autoQueueWaitingCount.value,
        autoQueueMutating: model.autoQueueMutating.value,
      })
      for (const name of ['VDialog', 'VCard', 'VCardTitle', 'VCardText', 'VBtn', 'VTooltip', 'VDivider', 'VAlert']) {
        app.component(name, { setup: (_, { slots }) => () => h('div', null,
          slots.activator ? slots.activator({ props: {} }) : slots.default?.()) })
      }
      return renderToString(app)
    }
    queue.autoTransferQueue.value = {
      summary: { retry_wait: 1, persistence_error: '自动入库队列保存失败：temporary storage failure' },
      tasks: [{ id: 'waiting', status: 'retry_wait', target_label: 'Movie',
        message: '未找到字幕；等待自动重试', next_run_at: '2026-12-09 12:00', auto_retry_count: 1 }],
    }
    const dialogHtml = await renderQueue(queue)
    assert.ok(dialogHtml.includes('自动入库队列保存失败：temporary storage failure'), `${variant}: persistence error is visible`)
    assert.ok(dialogHtml.includes('等待自动重试'))
    assert.ok(dialogHtml.includes('2026-12-09 12:00'))
    assert.ok(dialogHtml.includes('已自动重试 1 次'))
    assert.ok(!dialogHtml.includes('清空历史'), 'waiting retries are active tasks, not clearable history')
    assert.ok(dialogHtml.includes('取消全部排队'))
    const { createSubtitleManualUploadApi } = await server.ssrLoadModule(`${base}/api/subtitleManualUploadApi.js`)
    const { errorMessage } = await server.ssrLoadModule(`${base}/utils/formatters.js`)
    const requests = []
    const confirms = []
    const error = ref('')
    const message = ref('')
    let finishPoll, finishCancel
    const api = createSubtitleManualUploadApi({
      get: () => new Promise(resolve => { finishPoll = resolve }),
      post: (path, body) => {
        requests.push([path, body])
        return new Promise(resolve => { finishCancel = resolve })
      },
    }, 'plugin/SubtitleManualUpload2')
    const model = useAutoTransferQueue({ pluginApi: ref(api), unwrapResponse: api.unwrapResponse, errorMessage, error, message })
    const original = {
      summary: { pending: 2005, retry_wait: 1, in_progress: 1, completed: 1, active: 2007 },
      tasks: [{ id: 'running', status: 'in_progress' }],
    }
    model.autoTransferQueue.value = original
    const previousWindow = globalThis.window
    try {
      assert.ok((await renderQueue(model)).includes('取消全部排队'), 'count comes from the full queue')
      globalThis.window = { confirm: text => confirms.push(text) > 1 }
      await model.cancelPendingAutoTransferTasks()
      assert.match(confirms[0], /等待重试.*2006.*正在处理.*历史/)
      assert.equal(requests.length, 0)
      const failed = model.cancelPendingAutoTransferTasks()
      finishCancel({ success: false, message: '队列保存失败' })
      await failed
      assert.equal(error.value, '队列保存失败')
      assert.equal(message.value, '')
      assert.equal(model.autoQueueWaitingCount.value, 2006)

      const poll = model.loadAutoTransferQueue()
      const cancel = model.cancelPendingAutoTransferTasks()
      await model.cancelPendingAutoTransferTasks()
      assert.equal(model.autoQueueMutating.value, true)
      assert.equal(requests.length, 2, 'a second click during cancellation is ignored')
      assert.deepEqual(requests[1], ['plugin/SubtitleManualUpload2/auto_transfer_queue/cancel_pending', {}])
      finishCancel({ success: true, message: '已取消 2005 个自动入库任务', data: {
        summary: { active: 1, in_progress: 1, completed: 2 }, tasks: original.tasks, cancelled: 2005,
      } })
      await cancel
      finishPoll({ data: original })
      await poll
      model.applyAutoTransferSummary(original.summary)
      assert.equal(model.autoQueueMutating.value, false)
      assert.equal(model.autoQueueWaitingCount.value, 0)
      assert.equal(model.autoQueueActive.value, true)
      assert.equal(message.value, '已取消 2005 个自动入库任务')
      assert.equal(error.value, '')
      const remaining = await renderQueue(model)
      assert.ok(!remaining.includes('取消全部排队') && remaining.includes('清空历史'))
      await model.cancelPendingAutoTransferTasks()
      assert.equal(confirms.length, 3)
    } finally {
      model.stopAutoQueuePolling()
      if (previousWindow === undefined) delete globalThis.window
      else globalThis.window = previousWindow
    }
    console.log(`${variant}: queue entry, delayed retry, bulk cancellation and stale responses passed`)
  }
} finally {
  await server.close()
}

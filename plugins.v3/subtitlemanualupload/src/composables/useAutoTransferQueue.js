import { computed, ref, watch } from 'vue'

const EMPTY_AUTO_TRANSFER_QUEUE = {
  summary: { total: 0, active: 0, pending: 0, retry_wait: 0, in_progress: 0, completed: 0, skipped: 0, failed: 0 },
  tasks: [],
  rate_limits: {},
  season_package_cache: [],
}

export function createEmptyAutoTransferQueue() {
  return {
    summary: { ...EMPTY_AUTO_TRANSFER_QUEUE.summary },
    tasks: [],
    rate_limits: {},
    season_package_cache: [],
  }
}

export function useAutoTransferQueue({
  pluginApi,
  unwrapResponse,
  errorMessage,
  error,
  message,
}) {
  const autoTransferQueue = ref(createEmptyAutoTransferQueue())
  const autoQueueDialog = ref(false)
  const autoQueueMutating = ref(false)
  const autoQueueActionTaskId = ref('')
  let autoQueueTimer = null
  let requestId = 0
  let hasSnapshot = false

  const autoQueueSummary = computed(() => autoTransferQueue.value?.summary || {})
  const autoQueueTasks = computed(() => autoTransferQueue.value?.tasks || [])
  const autoQueueActive = computed(() => Number(autoQueueSummary.value.active || 0) > 0)
  const autoQueueWaitingCount = computed(() =>
    Number(autoQueueSummary.value.pending || 0) + Number(autoQueueSummary.value.retry_wait || 0)
  )
  const autoQueueSummaryText = computed(() => {
    const parts = []
    if (autoQueueSummary.value.in_progress) parts.push(`${autoQueueSummary.value.in_progress} 个处理中`)
    if (autoQueueSummary.value.pending) parts.push(`${autoQueueSummary.value.pending} 个排队`)
    if (autoQueueSummary.value.retry_wait) parts.push(`${autoQueueSummary.value.retry_wait} 个等待重试`)
    if (autoQueueSummary.value.failed) parts.push(`${autoQueueSummary.value.failed} 个失败`)
    if (autoQueueSummary.value.completed) parts.push(`${autoQueueSummary.value.completed} 个完成`)
    if (autoQueueSummary.value.skipped) parts.push(`${autoQueueSummary.value.skipped} 个跳过`)
    return parts.length ? parts.join(' / ') : '暂无自动入库任务'
  })

  // Idle queues do not poll. Refresh the totals when the dialog opens.
  watch(autoQueueDialog, open => {
    if (open) loadAutoTransferQueue()
  })

  function applyAutoTransferSummary(summary) {
    // The status request can finish after a more recent queue change.
    if (autoQueueMutating.value || hasSnapshot) return
    autoTransferQueue.value = { ...autoTransferQueue.value, summary }
  }

  function stopAutoQueuePolling() {
    if (autoQueueTimer) {
      clearTimeout(autoQueueTimer)
      autoQueueTimer = null
    }
  }

  function scheduleAutoQueuePolling() {
    stopAutoQueuePolling()
    if (!autoQueueActive.value) return
    autoQueueTimer = setTimeout(() => {
      loadAutoTransferQueue()
    }, (autoQueueSummary.value.pending || autoQueueSummary.value.in_progress) ? 3000 : 60000)
  }

  function applySnapshot(response) {
    const snapshot = unwrapResponse(response)
    if (response?.success === false || !snapshot?.summary || !Array.isArray(snapshot.tasks)) {
      throw new Error(response?.message || '未收到有效的自动入库队列数据')
    }
    autoTransferQueue.value = snapshot
    hasSnapshot = true
  }

  async function loadAutoTransferQueue() {
    if (autoQueueMutating.value) return
    const id = ++requestId
    try {
      const response = await pluginApi.value.autoTransferQueue()
      if (id !== requestId) return
      applySnapshot(response)
      scheduleAutoQueuePolling()
    } catch (err) {
      if (id === requestId) error.value = errorMessage(err, '读取自动入库队列失败')
    }
  }

  async function mutateQueue(send, success, failure, taskId = '') {
    // Discard a poll started before this change, even if it returns later.
    requestId++
    stopAutoQueuePolling()
    autoQueueMutating.value = true
    autoQueueActionTaskId.value = taskId
    error.value = ''
    message.value = ''
    try {
      const response = await send()
      applySnapshot(response)
      message.value = response?.message || success
    } catch (err) {
      error.value = errorMessage(err, failure)
    } finally {
      autoQueueMutating.value = false
      autoQueueActionTaskId.value = ''
      scheduleAutoQueuePolling()
    }
  }

  async function retryAutoTransferTask(task, options = {}) {
    if (!task?.id || autoQueueMutating.value) return
    const forceLowConfidence = Boolean(options.forceLowConfidence)
    if (forceLowConfidence && !window.confirm('确认无视智能调轴低可信结果，强制重新处理并直接入库？')) return
    return mutateQueue(
      () => pluginApi.value.retryAutoTransferTask({ task_id: task.id, force_low_confidence: forceLowConfidence }),
      forceLowConfidence ? '已强制重试自动入库任务' : '已重试自动入库任务',
      '重试自动入库任务失败',
      task.id,
    )
  }

  async function cancelPendingAutoTransferTasks() {
    const count = autoQueueWaitingCount.value
    if (!count || autoQueueMutating.value) return
    if (!window.confirm(`确认取消全部排队和等待重试的任务？当前共 ${count} 个。正在处理的任务会继续，历史记录会保留。此操作无法撤销。`)) return
    return mutateQueue(
      () => pluginApi.value.cancelPendingAutoTransferTasks(),
      '已取消全部排队任务',
      '取消排队任务失败',
    )
  }

  async function clearAutoTransferHistory() {
    if (autoQueueMutating.value) return
    if (!window.confirm('确认清空已完成、已跳过和失败的自动入库历史任务？正在处理的任务会保留。')) return
    return mutateQueue(
      () => pluginApi.value.clearAutoTransferHistory(),
      '已清空自动入库历史任务',
      '清空自动入库历史失败',
    )
  }

  return {
    autoTransferQueue,
    autoQueueDialog,
    autoQueueMutating,
    autoQueueActionTaskId,
    autoQueueSummary,
    autoQueueTasks,
    autoQueueActive,
    autoQueueWaitingCount,
    autoQueueSummaryText,
    applyAutoTransferSummary,
    stopAutoQueuePolling,
    scheduleAutoQueuePolling,
    loadAutoTransferQueue,
    retryAutoTransferTask,
    cancelPendingAutoTransferTasks,
    clearAutoTransferHistory,
  }
}

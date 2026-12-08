<script setup>
import { onMounted, onUnmounted, ref } from 'vue'
import { createSubtitleManualUploadApi } from '../api/subtitleManualUploadApi'
import SubHDVerifyDialog from './SubHDVerifyDialog.vue'

const props = defineProps({
  api: { type: Object, required: true },
  pluginId: { type: String, required: true },
})
const state = ref({})
const busy = ref(false)
const code = ref('')
const error = ref('')
let taskId = ''
let timer
let generation = 0
const pluginApi = createSubtitleManualUploadApi(props.api, () => `plugin/${props.pluginId}`)
const formatDate = value => new Date(value).toLocaleString('zh-CN', { hour12: false })

function showError(exc) {
  error.value = exc?.response?.data?.detail || exc?.message || 'SubHD 验证失败'
}

async function loadStatus() {
  state.value = pluginApi.unwrapResponse(await pluginApi.subhdAuthStatus()) || {}
}

async function poll(id, current) {
  try {
    const response = await pluginApi.onlineDownloadStatus({ task_id: id })
    if (generation !== current) return
    const task = pluginApi.unwrapResponse(response)
    code.value = task.code || ''
    if (['downloading', 'wechat'].includes(task.status)) {
      timer = setTimeout(() => poll(id, current), 1200)
      return
    }
    if (task.status === 'failed') error.value = task.error
    if (task.status === 'complete') await loadStatus()
  } catch (exc) {
    if (generation === current) showError(exc)
  }
  if (generation === current) {
    busy.value = false
    code.value = ''
    taskId = ''
  }
}

function follow(id) {
  taskId = id
  busy.value = true
  poll(id, ++generation)
}

async function start() {
  const current = ++generation
  busy.value = true
  error.value = ''
  try {
    const response = await pluginApi.subhdAuthStart()
    if (generation === current) follow(pluginApi.unwrapResponse(response).download_task_id)
  } catch (exc) {
    if (generation === current) {
      showError(exc)
      busy.value = false
    }
  }
}

async function cancel() {
  clearTimeout(timer)
  const current = ++generation
  code.value = ''
  try {
    await pluginApi.onlineDownloadStatus({ task_id: taskId, cancel: true })
  } catch (exc) {
    if (generation === current) showError(exc)
  } finally {
    if (generation === current) {
      busy.value = false
      taskId = ''
    }
  }
}

onMounted(async () => {
  try {
    await loadStatus()
    if (generation === 0 && state.value.download_task_id) follow(state.value.download_task_id)
  } catch (exc) {
    if (generation === 0) showError(exc)
  }
})
onUnmounted(() => {
  generation += 1
  clearTimeout(timer)
})
</script>

<template>
  <div v-if="state.available || error" class="mt-3">
    <div v-if="state.available" class="d-flex align-center flex-wrap ga-3">
      <div class="flex-grow-1 text-body-2">
        <template v-if="state.verified_at">
          <div>验证于 {{ formatDate(state.verified_at) }}</div>
          <div>预计到期 {{ formatDate(state.expires_at) }}</div>
        </template>
        <span v-else>尚无验证记录</span>
      </div>
      <VBtn variant="outlined" color="primary" prepend-icon="mdi-wechat" :loading="busy" @click="start">
        {{ state.verified_at ? '续期验证' : '开始验证' }}
      </VBtn>
    </div>
    <VAlert v-if="error" class="mt-2" type="error" variant="tonal" density="compact" :text="error" />
    <SubHDVerifyDialog :code="code" @cancel="cancel" />
  </div>
</template>

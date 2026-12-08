import { createApp, h, ref } from 'vue'
import Page from './components/Page.vue'
import { PLUGIN_ID } from './editorApi'

async function request(method, endpoint, payload) {
  const response = await fetch('/__demo/' + endpoint, {
    method,
    ...(payload === undefined ? {} : {
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  })
  if (!response.headers.get('Content-Type')?.includes('application/json')) {
    throw new Error('演示接口未连接')
  }
  const data = await response.json()
  if (!response.ok) throw { response: { data } }
  return data
}

const api = {
  get: endpoint => request('GET', endpoint),
  post: (endpoint, payload) => request('POST', endpoint, payload),
  put: (endpoint, payload) => request('PUT', endpoint, payload),
}

createApp({
  setup() {
    const open = ref(true)
    return () => open.value
      ? h(Page, { api, pluginId: PLUGIN_ID, onClose: () => { open.value = false } })
      : h('button', { type: 'button', onClick: () => { open.value = true } }, '打开通知模板')
  },
}).mount('#app')

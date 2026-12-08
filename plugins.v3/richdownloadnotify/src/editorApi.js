export const PLUGIN_ID = 'RichDownloadNotify'

function errorDetail(value) {
  if (typeof value === 'string') return value
  if (Array.isArray(value)) return value.map(item => item.msg).filter(Boolean).join('；')
  return value?.detail ? errorDetail(value.detail) : value?.message || ''
}

export function createEditorApi(api, pluginId) {
  const base = `plugin/${pluginId || PLUGIN_ID}`

  async function request(method, path, payload) {
    if (typeof api?.[method] !== 'function') throw new Error('宿主未提供接口')

    let response
    try {
      response = payload === undefined
        ? await api[method](base + path)
        : await api[method](base + path, payload)
    } catch (error) {
      throw new Error(errorDetail(error?.response?.data) || errorDetail(error) || '请求失败')
    }
    const data = response?.data ?? response
    const failure = [response, data].find(value => value?.success === false || value?.detail)
    if (failure) throw new Error(errorDetail(failure) || '请求失败')
    if (data !== response && response.success === true && data && typeof data === 'object') {
      return { success: true, message: response.message, ...data }
    }
    return data
  }

  return {
    async editor() {
      const data = await request('get', '/editor')
      if (typeof data?.rich_template !== 'string' || typeof data?.plain_template !== 'string') {
        throw new Error('接口未返回模板')
      }
      return data
    },
    async preview(payload) {
      const data = await request('post', '/preview', payload)
      if (typeof data?.html !== 'string') throw new Error('接口未返回预览正文')
      return data.html
    },
    async translate(template) {
      const data = await request('post', '/translate', { template })
      if (typeof data?.template !== 'string') throw new Error('接口未返回转译结果')
      return data.template
    },
    async save(payload) {
      const data = await request('put', '/editor', payload)
      if (data?.success !== true) throw new Error('接口未确认保存')
    },
    async test(payload) {
      const data = await request('post', '/test', payload)
      if (data?.success !== true) throw new Error('接口未确认试发')
      return data.message
    },
  }
}

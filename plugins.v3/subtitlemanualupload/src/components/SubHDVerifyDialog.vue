<script setup>
import { ref, watch } from 'vue'

const props = defineProps({
  code: { type: String, default: '' },
})
defineEmits(['cancel'])
const codeText = ref(null)
const copied = ref(false)
watch(() => props.code, () => { copied.value = false })

async function copyCode() {
  try {
    await navigator.clipboard.writeText(props.code)
    copied.value = true
  } catch {
    const range = document.createRange()
    range.selectNodeContents(codeText.value)
    const selection = window.getSelection()
    selection.removeAllRanges()
    selection.addRange(range)
  }
}
</script>

<template>
  <VDialog :model-value="Boolean(code)" max-width="420" persistent aria-labelledby="subhd-verify-title">
    <VCard rounded="lg">
      <VCardTitle id="subhd-verify-title" class="d-flex align-center ga-3 pt-5">
        <VIcon icon="mdi-wechat" color="success" />
        SubHD 公众号验证
      </VCardTitle>
      <VCardText>
        <p>在微信里把这组六位数字发给公众号 <strong>火星研究社</strong>。</p>
        <div class="d-flex align-center justify-space-between rounded bg-surface-variant px-4 py-2 my-4">
          <strong ref="codeText" class="text-h4 font-monospace">{{ code }}</strong>
          <VBtn
            :icon="copied ? 'mdi-check' : 'mdi-content-copy'"
            :title="copied ? '已复制' : '复制数字'"
            :aria-label="copied ? '已复制' : '复制数字'"
            variant="text"
            @click="copyCode"
          />
        </div>
        <div class="d-flex align-center ga-2 text-body-2" role="status">
          <VProgressCircular indeterminate size="14" width="2" color="success" />
          <span>等待微信确认 · 数字约 5 分钟有效</span>
        </div>
      </VCardText>
      <VDivider />
      <VCardActions class="justify-end">
        <VBtn variant="text" @click="$emit('cancel')">取消验证</VBtn>
      </VCardActions>
    </VCard>
  </VDialog>
</template>

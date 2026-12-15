<script setup>
import { computed } from 'vue'

const props = defineProps({
  modelValue: {
    type: Boolean,
    default: false,
  },
  restartTargets: {
    type: Array,
    default: () => [],
  },
  restartSourcePolicy: {
    type: String,
    default: 'reuse',
  },
  restartSourceOptions: {
    type: Array,
    default: () => [],
  },
  operation: {
    type: String,
    default: '',
  },
  operating: {
    type: Boolean,
    default: false,
  },
})

const emit = defineEmits(['update:modelValue', 'update:restartSourcePolicy', 'confirm'])

const dialog = computed({
  get: () => props.modelValue,
  set: value => emit('update:modelValue', value),
})

const sourcePolicy = computed({
  get: () => props.restartSourcePolicy,
  set: value => emit('update:restartSourcePolicy', value),
})
</script>

<template>
  <VDialog v-model="dialog" max-width="520">
    <VCard rounded="lg" class="restart-card">
      <VCardTitle class="restart-title">重新生成 AI 字幕</VCardTitle>
      <VCardText class="restart-body">
        <VAlert
          class="mb-4"
          type="info"
          variant="tonal"
          density="compact"
          :text="`将重新提交 ${restartTargets.length} 个任务；默认沿用原任务来源，并使用当前最新模型配置。`"
        />
        <VSelect
          :mobile-layout="false"
          v-model="sourcePolicy"
          class="restart-source"
          :items="restartSourceOptions"
          label="字幕来源"
          hint="改选来源会写入来源变体后缀，如 .aiasr.srt 或 .aiembedded.srt"
          persistent-hint
        />
      </VCardText>
      <VCardActions class="restart-actions">
        <VBtn variant="text" @click="dialog = false">取消</VBtn>
        <VBtn
          color="primary"
          variant="tonal"
          :loading="operation === 'restart'"
          :disabled="operating || !restartTargets.length"
          @click="emit('confirm')"
        >
          重新生成
        </VBtn>
      </VCardActions>
    </VCard>
  </VDialog>
</template>

<style scoped>
.restart-card {
  container: autosub-restart / inline-size;
  white-space: normal;
  overflow-wrap: anywhere;
}

.restart-card .restart-title {
  white-space: normal;
}

.restart-actions {
  flex-wrap: wrap;
  justify-content: flex-end;
}

@container autosub-restart (max-width: 400px) {
  .restart-card .restart-body {
    padding: 12px 16px !important;
  }

  .restart-actions button {
    flex: 1 0 auto;
    min-height: 38px;
  }
}
</style>

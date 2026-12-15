<script setup>
import { computed } from 'vue'
import FileLabel from './FileLabel.vue'
import { buildAiStatusDetail } from '../utils/aiStatus'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  mobile: { type: Boolean, default: false },
  aiTaskDialogTarget: { type: Object, default: null },
  compactTargetName: { type: Function, required: true },
  aiSummaryText: { type: String, default: '' },
  aiDialogHasActiveTasks: { type: Boolean, default: false },
  aiCancelling: { type: Boolean, default: false },
  aiAvailable: { type: Boolean, default: false },
  aiDialogTasks: { type: Array, default: () => [] },
  aiDialogHasScopeTargets: { type: Boolean, default: false },
  aiDialogHasExistingTasks: { type: Boolean, default: false },
  aiDialogSelectedAllowedTasks: { type: Array, default: () => [] },
  aiSubmitting: { type: Boolean, default: false },
  aiDialogActionText: { type: String, default: '' },
  aiTasksLoading: { type: Boolean, default: false },
  aiStatus: { type: Object, default: () => ({}) },
  aiRestartSourcePolicy: { type: String, default: '' },
  aiRestartSourceOptions: { type: Array, default: () => [] },
  aiDialogSourceLabel: { type: String, default: '' },
  aiRestartSubtitlePath: { type: String, default: '' },
  aiRestartSubtitleOptions: { type: Array, default: () => [] },
  aiSelectedTaskIds: { type: Array, default: () => [] },
  isAiTaskAllowed: { type: Function, required: true },
  aiTaskIconForTask: { type: Function, required: true },
  aiStatusText: { type: Function, required: true },
})

defineEmits([
  'update:modelValue',
  'update:aiRestartSourcePolicy',
  'update:aiRestartSubtitlePath',
  'update:aiSelectedTaskIds',
  'cancel-dialog-ai-tasks',
  'regenerate-dialog-ai-tasks',
  'load-ai-tasks',
  'regenerate-single-ai-task',
])

const aiStatusDetail = computed(() => buildAiStatusDetail(props.aiStatus))
</script>

<template>
  <VDialog
    :model-value="modelValue"
    :fullscreen="props.mobile"
    :scrollable="props.mobile"
    max-width="860"
    @update:model-value="$emit('update:modelValue', $event)"
  >
    <VCard
      class="ai-task-dialog"
      :class="{ 'smu-mobile-dialog-card': props.mobile }"
      :rounded="props.mobile ? 0 : 'xl'"
    >
      <VCardTitle class="dialog-title">
        <div>
          <FileLabel :text="aiTaskDialogTarget ? `AI 状态 · ${compactTargetName(aiTaskDialogTarget)}` : 'AI 字幕生成状态'" />
          <p>{{ aiSummaryText }} · 状态来自 AI字幕生成(联动版) 队列</p>
        </div>
        <div class="online-title-actions">
          <VBtn
            v-if="aiDialogHasActiveTasks"
            variant="tonal"
            color="error"
            prepend-icon="mdi-cancel"
            :loading="aiCancelling"
            @click="$emit('cancel-dialog-ai-tasks')"
          >
            取消任务
          </VBtn>
          <VBtn
            v-if="aiAvailable && (aiDialogHasScopeTargets || aiTaskDialogTarget || aiDialogTasks.length)"
            variant="tonal"
            color="warning"
            prepend-icon="mdi-robot-happy-outline"
            :disabled="aiDialogHasExistingTasks && !aiDialogSelectedAllowedTasks.length"
            :loading="aiSubmitting"
            @click="$emit('regenerate-dialog-ai-tasks')"
          >
            {{ aiDialogActionText }}
          </VBtn>
          <VBtn
            variant="tonal"
            color="primary"
            icon="mdi-refresh"
            title="刷新任务"
            aria-label="刷新任务"
            :loading="aiTasksLoading"
            @click="$emit('load-ai-tasks')"
          />
        </div>
        <VBtn class="dialog-close-btn" icon="mdi-close" aria-label="关闭任务" variant="text" @click="$emit('update:modelValue', false)" />
      </VCardTitle>
      <VDivider />
      <VCardText>
        <VAlert
          v-if="!aiAvailable"
          class="mb-4"
          type="warning"
          variant="tonal"
          :text="aiStatusDetail"
        />
        <div v-if="aiAvailable && (aiDialogHasScopeTargets || aiTaskDialogTarget || aiDialogTasks.length)" class="ai-restart-options">
          <VSelect
            :mobile-layout="false"
            :model-value="aiRestartSourcePolicy"
            :items="aiRestartSourceOptions"
            :label="aiDialogSourceLabel"
            density="comfortable"
            hint="改选来源会写入来源变体后缀，如 .aiasr.srt 或 .aiembedded.srt"
            persistent-hint
            @update:model-value="$emit('update:aiRestartSourcePolicy', $event)"
          />
          <VSelect
            :mobile-layout="false"
            v-if="aiRestartSourcePolicy === 'matched_external'"
            :model-value="aiRestartSubtitlePath"
            class="mt-3"
            :items="aiRestartSubtitleOptions"
            label="外挂字幕"
            density="comfortable"
            :hint="aiRestartSubtitleOptions.length ? '使用这条外挂 SRT 作为 AI 翻译来源' : '当前集没有可用于 AI 翻译的 SRT 外挂字幕'"
            persistent-hint
            :disabled="!aiRestartSubtitleOptions.length"
            @update:model-value="$emit('update:aiRestartSubtitlePath', $event)"
          >
            <template #selection="{ item }">
              <span class="text-truncate" :title="item.title">{{ item.title }}</span>
            </template>
            <template #item="{ item, props: optionProps }">
              <VListItem v-bind="optionProps">
                <template #title><span class="text-wrap text-break">{{ item.title }}</span></template>
              </VListItem>
            </template>
          </VSelect>
        </div>
        <div v-if="aiDialogTasks.length" class="ai-task-list">
          <div
            v-for="task in aiDialogTasks"
            :key="task.task_id"
            class="ai-task-row"
            :class="`ai-${task.status}`"
          >
            <VCheckbox
              :model-value="aiSelectedTaskIds"
              :value="task.task_id"
              density="compact"
              hide-details
              :disabled="!isAiTaskAllowed(task)"
              @update:model-value="$emit('update:aiSelectedTaskIds', $event)"
            />
            <div class="ai-task-badge">
              <VIcon :icon="aiTaskIconForTask(task)" />
            </div>
            <div class="ai-task-main">
              <strong><FileLabel :text="task.target_label || task.video_name || '未知视频'" /></strong>
              <span v-if="task.source_asset_name || task.source_subtitle_name">
                <FileLabel :text="`字幕源：${task.source_asset_name || task.source_subtitle_name}`" />
              </span>
              <span v-else>{{ task.resolved_source_label || task.source_policy_label }}</span>
              <span v-if="task.output_name"><FileLabel :text="`输出：${task.output_name}`" /></span>
              <p>{{ aiStatusText(task) }}</p>
            </div>
            <div class="ai-task-time">
              <VChip size="small" variant="tonal">{{ task.status_label }}</VChip>
              <span>{{ task.complete_time || task.add_time || '-' }}</span>
              <VBtn
                size="small"
                variant="tonal"
                color="warning"
                :disabled="!isAiTaskAllowed(task)"
                :loading="aiSubmitting"
                @click="$emit('regenerate-single-ai-task', task)"
              >
                重新生成
              </VBtn>
            </div>
          </div>
        </div>
        <div v-else class="empty-state">
          当前资源还没有 AI 字幕生成任务。可以点击单集 AI 图标，或使用上方“AI 生成”批量提交。
        </div>
      </VCardText>
    </VCard>
  </VDialog>
</template>

<style scoped>
.ai-task-dialog {
  background: var(--smu-dialog-bg);
  color: var(--smu-text);
  backdrop-filter: blur(16px);
}

.dialog-title {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, auto) 40px;
  align-items: start;
  gap: 12px;
}

.dialog-title > div:first-child {
  min-width: 0;
}

.dialog-title p {
  margin: 4px 0 0;
  color: var(--smu-text-muted);
  font-size: 12px;
  font-weight: 400;
}

.online-title-actions {
  display: flex;
  min-width: 0;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
  flex-wrap: wrap;
}

.dialog-close-btn {
  justify-self: end;
}

.ai-task-list {
  display: grid;
  gap: 10px;
}

.ai-restart-options {
  margin-bottom: 14px;
}

.ai-task-row {
  display: grid;
  grid-template-columns: auto 42px minmax(0, 1fr) auto;
  gap: 12px;
  align-items: center;
  padding: 12px;
  border: 1px solid var(--smu-border);
  border-radius: 18px;
  background: var(--smu-card-bg);
}

.ai-task-row.ai-in_progress,
.ai-task-row.ai-pending {
  border-color: rgba(var(--v-theme-warning), 0.32);
  background: var(--smu-warning-soft);
}

.ai-task-row.ai-completed {
  border-color: rgba(var(--v-theme-success), 0.30);
  background: var(--smu-success-soft);
}

.ai-task-row.ai-failed {
  border-color: rgba(var(--v-theme-error), 0.32);
  background: var(--smu-error-soft);
}

.ai-task-row.ai-cancelled {
  border-color: var(--smu-border-strong);
  background: var(--smu-card-bg-disabled);
}

.ai-task-badge {
  display: grid;
  width: 42px;
  height: 42px;
  place-items: center;
  border-radius: 999px;
  background: var(--smu-accent);
  color: var(--smu-accent-text);
}

.ai-task-main {
  min-width: 0;
}

.ai-task-main strong,
.ai-task-main span,
.ai-task-main p {
  display: block;
}

.ai-task-main strong {
  font-weight: 900;
  word-break: break-word;
}

.ai-task-main span,
.ai-task-main p,
.ai-task-time span {
  color: var(--smu-text-muted);
  font-size: 12px;
}

.ai-task-main p {
  margin: 4px 0 0;
}

.ai-task-time {
  display: grid;
  justify-items: end;
  gap: 6px;
}

.empty-state {
  padding: 28px 18px;
  border-radius: 22px;
  background: var(--smu-card-bg-soft);
  color: var(--smu-text-muted);
  text-align: center;
}

@media (max-width: 900px) {
  .dialog-title {
    white-space: normal;
    overflow-wrap: anywhere;
    grid-template-columns: minmax(0, 1fr) 40px;
  }

  .online-title-actions {
    grid-column: 1 / -1;
    grid-row: 2;
    width: 100%;
    justify-content: flex-end;
  }

  .dialog-close-btn {
    grid-column: 2;
    grid-row: 1;
  }
}

@media (max-width: 720px) {
  .ai-task-list {
    grid-template-columns: minmax(0, 1fr);
    overflow-wrap: anywhere;
  }

  .online-title-actions button:not(:last-child) {
    flex: 1 0 auto;
    min-width: 0;
    padding-inline: 8px;
    letter-spacing: normal;
  }

  .ai-task-row {
    grid-template-columns: auto 42px minmax(0, 1fr);
  }

  .ai-task-time {
    grid-column: 1 / -1;
    justify-items: start;
  }
}
</style>

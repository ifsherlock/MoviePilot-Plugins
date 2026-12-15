<script setup>
import { reactive } from 'vue'

defineProps({
  loading: {
    type: Boolean,
    default: false,
  },
  tasks: {
    type: Array,
    default: () => [],
  },
  visibleTasks: {
    type: Array,
    default: () => [],
  },
  selectedTaskIds: {
    type: Array,
    default: () => [],
  },
  operating: {
    type: Boolean,
    default: false,
  },
  canCancelTask: {
    type: Function,
    default: () => false,
  },
  canRestartTask: {
    type: Function,
    default: () => false,
  },
  canDeleteTask: {
    type: Function,
    default: () => false,
  },
})

const emit = defineEmits(['toggle-task', 'cancel', 'restart', 'delete'])

function statusColor(task) {
  return {
    pending: 'info',
    in_progress: 'warning',
    completed: 'success',
    failed: 'error',
    cancelled: 'default',
    ignored: 'default',
    no_audio: 'default',
  }[task?.status] || 'default'
}

const expanded = reactive(new Set())

function toggleDetails(id) {
  if (expanded.has(id)) expanded.delete(id)
  else expanded.add(id)
}

// 分段只影响省略位置，展开时按原顺序显示完整文件名。
function nameParts(name) {
  const text = String(name || '未知视频')
  const suffix = text.match(/\.[a-z0-9]{1,8}$/i)?.[0] || ''
  const stem = text.slice(0, text.length - suffix.length)
  const episode = stem.match(/S\d{1,3}E\d{1,4}|第\s*\d+\s*[集话話]|\bEP?\d{1,4}(?!\d)/i)
  if (!episode) return { prefix: stem, suffix }
  return {
    prefix: stem.slice(0, episode.index),
    episode: episode[0],
    extra: stem.slice(episode.index + episode[0].length),
    suffix,
  }
}

function sourceText(task) {
  const source = task.resolved_source_label || task.source_policy_label
  const asset = task.source_asset_name || task.source_subtitle_name
  return [source, asset].filter(Boolean).join(' · ')
}
</script>

<template>
  <div v-if="loading && !tasks.length" class="empty-state">正在读取任务...</div>
  <div v-else-if="!tasks.length" class="empty-state">暂无 AI 字幕任务</div>
  <div v-else-if="!visibleTasks.length" class="empty-state">当前筛选暂无任务</div>
  <div v-else class="task-list">
    <div
      v-for="task in visibleTasks"
      :key="task.task_id"
      class="task-row"
      :class="{ selected: selectedTaskIds.includes(task.task_id) }"
    >
      <VCheckbox
        class="task-check"
        :aria-label="`选择 ${task.video_name || '未知视频'}`"
        :model-value="selectedTaskIds.includes(task.task_id)"
        density="compact"
        hide-details
        @update:model-value="value => emit('toggle-task', task, value)"
      />
      <div class="task-main">
        <button
          type="button"
          class="task-summary"
          :aria-expanded="expanded.has(task.task_id)"
          @click="toggleDetails(task.task_id)"
        >
          <span class="task-title">
            <strong class="task-name" :title="task.video_name">
              <template v-for="(part, key) in nameParts(task.video_name)" :key="key">
                <span v-if="part" :class="`name-${key}`">{{ part }}</span>
              </template>
            </strong>
            <VChip class="task-status" size="x-small" variant="tonal" :color="statusColor(task)">
              {{ task.status_label || task.status }}
            </VChip>
            <VIcon class="task-chevron" size="18" icon="mdi-chevron-down" />
          </span>
          <span v-if="task.video_file" class="task-path">{{ task.video_file }}</span>
          <span class="task-meta">
            <span>{{ task.source_label || task.source }}</span>
            <span v-if="sourceText(task)">{{ sourceText(task) }}</span>
            <span v-if="task.output_name">输出：{{ task.output_name }}</span>
            <span class="task-time">添加：{{ task.add_time || '-' }}</span>
            <span class="task-time">完成：{{ task.complete_time || '-' }}</span>
          </span>
        </button>
        <VTooltip v-if="task.status === 'failed' && task.message" location="top" max-width="min(560px, 90vw)">
          <template #activator="{ props: tooltipProps }">
            <div v-bind="tooltipProps" class="task-message task-message-error">{{ task.message }}</div>
          </template>
          <span class="task-error-text">{{ task.message }}</span>
        </VTooltip>
        <div v-else-if="task.message" class="task-message">{{ task.message }}</div>
      </div>
      <div class="task-actions">
        <VBtn
          size="small"
          color="warning"
          variant="tonal"
          :disabled="!canCancelTask(task) || operating"
          @click="emit('cancel', task)"
        >
          取消
        </VBtn>
        <VBtn
          size="small"
          aria-label="重新生成（重试）"
          color="primary"
          variant="tonal"
          :disabled="!canRestartTask(task) || operating"
          @click="emit('restart', task)"
        >
          <span class="action-long">重新生成</span><span class="action-short">重试</span>
        </VBtn>
        <VBtn
          size="small"
          color="error"
          variant="tonal"
          :disabled="!canDeleteTask(task) || operating"
          @click="emit('delete', task)"
        >
          删除
        </VBtn>
      </div>
    </div>
  </div>
</template>

<style scoped>
.task-list {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 10px;
}

.task-row {
  display: grid;
  grid-template-columns: 42px minmax(0, 1fr) auto;
  gap: 12px;
  align-items: center;
  border: 1px solid rgba(var(--v-border-color), 0.16);
  border-radius: 8px;
  background: rgb(var(--v-theme-surface));
  padding: 12px;
}

.task-row.selected {
  border-color: rgba(var(--v-theme-primary), 0.45);
}

.task-check {
  align-self: start;
}

.task-main,
.task-meta > span {
  min-width: 0;
  max-width: 100%;
}

.task-summary {
  display: block;
  width: 100%;
  padding: 0;
  border: 0;
  background: transparent;
  color: inherit;
  font: inherit;
  text-align: start;
  white-space: normal;
  overflow-wrap: anywhere;
  cursor: pointer;
}

.task-summary:focus-visible {
  outline: 2px solid rgb(var(--v-theme-primary));
  outline-offset: 2px;
}

.task-title {
  display: flex;
  gap: 8px;
  align-items: center;
  min-height: 40px;
}

.task-name {
  min-width: 0;
  flex: 1;
}

.task-status,
.task-chevron {
  flex: none;
}

.task-summary[aria-expanded="true"] .task-chevron {
  transform: rotate(180deg);
}

.task-path {
  display: block;
  color: rgba(var(--v-theme-on-surface), 0.74);
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
  line-height: 1.55;
}

.task-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 10px;
  margin-top: 6px;
  color: rgba(var(--v-theme-on-surface), 0.68);
  font-size: 12px;
}

.task-summary[aria-expanded="true"] {
  user-select: text;
  white-space: pre-wrap;
}

.task-summary[aria-expanded="true"] .task-meta {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
}

.task-summary[aria-expanded="true"] ~ .task-message,
.task-error-text {
  display: block;
  overflow-wrap: anywhere;
  white-space: pre-wrap;
}

.task-message {
  display: -webkit-box;
  margin-top: 7px;
  overflow: hidden;
  color: rgba(var(--v-theme-on-surface), 0.68);
  font-size: 12px;
  line-height: 1.5;
  overflow-wrap: anywhere;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
}

.task-message-error {
  color: rgb(var(--v-theme-error));
  cursor: help;
}

.action-short {
  display: none;
}

.task-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.empty-state {
  border: 1px dashed rgba(var(--v-border-color), 0.28);
  border-radius: 8px;
  color: rgba(var(--v-theme-on-surface), 0.62);
  padding: 28px;
  text-align: center;
}

@container autosub (max-width: 760px) {
  .task-row {
    grid-template-columns: 32px minmax(0, 1fr);
    gap: 8px 4px;
    padding: 6px 10px 10px;
  }

  .task-title {
    gap: 4px;
    font-size: 0.9375rem;
  }

  .task-summary[aria-expanded="false"] .task-name {
    display: flex;
    overflow: hidden;
    white-space: pre;
  }

  .task-summary[aria-expanded="false"] :is(.name-prefix, .name-extra, .task-path, .task-meta > span) {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .task-summary[aria-expanded="false"] :is(.name-episode, .name-suffix) {
    flex: none;
  }

  .task-summary[aria-expanded="false"] .name-extra {
    flex-shrink: 4;
    max-width: 34%;
  }

  .task-summary[aria-expanded="false"] .task-time {
    display: none;
  }

  .task-actions {
    grid-column: 1 / -1;
    gap: 6px;
  }

  .task-actions button {
    flex: 1 0 auto;
    min-height: 40px;
    padding-inline: 8px;
  }
}

@container autosub (max-width: 480px) {
  .task-check {
    grid-area: 1 / 1;
    z-index: 1;
  }

  .task-main {
    grid-area: 1 / 1 / 2 / -1;
  }

  .task-title {
    padding-inline-start: 36px;
  }

  .action-short {
    display: inline;
  }

  .action-long {
    display: none;
  }
}

@container autosub (max-width: 320px) {
  .task-title {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
    grid-template-rows: 40px auto;
    gap: 0;
    padding-inline-start: 0;
    margin-bottom: 4px;
  }

  .task-status {
    justify-self: start;
    margin-inline-start: 36px;
  }

  .task-name {
    grid-area: 2 / 1 / 3 / -1;
  }
}
</style>

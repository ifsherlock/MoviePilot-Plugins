<script setup>
import { computed } from 'vue'

const props = defineProps({
  status: {
    type: Object,
    default: () => ({}),
  },
  sortOrder: {
    type: String,
    default: 'desc',
  },
  visibleTasks: {
    type: Array,
    default: () => [],
  },
  allVisibleSelected: {
    type: Boolean,
    default: false,
  },
  cancellableSelected: {
    type: Array,
    default: () => [],
  },
  restartableSelected: {
    type: Array,
    default: () => [],
  },
  deletableSelected: {
    type: Array,
    default: () => [],
  },
  operating: {
    type: Boolean,
    default: false,
  },
  operation: {
    type: String,
    default: '',
  },
  loading: {
    type: Boolean,
    default: false,
  },
})

const emit = defineEmits([
  'update:sortOrder',
  'toggle-all',
  'cancel-selected',
  'restart-selected',
  'delete-selected',
  'refresh',
  'close',
])

const sortLabel = computed(() => props.sortOrder === 'desc' ? '最新在前，切换为最早在前' : '最早在前，切换为最新在前')
const selectLabel = computed(() => props.allVisibleSelected ? '取消全选' : '全选')

function toggleSortOrder() {
  emit('update:sortOrder', props.sortOrder === 'desc' ? 'asc' : 'desc')
}
</script>

<template>
  <header class="autosub-toolbar">
    <div class="toolbar-heading">
      <div class="toolbar-title">AI字幕生成(联动版)</div>
      <div class="toolbar-subtitle">{{ status.message || '查看任务数据' }}</div>
    </div>
    <div class="toolbar-controls">
      <div class="toolbar-selection">
        <VBtn
          variant="tonal"
          :icon="sortOrder === 'desc' ? 'mdi-sort-clock-descending' : 'mdi-sort-clock-ascending'"
          :aria-label="sortLabel"
          :title="sortLabel"
          @click="toggleSortOrder"
        />
        <VBtn
          variant="tonal"
          :icon="allVisibleSelected ? 'mdi-checkbox-multiple-marked-outline' : 'mdi-checkbox-multiple-blank-outline'"
          :aria-label="selectLabel"
          :title="selectLabel"
          :aria-pressed="allVisibleSelected"
          :disabled="!visibleTasks.length"
          @click="emit('toggle-all')"
        />
      </div>
      <div class="toolbar-batch" role="group" aria-label="批量操作">
        <VBtn
          aria-label="批量取消"
          color="warning"
          variant="tonal"
          :disabled="!cancellableSelected.length || operating"
          :loading="operation === 'cancel'"
          @click="emit('cancel-selected')"
        >
          <VIcon class="toolbar-icon" start icon="mdi-cancel" /><span class="toolbar-long">批量</span>取消
        </VBtn>
        <VBtn
          color="primary"
          variant="tonal"
          aria-label="批量重新生成（批量重试）"
          :disabled="!restartableSelected.length || operating"
          :loading="operation === 'restart'"
          @click="emit('restart-selected')"
        >
          <VIcon class="toolbar-icon" start icon="mdi-restart" />
          <span class="toolbar-long">批量重新生成</span>
          <span class="toolbar-short">重试</span>
        </VBtn>
        <VBtn
          aria-label="批量删除"
          color="error"
          variant="tonal"
          :disabled="!deletableSelected.length || operating"
          :loading="operation === 'delete'"
          @click="emit('delete-selected')"
        >
          <VIcon class="toolbar-icon" start icon="mdi-delete-outline" /><span class="toolbar-long">批量</span>删除
        </VBtn>
      </div>
    </div>
    <div class="toolbar-utilities">
      <VBtn icon="mdi-refresh" aria-label="刷新" variant="text" :loading="loading" @click="emit('refresh')" />
      <VBtn icon="mdi-close" aria-label="关闭" variant="text" @click="emit('close')" />
    </div>
  </header>
</template>

<style scoped>
.autosub-toolbar {
  position: sticky;
  top: 0;
  z-index: 10;
  display: grid;
  grid-template-columns: minmax(12rem, 1fr) minmax(0, max-content) auto;
  align-items: center;
  gap: 8px;
  padding: 4px 8px 4px 12px;
  background: rgb(var(--v-theme-surface));
  white-space: normal;
  overflow-wrap: anywhere;
}

.toolbar-title {
  font-size: 1.25rem;
  font-weight: 500;
  line-height: 1.4;
}

.toolbar-subtitle {
  color: rgba(var(--v-theme-on-surface), 0.62);
  font-size: 12px;
  line-height: 1.3;
}

.toolbar-controls,
.toolbar-selection,
.toolbar-batch,
.toolbar-utilities {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}

.toolbar-selection button {
  width: 40px;
  height: 40px;
}

.toolbar-short {
  display: none;
}

@container autosub (max-width: 1040px) {
  .autosub-toolbar {
    grid-template-columns: minmax(0, 1fr) auto;
    padding: 8px 12px;
  }

  .toolbar-utilities {
    grid-area: 1 / 2;
    gap: 0;
  }

  .toolbar-controls {
    grid-column: 1 / -1;
  }

  .toolbar-batch {
    flex: 1 1 auto;
  }

  .toolbar-controls button {
    flex: 1 0 auto;
    padding-inline: 10px;
    min-height: 40px;
  }
}

@container autosub (max-width: 640px) {
  .autosub-toolbar {
    padding: 6px 10px 10px;
  }

  .toolbar-title {
    font-size: 1rem;
    font-weight: 600;
  }

  .toolbar-controls button {
    flex: 1 0 max-content;
    min-width: 0;
    font-size: 0.8125rem;
    letter-spacing: normal;
    padding-inline: 6px;
  }

  .toolbar-short {
    display: inline;
  }

  .toolbar-batch .toolbar-icon,
  .toolbar-long {
    display: none;
  }
}
</style>

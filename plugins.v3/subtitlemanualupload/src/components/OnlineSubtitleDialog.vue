<script setup>
import FileLabel from './FileLabel.vue'
import MultiSelect from './MultiSelect.vue'
import SubHDVerifyDialog from './SubHDVerifyDialog.vue'

defineProps({
  modelValue: { type: Boolean, default: false },
  mobile: { type: Boolean, default: false },
  onlineTitle: { type: String, default: '' },
  onlineTargets: { type: Array, default: () => [] },
  selectedOnlineResults: { type: Array, default: () => [] },
  onlineAiDownloading: { type: Boolean, default: false },
  onlinePreviewDownloading: { type: Boolean, default: false },
  subhdWechatCode: { type: String, default: '' },
  canSubmitOnlineAiTranslate: { type: Boolean, default: false },
  onlineDownloading: { type: Boolean, default: false },
  onlineKeyword: { type: String, default: '' },
  onlineSelectedProviders: { type: Array, default: () => [] },
  onlineProviderItems: { type: Array, default: () => [] },
  onlineSearching: { type: Boolean, default: false },
  onlineError: { type: String, default: '' },
  onlineMessages: { type: Array, default: () => [] },
  onlineMessageType: { type: String, default: 'info' },
  hasOnlineResults: { type: Boolean, default: false },
  filteredOnlineResults: { type: Array, default: () => [] },
  onlineResults: { type: Array, default: () => [] },
  onlineLanguageFilter: { type: String, default: 'all' },
  onlineLanguageFilterItems: { type: Array, default: () => [] },
  onlineProviderFilter: { type: String, default: 'all' },
  onlineProviderFilterItems: { type: Array, default: () => [] },
  onlineProviderProgressItems: { type: Array, default: () => [] },
  selectedOnlineResultIds: { type: Array, default: () => [] },
  onlineManualLinks: { type: Array, default: () => [] },
  onlineAiConfirmDialog: { type: Boolean, default: false },
  onlineAiConfirmText: { type: String, default: '' },
  providerProgressColor: { type: Function, required: true },
  providerProgressText: { type: Function, required: true },
  providerName: { type: Function, required: true },
  onlineResultKey: { type: Function, required: true },
  onlineResultMeta: { type: Function, required: true },
  isOnlineResultDownloadable: { type: Function, required: true },
})

defineEmits([
  'update:modelValue',
  'update:onlineKeyword',
  'update:onlineSelectedProviders',
  'update:onlineLanguageFilter',
  'update:onlineProviderFilter',
  'update:onlineAiConfirmDialog',
  'download-online-preview',
  'request-online-ai-translate',
  'stop-online-download',
  'close-online-dialog',
  'run-online-search',
  'stop-online-search',
  'toggle-online-result',
  'confirm-online-ai-translate',
])
</script>

<template>
  <VDialog
    :model-value="modelValue"
    :fullscreen="mobile"
    :scrollable="mobile"
    max-width="1080"
    @update:model-value="$emit('update:modelValue', $event)"
  >
    <VCard
      class="online-dialog"
      :class="{ 'smu-mobile-dialog-card': mobile }"
      :rounded="mobile ? 0 : 'xl'"
    >
      <VCardTitle class="dialog-title" :class="{ 'mobile-online-dialog-title': mobile }">
        <VBtn
          v-if="mobile"
          class="mobile-online-back-btn"
          icon="mdi-arrow-left"
          variant="text"
          title="退出搜索"
          aria-label="退出搜索"
          @click="$emit('close-online-dialog')"
        />
        <div class="online-dialog-heading">
          <FileLabel :text="onlineTitle || '在线字幕搜索'" />
          <p v-if="mobile">{{ onlineTargets.length }} 个目标 · 已选 {{ selectedOnlineResults.length }} 条字幕</p>
          <p v-else>{{ onlineTargets.length }} 个目标 · 下载会进入匹配预览，提交 AI 翻译会直接进入 AI 状态</p>
        </div>
        <div class="online-title-actions">
          <VBtn
            color="success"
            :disabled="!selectedOnlineResults.length || onlineAiDownloading"
            :loading="onlinePreviewDownloading"
            @click="$emit('download-online-preview')"
          >
            {{ mobile ? '下载预览' : '下载并生成预览' }}
          </VBtn>
          <VBtn
            color="primary"
            variant="tonal"
            :disabled="!canSubmitOnlineAiTranslate || onlinePreviewDownloading"
            :loading="onlineAiDownloading"
            @click="$emit('request-online-ai-translate')"
          >
            {{ mobile ? 'AI 翻译' : '提交 AI 翻译' }}
          </VBtn>
          <VBtn
            v-if="onlineDownloading"
            color="warning"
            variant="tonal"
            @click="$emit('stop-online-download')"
          >
            停止等待
          </VBtn>
          <VBtn
            v-if="!mobile"
            icon="mdi-close"
            variant="text"
            @click="$emit('close-online-dialog')"
          />
        </div>
      </VCardTitle>
      <VDivider />
      <VCardText class="online-body">
        <div class="online-search-actions">
          <VTextField
            :model-value="onlineKeyword"
            :mobile-layout="false"
            class="online-keyword"
            label="关键词（可选）"
            placeholder="留空自动匹配"
            variant="outlined"
            density="comfortable"
            hide-details
            clearable
            @update:model-value="$emit('update:onlineKeyword', $event)"
            @keyup.enter="$emit('run-online-search')"
          />
          <MultiSelect
            :model-value="onlineSelectedProviders"
            :items="onlineProviderItems"
            label="字幕源"
            variant="outlined"
            density="comfortable"
            hide-details
            @update:model-value="$emit('update:onlineSelectedProviders', $event)"
          />
          <VBtn
            v-if="onlineSearching"
            color="warning"
            variant="tonal"
            @click="$emit('stop-online-search')"
          >
            停止搜索
          </VBtn>
          <VBtn
            v-else
            color="primary"
            :icon="mobile ? 'mdi-magnify' : false"
            title="搜索字幕"
            aria-label="搜索字幕"
            :disabled="!onlineSelectedProviders.length"
            :text="mobile ? undefined : '搜索'"
            @click="$emit('run-online-search')"
          />
        </div>
        <SubHDVerifyDialog :code="subhdWechatCode" @cancel="$emit('stop-online-download')" />
        <VAlert
          v-if="onlineError"
          class="mb-4"
          type="error"
          variant="tonal"
          :text="onlineError"
        />
        <VAlert
          v-if="onlineMessages.length"
          class="online-message-summary"
          :type="onlineMessageType"
          variant="tonal"
          density="compact"
        >
          <details>
            <summary>字幕源{{ onlineMessageType === 'warning' ? '异常' : '提示' }} · {{ onlineMessages.length }} 条</summary>
            <p v-for="(entry, index) in onlineMessages" :key="index">
              {{ entry.provider ? `${providerName(entry.provider)}：` : '' }}{{ entry.message }}
            </p>
          </details>
        </VAlert>

        <div class="online-layout">
          <section class="online-results-panel">
            <div class="online-panel-head">
              <div>
                <div v-if="!mobile" class="section-kicker">自动搜索</div>
                <h3>{{ mobile ? '搜索结果' : '选择要下载的字幕' }}</h3>
              </div>
              <span>{{ hasOnlineResults ? `${filteredOnlineResults.length}/${onlineResults.length} 条结果` : '暂无结果' }}</span>
            </div>
            <div v-if="mobile && hasOnlineResults" class="online-mobile-filters">
              <VSelect
                :model-value="onlineLanguageFilter"
                :items="onlineLanguageFilterItems"
                :mobile-layout="false"
                label="语言"
                density="compact"
                hide-details
                @update:model-value="$emit('update:onlineLanguageFilter', $event)"
              >
                <template #selection="{ item }">
                  <span class="text-truncate" :title="item.title">{{ item.title }}</span>
                </template>
              </VSelect>
              <VSelect
                :model-value="onlineProviderFilter"
                :items="onlineProviderFilterItems"
                :mobile-layout="false"
                label="来源"
                density="compact"
                hide-details
                @update:model-value="$emit('update:onlineProviderFilter', $event)"
              >
                <template #selection="{ item }">
                  <span class="text-truncate" :title="item.title">{{ item.title }}</span>
                </template>
              </VSelect>
            </div>
            <template v-else-if="hasOnlineResults">
              <p class="online-filter-hint">语言、来源各选一项，同时满足；中文仅含单语，双语单独分类。</p>
              <VChipGroup
                :model-value="onlineLanguageFilter"
                class="online-provider-filter"
                column
                mandatory
                selected-class="online-provider-filter-active"
                @update:model-value="$emit('update:onlineLanguageFilter', $event)"
              >
                <VChip
                  v-for="item in onlineLanguageFilterItems"
                  :key="item.value"
                  :value="item.value"
                  size="small"
                  variant="tonal"
                >
                  {{ item.title }}
                </VChip>
              </VChipGroup>
              <VChipGroup
                :model-value="onlineProviderFilter"
                class="online-provider-filter"
                column
                mandatory
                selected-class="online-provider-filter-active"
                @update:model-value="$emit('update:onlineProviderFilter', $event)"
              >
                <VChip
                  v-for="item in onlineProviderFilterItems"
                  :key="item.value"
                  :value="item.value"
                  size="small"
                  variant="tonal"
                >
                  {{ item.title }}
                </VChip>
              </VChipGroup>
            </template>
            <div v-if="onlineProviderProgressItems.length && (!mobile || onlineSearching)" class="online-provider-progress">
              <VChip
                v-for="item in onlineProviderProgressItems"
                :key="item.provider"
                size="small"
                variant="tonal"
                :color="providerProgressColor(item.state)"
              >
                {{ providerName(item.provider) }} · {{ providerProgressText(item.state) }}
              </VChip>
            </div>

            <div v-if="onlineSearching && !filteredOnlineResults.length" class="online-loading">
              {{ mobile ? '正在搜索字幕' : '正在从 API 搜索字幕，先返回的结果会先显示...' }}
            </div>
            <div v-if="filteredOnlineResults.length" class="online-result-list">
              <div
                v-for="item in filteredOnlineResults"
                :key="onlineResultKey(item)"
                class="online-result-card"
                :class="{
                  active: selectedOnlineResultIds.includes(onlineResultKey(item)),
                  disabled: !isOnlineResultDownloadable(item),
                }"
              >
                <VCheckbox
                  :model-value="selectedOnlineResultIds.includes(onlineResultKey(item))"
                  density="compact"
                  hide-details
                  :disabled="!isOnlineResultDownloadable(item)"
                  @update:model-value="value => $emit('toggle-online-result', item, value)"
                />
                <div class="online-result-main">
                  <div class="online-result-title">
                    <FileLabel v-if="mobile" :text="item.title" />
                    <template v-else>{{ item.title }}</template>
                  </div>
                  <div class="online-result-meta">
                    <span>{{ providerName(item.provider) }}</span>
                    <span>{{ onlineResultMeta(item) }}</span>
                    <span v-if="!isOnlineResultDownloadable(item)" class="online-manual-badge">
                      需手动下载
                    </span>
                  </div>
                  <p v-if="item.note">{{ item.note }}</p>
                  <p v-if="item.match_detail" class="online-match-detail">{{ item.match_detail }}</p>
                </div>
                <a
                  v-if="item.page_url"
                  class="online-open-link"
                  title="查看原网页"
                  aria-label="查看原网页"
                  :href="item.page_url"
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  <VIcon v-if="mobile" icon="mdi-open-in-new" size="18" />
                  <template v-else>查看</template>
                </a>
              </div>
            </div>
            <div v-else-if="!onlineSearching" class="empty-state">
              {{ hasOnlineResults ? '当前平台筛选下没有结果。' : (mobile ? '搜索无结果，请手动搜索' : '没有可自动下载的字幕结果。可以换关键词重试，或使用右侧手动搜索。') }}
            </div>
          </section>

          <aside class="manual-links-panel">
            <div class="section-kicker">手动搜索</div>
            <h3>跳转字幕站</h3>
            <p>自动搜索失败或源站需要验证时，可打开链接下载字幕包后回到本页上传。</p>
            <div
              v-for="provider in onlineManualLinks"
              :key="provider.provider"
              class="manual-provider"
            >
              <div class="manual-provider-head">
                <strong>{{ provider.name }}</strong>
              </div>
              <div class="manual-keywords">
                <a
                  v-for="link in provider.links"
                  :key="`${provider.provider}-${link.keyword}`"
                  :href="link.url"
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  {{ link.keyword }}
                </a>
              </div>
            </div>
          </aside>
        </div>
      </VCardText>
    </VCard>
  </VDialog>

  <VDialog
    :model-value="onlineAiConfirmDialog"
    max-width="520"
    @update:model-value="$emit('update:onlineAiConfirmDialog', $event)"
  >
    <VCard rounded="lg">
      <VCardTitle class="dialog-title compact">
        <div>
          <span>确认提交 AI 翻译</span>
          <p>{{ onlineAiConfirmText }}</p>
        </div>
      </VCardTitle>
      <VDivider />
      <VCardText>
        <VAlert
          type="warning"
          variant="tonal"
          text="确认后会在后台下载所选外语字幕，智能调轴后提交到 AI 字幕生成队列；不会打开匹配预览，误触后可在 AI 状态里取消。"
        />
      </VCardText>
      <VCardActions class="justify-end">
        <VBtn variant="text" @click="$emit('update:onlineAiConfirmDialog', false)">取消</VBtn>
        <VBtn
          color="primary"
          variant="flat"
          :loading="onlineAiDownloading"
          @click="$emit('confirm-online-ai-translate')"
        >
          确认提交
        </VBtn>
      </VCardActions>
    </VCard>
  </VDialog>
</template>

<style scoped>
.online-dialog {
  background: var(--smu-dialog-bg);
  color: var(--smu-text);
  backdrop-filter: blur(16px);
}

.dialog-title {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  white-space: normal;
  overflow-wrap: anywhere;
}

.online-dialog-heading {
  min-width: 0;
  white-space: normal;
}

.dialog-title p {
  margin: 4px 0 0;
  color: var(--smu-text-muted);
  font-size: 12px;
  font-weight: 400;
}

.online-title-actions {
  display: flex;
  flex-shrink: 0;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.mobile-online-dialog-title {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  align-items: center;
}

.mobile-online-dialog-title .online-title-actions {
  grid-column: 1 / -1;
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
}

.mobile-online-dialog-title .online-title-actions > :nth-child(3) {
  grid-column: 1 / -1;
}

.online-search-actions {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 0.7fr) auto;
  align-items: center;
  gap: 12px;
  margin: 4px 0 16px;
}

.online-search-actions > *,
.online-mobile-filters > * {
  min-width: 0;
}

.online-body {
  overflow-wrap: anywhere;
}

.online-message-summary {
  margin-bottom: 14px;
}

.online-message-summary summary {
  cursor: pointer;
}

.online-message-summary p {
  margin-top: 6px;
  font-size: 0.875rem;
}

.online-layout {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 300px;
  gap: 16px;
}

.online-results-panel,
.manual-links-panel {
  min-width: 0;
  padding: 14px;
  border: 1px solid var(--smu-border);
  border-radius: 22px;
  background: var(--smu-card-bg);
}

.online-panel-head {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  align-items: center;
  margin-bottom: 12px;
}

.online-panel-head h3,
.manual-links-panel h3 {
  margin: 4px 0 0;
}

.online-panel-head span,
.manual-links-panel p,
.manual-provider-head span,
.online-result-meta,
.online-result-main p {
  color: var(--smu-text-muted);
  font-size: 12px;
}

.section-kicker {
  color: var(--smu-accent);
  font-size: 12px;
  font-weight: 900;
  letter-spacing: 0.12em;
  text-transform: uppercase;
}

.online-provider-filter {
  margin: -4px 0 12px;
}

.online-filter-hint {
  margin: 0 0 12px;
  color: var(--smu-text-muted);
  font-size: 12px;
  line-height: 1.6;
}

.online-provider-progress {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 12px;
}

.online-provider-filter-active {
  background: var(--smu-accent) !important;
  color: var(--smu-accent-text) !important;
}

.online-loading {
  padding: 24px;
  border-radius: 18px;
  background: var(--smu-card-bg-soft);
  color: var(--smu-text-muted);
  text-align: center;
}

.online-result-list {
  display: grid;
  gap: 10px;
  max-height: 520px;
  overflow-y: auto;
  padding-right: 4px;
}

.online-result-card {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  gap: 10px;
  align-items: center;
  padding: 12px;
  border: 1px solid var(--smu-border);
  border-radius: 18px;
  background: var(--smu-card-bg);
}

.online-result-card.active {
  border-color: var(--smu-border-active);
  background: var(--smu-card-bg-active);
}

.online-result-card.disabled {
  opacity: 0.72;
  background: var(--smu-card-bg-disabled);
}

.online-result-main {
  min-width: 0;
}

.online-result-title {
  font-weight: 900;
  word-break: break-word;
}

.online-result-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 4px;
}

.online-manual-badge {
  padding: 1px 8px;
  border: 1px solid var(--smu-border-active);
  border-radius: 999px;
  background: var(--smu-accent-soft);
  color: var(--smu-accent);
  font-weight: 800;
}

.online-result-main p {
  margin: 6px 0 0;
}

.online-match-detail {
  color: var(--smu-accent) !important;
}

.online-open-link,
.manual-keywords a {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-height: 28px;
  padding: 4px 10px;
  border-radius: 999px;
  background: var(--smu-accent-soft);
  color: var(--smu-accent);
  font-size: 12px;
  font-weight: 900;
  text-decoration: none;
}

.manual-links-panel {
  align-self: start;
}

.manual-links-panel p {
  margin: 8px 0 14px;
  line-height: 1.6;
}

.manual-provider {
  display: grid;
  gap: 8px;
  padding: 10px 0;
  border-top: 1px solid var(--smu-border);
}

.manual-provider-head {
  display: grid;
  gap: 2px;
}

.manual-keywords {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.empty-state {
  padding: 28px 18px;
  border-radius: 22px;
  background: var(--smu-card-bg-soft);
  color: var(--smu-text-muted);
  text-align: center;
}

@media (max-width: 900px) {
  .online-layout {
    grid-template-columns: minmax(0, 1fr);
  }

  .online-dialog .dialog-title:not(.mobile-online-dialog-title) {
    flex-direction: column;
    align-items: stretch;
  }

  .online-title-actions {
    justify-content: flex-end;
  }

  .online-dialog .dialog-title,
  .online-dialog .online-body {
    padding: 12px;
  }

  .mobile-online-dialog-title {
    font-size: 1.05rem;
    gap: 8px;
  }

  .online-title-actions button {
    min-width: 0;
    min-height: 40px;
    padding-inline: 8px;
    letter-spacing: normal;
  }

  .online-search-actions {
    grid-template-columns: minmax(0, 1fr) auto;
    gap: 10px;
  }

  .online-keyword {
    grid-column: 1 / -1;
  }

  .online-search-actions button {
    min-height: 44px;
    padding-inline: 16px;
  }

  .online-mobile-filters {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(min(112px, 100%), 1fr));
    gap: 8px;
    margin-bottom: 12px;
  }

  .online-result-list {
    max-height: none;
    overflow: visible;
    padding: 0;
  }

  .online-results-panel,
  .manual-links-panel {
    padding: 12px;
    border-radius: 14px;
  }

  .online-result-card {
    padding: 8px;
    gap: 6px;
    border-radius: 10px;
  }

  .online-result-title {
    font-size: 14px;
    font-weight: 600;
  }

  .online-open-link {
    min-height: 40px;
    min-width: 40px;
    padding-inline: 8px;
  }

  .manual-keywords a {
    max-width: 100%;
  }
}
</style>

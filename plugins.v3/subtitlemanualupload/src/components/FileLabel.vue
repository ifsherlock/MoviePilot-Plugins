<script setup>
import { computed, ref } from 'vue'

const props = defineProps({ text: { type: String, required: true } })
const expanded = ref(false)

// 仅对显示分段，最窄时优先保留扩展名。
const parts = computed(() => {
  const match = props.text.match(/(\.[a-z]{2,3}(?:&[a-z]{2,3})?)?(\.(?:srt|ass|ssa|sbv|sub|sup|idx|vtt|webvtt|smi|sami|ttml|dfxp|mkv|mp4|strm|zip|rar|7z))$/i)
  if (!match) return [props.text]
  return [props.text.slice(0, match.index), match[1], match[2]].filter(Boolean)
})
</script>

<template>
  <button
    type="button"
    class="smu-file-label"
    :title="text"
    :aria-expanded="expanded"
    @click="expanded = !expanded"
  >
    <template v-if="expanded">{{ text }}</template>
    <template v-else>
      <span v-for="(part, index) in parts" :key="index">{{ part }}</span>
    </template>
  </button>
</template>

<style scoped>
.smu-file-label {
  display: block;
  width: 100%;
  min-width: 0;
  font: inherit;
  color: inherit;
  text-align: start;
  overflow-wrap: anywhere;
  cursor: pointer;
  user-select: text;
  white-space: pre-wrap;
}

.smu-file-label[aria-expanded="false"] {
  display: flex;
  white-space: nowrap;
}

.smu-file-label[aria-expanded="false"] span {
  overflow: hidden;
  text-overflow: ellipsis;
}

.smu-file-label span:nth-child(2):not(:last-child) {
  flex: 0 0 auto;
  max-width: max(0px, 100% - 5em);
}

.smu-file-label span + span:last-child {
  flex: none;
}
</style>

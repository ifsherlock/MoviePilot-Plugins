<script setup>
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { defaultKeymap, history, historyKeymap, moveLineDown, moveLineUp } from '@codemirror/commands'
import { Compartment, EditorState, Transaction } from '@codemirror/state'
import { drawSelection, EditorView, highlightActiveLine, highlightActiveLineGutter, keymap, lineNumbers } from '@codemirror/view'
import { templateColors, templateLanguage } from '../templateLanguage'

const props = defineProps({
  modelValue: { type: String, required: true },
  label: { type: String, required: true },
  readOnly: Boolean,
  visible: Boolean,
  wrap: Boolean,
})
const emit = defineEmits(['update:modelValue'])
const host = ref(null)
const wrapping = new Compartment()
const editability = new Compartment()
const label = new Compartment()
let editor

const theme = EditorView.theme({
  '&': { height: '100%', backgroundColor: 'var(--rdn-source)', color: 'var(--rdn-text)' },
  '&.cm-focused': { outline: 'none' },
  '.cm-scroller': {
    fontFamily: '"IBM Plex Mono", Consolas, "Cascadia Mono", monospace',
    fontSize: '12.5px',
    lineHeight: '15px',
    scrollbarColor: 'var(--rdn-border) var(--rdn-source)',
  },
  '.cm-content': { padding: '8px 0 16px', caretColor: 'var(--rdn-text)' },
  '.cm-line': { padding: '0 10px' },
  '.cm-gutters': {
    minWidth: '47px',
    backgroundColor: 'var(--rdn-preview)',
    border: '0',
    color: 'var(--rdn-muted)',
  },
  '.cm-lineNumbers .cm-gutterElement': { minWidth: '47px', padding: '0 12px 0 8px' },
  '.cm-activeLine': { backgroundColor: 'var(--rdn-preview)' },
  '.cm-activeLineGutter': { backgroundColor: 'var(--rdn-selected)', color: 'var(--rdn-text)' },
  '&.cm-focused .cm-selectionBackground, ::selection': { backgroundColor: 'color-mix(in srgb, var(--rdn-primary) 26%, transparent)' },
  '.cm-selectionBackground': { backgroundColor: 'color-mix(in srgb, var(--rdn-primary) 15%, transparent)' },
  '.cm-cursor': { borderLeftColor: 'var(--rdn-text)' },
})

function editorLabel(value) {
  return EditorView.contentAttributes.of({ 'aria-label': value, spellcheck: 'false' })
}

function editorEditability(value) {
  return [EditorState.readOnly.of(value), EditorView.editable.of(!value)]
}

onMounted(() => {
  editor = new EditorView({
    parent: host.value,
    doc: props.modelValue,
    extensions: [
      theme,
      lineNumbers(),
      drawSelection(),
      highlightActiveLine(),
      highlightActiveLineGutter(),
      history(),
      keymap.of([...historyKeymap, ...defaultKeymap]),
      templateLanguage,
      templateColors,
      wrapping.of(props.wrap ? EditorView.lineWrapping : []),
      editability.of(editorEditability(props.readOnly)),
      label.of(editorLabel(props.label)),
      EditorView.updateListener.of(update => {
        if (!update.docChanged) return
        const value = update.state.doc.toString()
        if (value !== props.modelValue) emit('update:modelValue', value)
      }),
    ],
  })
})

watch(() => props.modelValue, value => {
  if (!editor || value === editor.state.doc.toString()) return
  editor.dispatch({
    changes: { from: 0, to: editor.state.doc.length, insert: value },
    annotations: Transaction.userEvent.of('input'),
  })
})
watch(() => props.wrap, value => editor?.dispatch({
  effects: wrapping.reconfigure(value ? EditorView.lineWrapping : []),
}))
watch(() => props.readOnly, value => editor?.dispatch({ effects: editability.reconfigure(editorEditability(value)) }))
watch(() => props.label, value => editor?.dispatch({ effects: label.reconfigure(editorLabel(value)) }))
watch(() => props.visible, value => { if (value) editor?.requestMeasure() }, { flush: 'post' })

onBeforeUnmount(() => editor?.destroy())

function insert(before, after = '', placeholder = '') {
  if (!editor || props.readOnly) return
  const { from, to, empty } = editor.state.selection.main
  const content = after ? (empty ? placeholder : editor.state.sliceDoc(from, to)) : ''
  const anchor = from + before.length
  const head = anchor + content.length
  editor.dispatch({
    changes: { from, to, insert: before + content + after },
    selection: { anchor: after ? anchor : head, head },
    scrollIntoView: true,
    userEvent: 'input',
  })
  editor.focus()
}

function moveLine(direction) {
  if (!editor || props.readOnly) return
  const move = direction === 'up' ? moveLineUp : moveLineDown
  move(editor)
  editor.focus()
}

defineExpose({ insert, moveLine })
</script>

<template>
  <div ref="host" class="rdn-editor-host"></div>
</template>

<style scoped>
.rdn-editor-host {
  min-height: 0;
  height: 100%;
}
</style>

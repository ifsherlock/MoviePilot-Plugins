import { HighlightStyle, StreamLanguage, syntaxHighlighting } from '@codemirror/language'
import { tags } from '@lezer/highlight'

const jinjaClosers = { '{{': '}}', '{%': '%}', '{#': '#}' }
const jinjaKeywords = /^(?:if|elif|else|endif|for|endfor|in|is|and|or|not|set|endset|block|endblock|macro|endmacro|filter|endfilter|with|endwith|include|import|as|true|false|none)\b/i

function until(stream, end, style, close) {
  const index = stream.string.indexOf(end, stream.pos)
  if (index === -1) stream.skipToEnd()
  else {
    stream.pos = index + end.length
    close()
  }
  return style
}

function templateToken(stream, state) {
  if (state.comment) return until(stream, state.comment, 'comment', () => { state.comment = '' })

  if (state.jinja) {
    if (stream.match('-' + state.jinja) || stream.match(state.jinja)) {
      state.jinja = ''
      return 'bracket'
    }
    if (stream.eatSpace()) return null
    if (stream.match(jinjaKeywords)) return 'keyword'
    if (stream.match(/^(?:"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')/)) return 'string'
    if (stream.match(/^\d+(?:\.\d+)?/)) return 'number'
    if (stream.match(/^[\w\u0080-\uffff]+/)) return 'variableName'
    stream.next()
    return 'operator'
  }

  const opener = stream.match(/^\{[{%#]-?/)
  if (opener) {
    const closer = jinjaClosers[opener[0].slice(0, 2)]
    if (closer === '#}') {
      state.comment = closer
      return until(stream, closer, 'comment', () => { state.comment = '' })
    }
    state.jinja = closer
    return 'bracket'
  }

  if (state.quote) {
    const char = stream.next()
    if (char === state.quote) state.quote = ''
    else stream.eatWhile(value => value !== state.quote && value !== '{')
    return 'string'
  }

  if (state.inTag) {
    if (stream.eatSpace()) return null
    if (stream.match(/^\/?>/)) {
      state.inTag = false
      return 'tagName'
    }
    if (stream.match(/^[\w:-]+/)) return 'attributeName'
    const char = stream.next()
    if (char === '"' || char === "'") {
      state.quote = char
      return 'string'
    }
    return 'operator'
  }

  if (stream.match('<!--')) {
    state.comment = '-->'
    return until(stream, state.comment, 'comment', () => { state.comment = '' })
  }
  if (stream.match(/^<\/?[\w-]+/)) {
    state.inTag = true
    return 'tagName'
  }
  if (!stream.match(/^[^<{]+/)) stream.next()
  return null
}

export const templateLanguage = StreamLanguage.define({
  startState: () => ({ comment: '', jinja: '', quote: '', inTag: false }),
  token: templateToken,
})

export const templateColors = syntaxHighlighting(HighlightStyle.define([
  { tag: tags.tagName, color: 'var(--rdn-code-tag)' },
  { tag: tags.attributeName, color: 'var(--rdn-code-keyword)' },
  { tag: tags.bracket, color: 'var(--rdn-text)' },
  { tag: tags.keyword, color: 'var(--rdn-code-keyword)' },
  { tag: tags.operator, color: 'var(--rdn-muted)' },
  { tag: tags.variableName, color: 'var(--rdn-text)' },
  { tag: tags.string, color: 'var(--rdn-code-string)' },
  { tag: tags.number, color: 'var(--rdn-green)' },
  { tag: tags.comment, color: 'var(--rdn-muted)' },
]))

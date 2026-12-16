export function isStreamTarget(target) {
  if (!target) return false
  if (target.is_stream === true) return true
  const text = `${target.path || ''} ${target.relative_path || ''} ${target.basename || ''}`.toLowerCase()
  return /\.strm(?:$|[\s?#])/.test(text)
}

export function embeddedSubtitleLabel(target) {
  const { embedded_status: status, embedded_subtitles: tracks } = target
  if (!status && !isStreamTarget(target)) return ''
  if (status === 'missing') return '内嵌未探测 · Emby 未入库'
  if (status === 'unavailable') return '内嵌未探测 · Emby 查询异常'
  if (status === 'ambiguous') return '内嵌未探测 · 无法确认版本'
  if (status !== 'ready' || !Array.isArray(tracks)) return '内嵌未探测'
  if (!tracks.length) return '无内嵌字幕'

  // 详情统计所有内嵌轨道，包括不参与自动匹配的强制轨。
  const total = `内嵌 ${tracks.length} 条`
  const chinese = tracks.filter(track => track.is_chinese)
  if (!chinese.length) {
    const unknown = tracks.some(track => !track.language_suffix || track.language_suffix === 'und')
    return `${total} · ${unknown ? '语言未确认' : '无中文'}`
  }
  const pgs = chinese.filter(track => /^(pgs|pgssub|hdmv_pgs_subtitle)$/i.test(track.codec)).length
  if (pgs === chinese.length) return `${total} · 中文 PGS ${pgs} 条`
  const label = `${total} · 中文 ${chinese.length} 条`
  return pgs ? `${label}（含 PGS ${pgs} 条）` : label
}

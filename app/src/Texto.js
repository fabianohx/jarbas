// Mostra o texto do Claude formatado (parágrafo, título, lista, código, negrito e link). Monta elementos, nunca HTML do texto.
import { h } from 'vue'

const INLINE = /`([^`\n]+)`|\*\*(.+?)\*\*|\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)|(https?:\/\/[^\s<>`*)\]]*[^\s<>`*)\].,;:!?])/g
const link = (href, txt) => h('a', { href, target: '_blank', rel: 'noopener noreferrer' }, txt)
function inline(s) {
  const out = []
  let at = 0
  for (const x of s.matchAll(INLINE)) {
    if (x.index > at) out.push(s.slice(at, x.index))
    out.push(x[1] ? h('code', x[1]) : x[2] ? h('strong', inline(x[2])) : x[4] ? link(x[4], x[3]) : link(x[5], x[5]))
    at = x.index + x[0].length
  }
  if (at < s.length) out.push(s.slice(at))
  return out
}
const lines = (ls) => ls.flatMap((l, i) => (i ? [h('br'), ...inline(l)] : inline(l)))

export function blocos(txt) {
  const out = []
  let cur = null // o bloco aberto: {k: 'p' | 'ul' | 'ol' | 'pre', ls}
  const open = (k, extra) => out.push((cur = { k, ls: [], ...extra }))
  for (const l of String(txt || '').split('\n')) {
    if (/^\s*```/.test(l)) { cur?.k === 'pre' ? (cur = null) : open('pre'); continue }
    if (cur?.k === 'pre') { cur.ls.push(l); continue }
    if (!l.trim()) { if (cur) cur.k === 'p' ? (cur = null) : (cur.gap = true); continue } // lista com linha em branco entre os itens é uma só
    const t = l.match(/^#{1,6}\s+(.*)/)
    if (t) { out.push({ k: 'h', ls: [t[1].replace(/\*\*/g, '')] }); cur = null; continue }
    const it = l.match(/^\s*(?:[-*•]|(\d+)[.)])\s+(.*)/)
    if (it) {
      const k = it[1] ? 'ol' : 'ul'
      if (cur?.k !== k) open(k, it[1] ? { start: +it[1] } : {})
      cur.gap = false
      cur.ls.push([it[2]])
    } else if (cur && cur.k !== 'p' && !cur.gap) cur.ls.at(-1).push(l.trim()) // continuação do item
    else { if (cur?.k !== 'p') open('p'); cur.ls.push(l) }
  }
  return out
}

export default function Texto({ txt }) {
  return h('div', { class: 'txt' }, blocos(txt).map((b) => {
    if (b.k === 'pre') return h('pre', b.ls.join('\n'))
    if (b.k === 'h') return h('p', h('strong', inline(b.ls[0])))
    if (b.k === 'p') return h('p', lines(b.ls))
    return h(b.k, b.start > 1 ? { start: b.start } : null, b.ls.map((it) => h('li', lines(it))))
  }))
}
Texto.props = ['txt']

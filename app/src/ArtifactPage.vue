<script setup>
// Artefatos no Jarbas: /a lista, /a/<id> mostra o artefato como o Claude Design: um canvas escuro com os quadros
// do canvas.json nas posições dele, pan e zoom, modo focado, play e comentários com pino por quadro.
// O HTML é de sessão: iframe sandbox sem allow-same-origin, e o servidor ainda manda CSP sandbox sem rede.
// A ponte dentro do iframe (artifacts.BRIDGE) só troca postMessage: aceito só de um dos nossos iframes, e mando só número,
// seletor e estado dos pinos.
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { post } from './api.js'
import ErrorArt from './ErrorArt.vue'
import { locale, t, tn } from './i18n.js'

const LIMIT = 2000 // o que /api/nudge aceita
const ZMIN = 0.01, ZMAX = 8
const MARGIN = 64 // enquadrar: folga em volta, em px de tela
const NOTE = { size: 72, line: 1.15 } // title1 do Claude: uma linha de 72 px que encolhe para caber em maxW
const SANS = "Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', system-ui, sans-serif"

// ícones Lucide (traço 1.5): constantes daqui, nunca texto que veio do artefato
const ICONS = {
  home: '<path d="M15 21v-8a1 1 0 0 0-1-1h-4a1 1 0 0 0-1 1v8"/><path d="M3 10a2 2 0 0 1 .709-1.528l7-5.999a2 2 0 0 1 2.582 0l7 5.999A2 2 0 0 1 21 10v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
  type: '<rect width="18" height="18" x="3" y="3" rx="2"/><path d="M3 9h18"/><path d="M9 21V9"/>',
  more: '<circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/>',
  expand: '<polyline points="15 3 21 3 21 9"/><polyline points="9 21 3 21 3 15"/><line x1="21" x2="14" y1="3" y2="10"/><line x1="3" x2="10" y1="21" y2="14"/>',
  download: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" x2="12" y1="15" y2="3"/>',
  restart: '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/>',
  play: '<polygon points="6 3 20 12 6 21 6 3"/>',
  pause: '<rect x="14" y="4" width="4" height="16" rx="1"/><rect x="6" y="4" width="4" height="16" rx="1"/>',
  comment: '<path d="M7.9 20A9 9 0 1 0 4 16.1L2 22Z"/>',
  share: '<path d="M4 12v8a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-8"/><polyline points="16 6 12 2 8 6"/><line x1="12" x2="12" y1="2" y2="15"/>',
  down: '<path d="m6 9 6 6 6-6"/>',
  right: '<path d="m9 18 6-6-6-6"/>',
  back: '<path d="m12 19-7-7 7-7"/><path d="M19 12H5"/>',
  select: '<path d="M4.037 4.688a.495.495 0 0 1 .651-.651l16 6.5a.5.5 0 0 1-.063.947l-6.124 1.58a2 2 0 0 0-1.438 1.435l-1.579 6.126a.5.5 0 0 1-.947.063z"/>',
  hand: '<path d="M18 11V6a2 2 0 0 0-2-2a2 2 0 0 0-2 2"/><path d="M14 10V4a2 2 0 0 0-2-2a2 2 0 0 0-2 2v2"/><path d="M10 10.5V6a2 2 0 0 0-2-2a2 2 0 0 0-2 2v8"/><path d="M18 8a2 2 0 1 1 4 0v6a8 8 0 0 1-8 8h-2c-2.8 0-4.5-.86-5.99-2.34l-3.6-3.6a2 2 0 0 1 2.83-2.82L7 15"/>',
  claude: '<path d="M9.937 15.5A2 2 0 0 0 8.5 14.063l-6.135-1.582a.5.5 0 0 1 0-.962L8.5 9.936A2 2 0 0 0 9.937 8.5l1.582-6.135a.5.5 0 0 1 .963 0L14.063 8.5A2 2 0 0 0 15.5 9.937l6.135 1.581a.5.5 0 0 1 0 .964L15.5 14.063a2 2 0 0 0-1.437 1.437l-1.582 6.135a.5.5 0 0 1-.963 0z"/>',
  full: '<path d="M8 3H5a2 2 0 0 0-2 2v3"/><path d="M21 8V5a2 2 0 0 0-2-2h-3"/><path d="M3 16v3a2 2 0 0 0 2 2h3"/><path d="M16 21h3a2 2 0 0 0 2-2v-3"/>',
  check: '<path d="M20 6 9 17l-5-5"/>',
  link: '<path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>',
  clock: '<circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/>',
  info: '<circle cx="12" cy="12" r="10"/><path d="M12 16v-4"/><path d="M12 8h.01"/>',
  lock: '<rect width="18" height="11" x="3" y="11" rx="2" ry="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
  globe: '<circle cx="12" cy="12" r="10"/><path d="M12 2a14.5 14.5 0 0 0 0 20 14.5 14.5 0 0 0 0-20"/><path d="M2 12h20"/>',
  zap: '<path d="M4 14a1 1 0 0 1-.78-1.63l9.9-10.2a.5.5 0 0 1 .86.46l-1.92 6.02A1 1 0 0 0 13 10h7a1 1 0 0 1 .78 1.63l-9.9 10.2a.5.5 0 0 1-.86-.46l1.92-6.02A1 1 0 0 0 11 14z"/>',
  x: '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
  minus: '<path d="M5 12h14"/>',
  plus: '<path d="M5 12h14"/><path d="M12 5v14"/>',
}

const id = ref(decodeURIComponent(location.pathname.split('/')[2] || ''))
const list = ref(null)
const enabled = ref(true)
const art = ref(null)
const missing = ref(false)
const me = ref({ canAnswer: false })
const offline = ref(false) // a primeira busca falhou (rede, Jarbas reiniciando): tenta de novo sozinho
const conn = ref(true) // com o artefato aberto, a busca de 4 em 4 s respondeu
const onlyOwner = ref(false) // alguém do tailnet abriu /a: a lista é só do dono
const sharing = ref(false)
const NAME_KEY = 'jarbas.nome'
const name = ref((() => { try { return localStorage.getItem(NAME_KEY) || '' } catch { return '' } })()) // quem veio pelo link comenta com nome
const named = ref(!!name.value)
const sessions = ref(null) // da /api/state, só o dono
const version = ref(Number(new URLSearchParams(location.search).get('v')) || 0)
const narrow = window.matchMedia('(max-width: 820px)')
const small = ref(narrow.matches)
const copied = ref('')
const mode = ref('ver') // ver | comentar
const tool = ref('select') // select | hand (a barra de baixo)
const spaceDown = ref(false)
const menu = ref('') // o menu aberto: more | page | play | comments | share | zoom | export | talk
const draft = ref(null) // {board, selector, text, fx, fy, body, claude}: o balão aberto no ponto do clique
const popAt = ref(null) // onde o balão aparece (px na janela)
const openN = ref(0) // o comentário cujo balão está aberto no quadro (clicou no pino)
// cada comentário guarda a resposta que você começou: abrir outro, ou fechar, não apaga
const respostas = reactive({})
const resposta = (cid) => computed({ get: () => respostas[cid()] || '', set: (v) => { if (cid()) respostas[cid()] = v } })
const popReply = resposta(() => openC.value?.cid)
let popWin = null // o iframe do balão aberto (fora do reativo: é uma janela de outra origem)
let popXY = null // o ponto dentro desse iframe, em px dele
const replyTo = ref(null)
const replyBody = resposta(() => replyTo.value)
const showDone = ref(false)
const confirm = ref(null) // {kind, text, cids}: o texto exato que vai ser digitado na sessão
const talk = ref('') // o que o dono escreve em Conversar
const msg = ref('')
const busy = ref(false)
const flash = ref(0)
const root = ref(null)
const viewport = ref(null)
const cpanel = ref(null)
const vw = reactive({ x: 0, y: 0, k: 0.25 }) // a vista do canvas: translate(x,y) scale(k)
const box = reactive({ w: 0, h: 0 }) // o tamanho da área do canvas
const zoomed = ref(false) // a pílula do zoom aparece depois do primeiro gesto de zoom
const sel = ref('') // o quadro selecionado (título na cor da marca)
const focus = ref(null) // {id, fit: 'fill'|'fit'}: o quadro aberto no modo focado
let saved = null // a vista do canvas antes do focado, para voltar igual
const playing = ref(new Set()) // quadros com a interação ligada no canvas
const restarts = reactive({}) // quadro → contador: recomeçar remonta o iframe
const loaded = reactive({}) // quadro → o iframe carregou
const errors = reactive({}) // quadro → erro de script que a ponte viu
const exportOf = ref(null) // {board, fmt, s}: o popover Exportar
const lostBy = new Map() // janela do iframe → números que ela não achou
const lost = ref(new Set())
let timer = null

const owner = computed(() => !!me.value.canAnswer)
const pub = computed(() => me.value.via === 'public') // veio pelo link público: vê e comenta, nada mais
const noName = computed(() => pub.value && !name.value.trim())
const latest = computed(() => art.value?.versions.at(-1)?.n ?? 0)
const shown = computed(() => version.value || latest.value)
const cv = computed(() => art.value?.canvas ?? { boards: [], notes: [], pages: [], launch: { view: 'canvas' }, legacy: true })
const legacy = computed(() => !!cv.value.legacy)
const pages = computed(() => (cv.value.pages.length ? cv.value.pages : [{ id: '', name: t('Page 1') }]))
const pageId = ref('')
const curPage = computed(() => pages.value.find((p) => p.id === pageId.value) ?? pages.value[0])
const onPage = (x) => !cv.value.pages.length || (x.page || cv.value.pages[0].id) === curPage.value.id
const boards = computed(() => cv.value.boards.filter(onPage))
const notes = computed(() => cv.value.notes.filter(onPage))
const boardById = (bid) => cv.value.boards.find((b) => b.id === bid)
const focused = computed(() => (focus.value ? boardById(focus.value.id) ?? null : null))
const fileUrl = (f) => f.split('/').map(encodeURIComponent).join('/')
const srcOf = (b) => (art.value && shown.value ? `/api/artifacts/${encodeURIComponent(art.value.id)}/${shown.value}/${fileUrl(b.file)}` : '')
const pct = computed(() => Math.round((focused.value ? fx.value.k : vw.k) * 100) + '%')
const items = computed(() => art.value?.comments ?? [])
const open = computed(() => items.value.filter((c) => !c.resolved))
const done = computed(() => items.value.filter((c) => c.resolved))
const toClaude = (c) => c.claude !== false // com @Claude: vai para a sessão quando o dono mandar
const foram = ref(new Set()) // já mandados desta tela, mesmo que a marca de enviado não tenha chegado ao Jarbas
const unsent = computed(() => open.value.filter((c) => toClaude(c) && !c.sent && !foram.value.has(c.cid)))
const session = computed(() => (art.value?.session && sessions.value ? sessions.value.find((s) => s.sessionId === art.value.session) ?? null : null))
const shareUrl = computed(() => (art.value ? `${location.protocol === 'https:' ? location.origin : art.value.share || location.origin}/a/${encodeURIComponent(art.value.id)}` : ''))
const linkNow = computed(() => (art.value?.shared && art.value.publicUrl ? art.value.publicUrl : shareUrl.value))
const interactive = computed(() => boards.value.filter((b) => b.interactive))
const statics = computed(() => boards.value.filter((b) => !b.interactive))
const grab = computed(() => tool.value === 'hand' || spaceDown.value)

const when = (t) => new Date(t * 1000).toLocaleString(locale(), { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })
function ago(ts) {
  const s = Math.max(0, Date.now() / 1000 - (ts || 0))
  if (s < 60) return t('now')
  if (s < 3600) return t('{n} min ago', { n: Math.floor(s / 60) })
  if (s < 86400) return t('{n} h ago', { n: Math.floor(s / 3600) })
  const d = Math.floor(s / 86400)
  return tn(d, '{n} day ago', '{n} days ago')
}
const folder = (p) => (p ? p.split('/').filter(Boolean).at(-1) : '')
// quem escreveu: o dono aparece como Você (ou Dono, para a visita); os outros pelo login do Tailscale
// quem veio pelo link chega como "link:Nome": aparece só o nome, com a etiqueta "pelo link"
const viaLink = (x) => String(x.author || '').startsWith('link:')
const plain = (a) => (String(a || '').startsWith('link:') ? String(a).slice(5) : String(a || '').split('@')[0])
const who = (x) => (x.owner ? (owner.value ? t('You') : t('Owner')) : me.value.login && x.author === me.value.login ? t('You') : plain(x.author))
const where = (c) => c.text || (c.selector && c.selector !== 'body' ? c.selector.split(' > ').at(-1) : t('point on the page'))
// o quadro de um comentário: sem board, o primeiro (no artefato de um .html só, os dois quadros mostram o mesmo arquivo)
const boardOfC = (c) => (legacy.value ? null : c.board || cv.value.boards[0]?.id)
const boardTitle = (bid) => boardById(bid)?.title || bid

// ---- títulos (title1): uma linha de 72 px que encolhe para caber em maxW ----
let ctx = null
function noteSize(n) {
  if (!n.maxW) return NOTE.size
  ctx = ctx || document.createElement('canvas').getContext('2d')
  ctx.font = `700 ${NOTE.size}px ${SANS}`
  const w = ctx.measureText(n.text).width || 1
  return Math.max(12, Math.min(NOTE.size, (NOTE.size * n.maxW) / w))
}
const noteBox = (n) => {
  const s = noteSize(n)
  ctx = ctx || document.createElement('canvas').getContext('2d')
  ctx.font = `700 ${s}px ${SANS}`
  return { x: n.x, y: n.y, w: Math.min(ctx.measureText(n.text).width, n.maxW || Infinity), h: s * NOTE.line, s }
}
const noteStyles = computed(() => notes.value.map((n) => {
  const b = noteBox(n)
  return { n, style: { left: n.x + 'px', top: n.y + 'px', fontSize: b.s + 'px', maxWidth: n.maxW ? n.maxW + 'px' : 'none' } }
}))

// ---- vista: pan e zoom ----
function measure() {
  const el = viewport.value
  if (!el) return
  box.w = el.clientWidth
  box.h = el.clientHeight
  small.value = narrow.matches
}
function bounds(list) {
  const rs = list.length ? list : [{ x: 0, y: 0, w: 1280, h: 800 }]
  const x0 = Math.min(...rs.map((r) => r.x)), y0 = Math.min(...rs.map((r) => r.y))
  return { x: x0, y: y0, w: Math.max(...rs.map((r) => r.x + r.w)) - x0, h: Math.max(...rs.map((r) => r.y + r.h)) - y0 }
}
function frame(r, cap = 1) { // enquadra o retângulo r (coordenadas do canvas) na área, com folga
  measure()
  const m = small.value ? 16 : MARGIN
  const k = Math.max(ZMIN, Math.min(cap, (box.w - m * 2) / r.w, (box.h - m * 2 - 24) / r.h))
  vw.k = k
  vw.x = (box.w - r.w * k) / 2 - r.x * k
  vw.y = (box.h - r.h * k) / 2 - r.y * k - 8
}
const fitAll = () => frame(bounds([...boards.value, ...notes.value.map(noteBox)]))
function fitSel() {
  const b = boardById(sel.value)
  if (b) frame(b, 8)
}
function fitStart() { // no celular abre no primeiro quadro, pela largura; no Mac, tudo enquadrado
  if (small.value && boards.value[0]) {
    const b = boards.value[0]
    measure()
    vw.k = Math.max(ZMIN, Math.min(1, (box.w - 24) / b.w))
    vw.x = 12 - b.x * vw.k
    vw.y = 40 - b.y * vw.k
  } else fitAll()
}
function zoomAt(f, cx, cy) {
  const k = Math.min(ZMAX, Math.max(ZMIN, vw.k * f))
  vw.x = cx - ((cx - vw.x) * k) / vw.k
  vw.y = cy - ((cy - vw.y) * k) / vw.k
  vw.k = k
  zoomed.value = true
}
const center = () => [box.w / 2, box.h / 2]
const zoomBy = (f) => zoomAt(f, ...center())
function zoomTo(k) {
  zoomAt(k / vw.k, ...center())
}
const VIEW_KEY = () => `jarbas.vista.${art.value?.id}`
let saveT = 0
watch(vw, () => {
  if (focus.value) return
  clearTimeout(saveT)
  saveT = setTimeout(() => { try { localStorage.setItem(VIEW_KEY(), JSON.stringify({ ...vw, page: curPage.value.id, w: box.w })) } catch {} }, 300)
  ;(draft.value || openN.value) && nextTick(() => place())
})

function local(e) {
  const r = viewport.value.getBoundingClientRect()
  return [e.clientX - r.left, e.clientY - r.top]
}
function onWheel(e) {
  if (focus.value?.fit === 'fill') return // no Preencher o quadro rola por dentro
  e.preventDefault()
  if (e.ctrlKey || e.metaKey) zoomAt(Math.min(1.25, Math.max(0.8, Math.exp(-e.deltaY * 0.01))), ...local(e))
  else if (!focus.value) {
    vw.x -= e.shiftKey && !e.deltaX ? e.deltaY : e.deltaX
    vw.y -= e.shiftKey && !e.deltaX ? 0 : e.deltaY
  }
}
let gesture = null // Safari: pinça no trackpad
const onGestureStart = (e) => { e.preventDefault(); gesture = vw.k }
const onGestureChange = (e) => { e.preventDefault(); if (gesture) zoomAt((gesture * e.scale) / vw.k, ...local(e)) }
const pointers = new Map()
let drag = null // {x, y, vx, vy, moved, board}
let pinch = null
function onDown(e) {
  if (e.target.closest('button, a, input, textarea, .ap-menu')) return
  const b = e.target.closest('[data-board]')?.dataset.board || ''
  pointers.set(e.pointerId, [e.clientX, e.clientY])
  viewport.value.setPointerCapture?.(e.pointerId)
  if (pointers.size === 2) {
    const [a, c] = [...pointers.values()]
    pinch = { d: Math.hypot(a[0] - c[0], a[1] - c[1]), k: vw.k, x: vw.x, y: vw.y, cx: (a[0] + c[0]) / 2, cy: (a[1] + c[1]) / 2 }
    drag = null
    return
  }
  drag = { x: e.clientX, y: e.clientY, vx: vw.x, vy: vw.y, moved: false, board: b, pan: grab.value || e.button === 1 || e.pointerType === 'touch' || !b }
}
function onMove(e) {
  if (!pointers.has(e.pointerId)) return
  pointers.set(e.pointerId, [e.clientX, e.clientY])
  if (pinch && pointers.size === 2) {
    const [a, c] = [...pointers.values()]
    const r = viewport.value.getBoundingClientRect()
    const k = Math.min(ZMAX, Math.max(ZMIN, (pinch.k * Math.hypot(a[0] - c[0], a[1] - c[1])) / pinch.d))
    const cx = pinch.cx - r.left, cy = pinch.cy - r.top
    const mx = (a[0] + c[0]) / 2 - r.left, my = (a[1] + c[1]) / 2 - r.top
    vw.k = k
    vw.x = mx - ((cx - pinch.x) * k) / pinch.k
    vw.y = my - ((cy - pinch.y) * k) / pinch.k
    zoomed.value = true
    return
  }
  if (!drag) return
  const dx = e.clientX - drag.x, dy = e.clientY - drag.y
  if (Math.abs(dx) + Math.abs(dy) > 3) drag.moved = true
  if (drag.pan && drag.moved && !(focus.value && focus.value.fit === 'fill')) {
    vw.x = drag.vx + dx
    vw.y = drag.vy + dy
  }
}
function onUp(e) {
  pointers.delete(e.pointerId)
  if (pointers.size < 2) pinch = null
  if (drag && !drag.moved && !focus.value) { // clique: seleciona o quadro, ou tira a seleção no fundo
    sel.value = drag.board
    if (!drag.board) menu.value = ''
  }
  drag = null
}

// ---- iframes vivos: no máximo 6 (3 no celular), os mais perto do centro ----
const screenOf = (b) => ({ x: vw.x + b.x * vw.k, y: vw.y + b.y * vw.k, w: b.w * vw.k, h: b.h * vw.k })
const live = computed(() => {
  if (focus.value) return new Set([focus.value.id])
  const max = small.value ? 3 : 6
  const keep = new Set([...playing.value].filter((x) => boardById(x)))
  if (popWin) for (const [w, bid] of winBoard) if (w === popWin) keep.add(bid)
  const cands = boards.value.map((b) => {
    const s = screenOf(b)
    const vis = s.x < box.w * 2 && s.x + s.w > -box.w && s.y < box.h * 2 && s.y + s.h > -box.h
    return { b, vis, d: Math.hypot(s.x + s.w / 2 - box.w / 2, s.y + s.h / 2 - box.h / 2) }
  }).filter((c) => c.vis && !keep.has(c.b.id)).sort((a, z) => a.d - z.d)
  for (const c of cands) if (keep.size < max) keep.add(c.b.id)
  return keep
})
const liveKey = (b) => `${srcOf(b)}#${restarts[b.id] || 0}`

// ---- modo focado: o mesmo iframe, só a vista muda (Ajustar) ou o quadro ocupa a área (Preencher) ----
const fx = computed(() => {
  const b = focused.value
  if (!b) return null
  const m = small.value ? 0 : 24
  if (focus.value.fit === 'fill') {
    const w = b.w <= 480 ? b.w : box.w, h = box.h
    return { k: 1, x: (box.w - w) / 2, y: 0, w, h }
  }
  const k = Math.min(1, (box.w - m * 2) / b.w, (box.h - m * 2) / b.h)
  return { k, x: (box.w - b.w * k) / 2, y: (box.h - b.h * k) / 2, w: b.w, h: b.h }
})
function openFocus(bid, how = {}) {
  const b = boardById(bid)
  if (!b) return
  if (!focus.value) saved = { ...vw }
  if (b.page && b.page !== curPage.value.id) pageId.value = b.page
  focus.value = { id: bid, fit: how.fit || (b.expand === 'fill' && !small.value ? 'fill' : 'fit') }
  sel.value = bid
  menu.value = ''
  if (how.play) playing.value = new Set([...playing.value, bid])
  const h = `#${how.play ? 'play' : 'artboard'}-${encodeURIComponent(b.file)}${legacy.value ? '-' + b.id : ''}`
  if (location.hash !== h) history[how.replace ? 'replaceState' : 'pushState'](null, '', h)
  measure()
  nextTick(() => (draft.value || openN.value) && place())
}
function closeFocus(fromHistory) {
  if (!focus.value) return
  const bid = focus.value.id
  focus.value = null
  if (saved) Object.assign(vw, saved)
  if (!fromHistory && location.hash) history.pushState(null, '', location.pathname + location.search)
  if (document.fullscreenElement) document.exitFullscreen().catch(() => {})
  sel.value = bid
  draft.value = null
  openN.value = 0
}
function stepFocus(d) {
  const list = boards.value
  const i = list.findIndex((b) => b.id === focus.value?.id)
  if (i < 0 || list.length < 2) return
  openFocus(list[(i + d + list.length) % list.length].id, { fit: focus.value.fit, play: playing.value.has(focus.value.id), replace: true })
}
function fromHash() {
  const h = decodeURIComponent(location.hash.slice(1))
  const m = /^(artboard|play|page)-(.+)$/.exec(h)
  if (!m) return closeFocus(true)
  if (m[1] === 'page') {
    closeFocus(true)
    if (pages.value.some((p) => p.id === m[2])) setPage(m[2])
    return
  }
  const b = cv.value.boards.find((x) => x.file === m[2] || `${x.file}-${x.id}` === m[2])
  if (b) openFocus(b.id, { play: m[1] === 'play', replace: true })
}
function fullscreen() {
  if (document.fullscreenElement) document.exitFullscreen().catch(() => {})
  else root.value?.requestFullscreen?.().catch(() => {}) // só este botão usa a tela cheia do navegador
}

// ---- play, recomeçar, links entre quadros ----
function togglePlay(bid) {
  const s = new Set(playing.value)
  s.has(bid) ? s.delete(bid) : s.add(bid)
  playing.value = s
}
function restart(bid) {
  restarts[bid] = (restarts[bid] || 0) + 1
  loaded[bid] = false
  delete errors[bid]
}
function nav(fromBid, href) {
  const from = boardById(fromBid)
  if (!from) return
  const path = href.split('#')[0].split('?')[0]
  const base = from.file.includes('/') ? from.file.slice(0, from.file.lastIndexOf('/') + 1) : ''
  const parts = []
  for (const p of (path.startsWith('/') ? path.slice(1) : base + path).split('/')) {
    if (p === '..') parts.pop()
    else if (p && p !== '.') parts.push(p)
  }
  const to = cv.value.boards.find((b) => b.file === parts.join('/'))
  if (to) openFocus(to.id, { play: true, fit: focus.value?.fit })
}

// ---- ponte com o iframe ----
const winBoard = new Map() // janela → quadro, montado pelo pai (o iframe não diz de que quadro é)
function frames() {
  winBoard.clear()
  for (const f of viewport.value?.querySelectorAll('iframe[data-board]') ?? []) if (f.contentWindow) winBoard.set(f.contentWindow, f.dataset.board)
  return [...winBoard.keys()]
}
function pinsFor(bid) {
  const mine = (c) => legacy.value || boardOfC(c) === bid
  const ps = items.value.filter((c) => c.selector && (!c.resolved || showDone.value) && mine(c))
    .map((c) => ({ n: c.n, selector: c.selector, text: c.text, fx: c.fx, fy: c.fy, state: c.resolved ? 'done' : 'open', active: c.n === openN.value }))
  if (draft.value && (legacy.value || draft.value.board === bid)) ps.push({ n: 0, selector: draft.value.selector, text: draft.value.text, fx: draft.value.fx, fy: draft.value.fy, state: 'draft' })
  return ps
}
function tell(win) {
  const all = frames()
  for (const w of win ? [win] : all) {
    w.postMessage({ jarbas: 'mode', on: mode.value === 'comentar' }, '*')
    w.postMessage({ jarbas: 'pins', pins: pinsFor(winBoard.get(w)) }, '*')
  }
}
const rate = new WeakMap() // janela → {t, n}: no máximo 50 mensagens por segundo
function onMessage(e) {
  const wins = frames()
  if (!wins.includes(e.source)) return // só os nossos iframes
  const now = performance.now()
  const r = rate.get(e.source) || { t: now, n: 0 }
  if (now - r.t > 1000) { r.t = now; r.n = 0 }
  if (++r.n > 50) return
  rate.set(e.source, r)
  const d = e.data || {}
  const bid = winBoard.get(e.source)
  if (d.jarbas === 'ready') { loaded[bid] = true; return tell(e.source) }
  if (d.jarbas === 'lost' && Array.isArray(d.ns)) {
    lostBy.set(e.source, new Set(d.ns.map(Number)))
    const out = new Set()
    for (const c of items.value) { // perdido: nenhuma janela viva do quadro dele achou o item
      const ws = wins.filter((w) => legacy.value || winBoard.get(w) === boardOfC(c))
      if (ws.length && ws.every((w) => lostBy.get(w)?.has(c.n))) out.add(c.n)
    }
    lost.value = out
    return
  }
  if (d.jarbas === 'nav' && typeof d.href === 'string') return nav(bid, d.href)
  if (d.jarbas === 'error') { errors[bid] = String(d.msg || t('Script error')).slice(0, 200); return }
  if (d.jarbas === 'key' && d.key === 'Escape') return escape()
  const num = (v) => (typeof v === 'number' && v >= 0 && v <= 1 ? v : null)
  if (d.jarbas === 'tap') return outside()
  if (d.jarbas === 'pick' && mode.value === 'comentar') {
    if (openN.value && popReply.value.trim()) return // rascunhando uma resposta: o clique fora não fecha nem começa outro
    openN.value = 0
    const keep = draft.value // trocou de ponto no meio do rascunho: mantém o texto e a menção
    draft.value = { board: legacy.value ? null : bid, selector: String(d.selector || '').slice(0, 300), text: String(d.text || '').slice(0, 80), fx: num(d.fx), fy: num(d.fy),
      body: keep?.body || sobra, claude: keep ? keep.claude : true }
    if (!keep?.body) sobra = ''
    sel.value = bid
    popWin = e.source
    place(Number(d.x) || 0, Number(d.y) || 0)
    nextTick(() => document.querySelector('#ap-draft')?.focus())
    return tell()
  }
  if (d.jarbas === 'at' && (draft.value || openN.value) && e.source === popWin) return place(Number(d.x) || 0, Number(d.y) || 0) // rolou dentro do quadro
  if (d.jarbas === 'focus') { // clicou num pino: abre o balão da conversa ali, como ao adicionar
    const n = Number(d.n)
    if (!items.value.some((c) => c.n === n)) return
    draft.value = null
    openN.value = n
    popWin = e.source
    place(Number(d.x) || 0, Number(d.y) || 0)
    focusComment(n)
    nextTick(() => document.querySelector('#ap-pop-reply')?.focus())
    tell()
  }
}
function place(x, y) {
  if (x != null) popXY = { x, y }
  const f = [...(viewport.value?.querySelectorAll('iframe') ?? [])].find((i) => i.contentWindow === popWin)
  if (!f || !popXY) return
  const r = f.getBoundingClientRect()
  const k = r.width / (f.offsetWidth || 1) // a escala de verdade, com zoom ou no focado
  popAt.value = { x: r.left + popXY.x * k, y: r.top + popXY.y * k }
}
const popStyle = computed(() => {
  if (!popAt.value || small.value) return {} // no celular o balão vira folha embaixo (CSS)
  const W = 300, H = 230
  const left = popAt.value.x + 18 + W > innerWidth - 8 ? popAt.value.x - W - 18 : popAt.value.x + 18
  return { left: Math.max(8, left) + 'px', top: Math.min(Math.max(8, popAt.value.y - 28), innerHeight - H - 8) + 'px' }
})
const openC = computed(() => (openN.value ? items.value.find((c) => c.n === openN.value) ?? null : null))
watch(openC, (c) => !c && openN.value && closePop()) // apagou, ou resolveu com os resolvidos escondidos
function outside(e) { // clique fora do balão aberto fecha, a não ser que tenha resposta sendo escrita
  if (openN.value && !popReply.value.trim() && !e?.target?.closest?.('.ap-pop')) closePop()
}
function closePop() {
  openN.value = 0
  tell()
}
async function sendPopReply() {
  const c = openC.value
  if (!c || !popReply.value.trim()) return
  await responde(c)
}
function focusComment(n) {
  const c = items.value.find((x) => x.n === n)
  if (c?.resolved) showDone.value = true
  flash.value = n
  nextTick(() => cpanel.value?.querySelector(`[data-n="${n}"]`)?.scrollIntoView({ block: 'nearest', behavior: 'smooth' }))
  setTimeout(() => flash.value === n && (flash.value = 0), 1600)
}
function goComment(c) { // na lista: leva ao quadro do comentário
  const bid = boardOfC(c) || boards.value[0]?.id
  const b = boardById(bid)
  if (!b) return
  if (b.page && b.page !== curPage.value.id) pageId.value = b.page
  sel.value = bid
  if (!focus.value) frame(b, Math.max(vw.k, 0.5))
  flash.value = c.n
  setTimeout(() => flash.value === c.n && (flash.value = 0), 1600)
}

// ---- dados ----
async function load() {
  try {
    if (!id.value) {
      const r = await fetch('/api/artifacts')
      if (r.status === 403) {
        offline.value = false
        return (onlyOwner.value = true)
      }
      if (!r.ok) throw new Error(String(r.status))
      const j = await r.json()
      list.value = j.items
      enabled.value = j.enabled
      offline.value = false
      return
    }
    const r = await fetch(`/api/artifacts/${encodeURIComponent(id.value)}${version.value ? `?v=${version.value}` : ''}`)
    if (r.status === 404) { // apagado, ou deixou de ser público com a página aberta: sai da tela na hora
      art.value = null
      draft.value = null
      openN.value = 0
      menu.value = ''
      return (missing.value = true)
    }
    if (!r.ok) throw new Error(String(r.status))
    missing.value = false
    offline.value = false
    conn.value = true
    const prev = latest.value
    const before = JSON.stringify(art.value?.comments ?? null)
    const first = !art.value
    art.value = await r.json()
    document.title = `${art.value.title} · Jarbas`
    if (prev && version.value === prev) version.value = 0 // estava na última: segue para a nova
    if (JSON.stringify(art.value.comments) !== before) tell()
    if (first) await start()
  } catch {
    if (art.value) conn.value = false // o artefato fica na tela; só avisa
    else if (!missing.value) offline.value = true
  }
  if (owner.value) {
    try {
      const r = await fetch('/api/state')
      if (r.ok) sessions.value = (await r.json()).sessions ?? []
    } catch {}
  }
}
async function start() { // primeira carga: a vista lembrada, ou enquadrada; o hash ou o launch abrem um quadro
  await nextTick()
  measure()
  let s = null
  try { s = JSON.parse(localStorage.getItem(VIEW_KEY()) || 'null') } catch {}
  if (s && pages.value.some((p) => p.id === s.page)) pageId.value = s.page
  else if (cv.value.launch?.page) pageId.value = cv.value.launch.page
  const same = s && Math.abs((s.w || 0) - box.w) < box.w * 0.15 // vista de outra largura (o celular, a janela menor) não serve
  if (same && [s.x, s.y, s.k].every(Number.isFinite) && s.k >= ZMIN && s.k <= ZMAX) Object.assign(vw, { x: s.x, y: s.y, k: s.k })
  else fitStart()
  if (location.hash) fromHash()
  else if (cv.value.launch?.view === 'focused' && cv.value.launch.file) {
    const b = cv.value.boards.find((x) => x.file === cv.value.launch.file)
    if (b) openFocus(b.id, { replace: true })
  }
}

async function op(body, opts) {
  msg.value = ''
  busy.value = true
  try {
    const r = await post('/api/artifacts/comment', { id: art.value.id, ...body, ...(pub.value ? { name: name.value.trim() } : {}) }, opts)
    art.value = { ...art.value, comments: r.items }
    if (pub.value) {
      named.value = true
      try { localStorage.setItem(NAME_KEY, name.value.trim()) } catch {}
    }
    tell()
    return true
  } catch (e) {
    msg.value = e.message
    return false
  } finally {
    busy.value = false
  }
}
async function setShared(on) {
  if (sharing.value || !!art.value.shared === on) return
  sharing.value = true
  msg.value = ''
  try {
    const r = await post('/api/artifacts/share', { id: art.value.id, shared: on })
    art.value = { ...art.value, shared: r.shared, publicUrl: r.publicUrl }
  } catch (e) {
    msg.value = e.message
  } finally {
    sharing.value = false
  }
}
let sobra = '' // o comentário novo que fechou sem enviar (Esc, sair do quadro): volta no próximo ponto
let indo = null
watch(draft, (d, antes) => { if (!d && antes !== indo) guardaSobra(antes?.body) })
const guardaSobra = (txt) => { sobra = [sobra, txt].filter(Boolean).join('\n') }
async function saveDraft() {
  const d = draft.value
  if (!d?.body.trim() || busy.value) return
  indo = d
  draft.value = null // já sai do rascunho: clicar noutro item enquanto salva começa um rascunho limpo
  tell()
  const ok = await op({ op: 'add', version: shown.value, ...(d.board ? { board: d.board } : {}), selector: d.selector, text: d.text, fx: d.fx, fy: d.fy, claude: d.claude, body: d.body })
  indo = null
  if (ok) return
  if (draft.value) guardaSobra(d.body)
  else draft.value = d // falhou: devolve o texto
}
function cancelDraft() {
  draft.value = null
  tell()
}
function startReply(c) {
  replyTo.value = c.cid
  nextTick(() => cpanel.value?.querySelector('.ap-replybox textarea')?.focus())
}
async function sendReply(c) {
  if (!replyBody.value.trim()) return
  if ((await responde(c)) && replyTo.value === c.cid) replyTo.value = null
}
async function responde(c) {
  if (busy.value) return false // o atalho do teclado não vê o botão desligado
  const foi = respostas[c.cid]
  if (!(await op({ op: 'reply', cid: c.cid, body: foi }))) return false
  if (respostas[c.cid] === foi) delete respostas[c.cid]
  return true
}

// ---- mandar para a sessão (o dono confirma o texto exato) ----
const line = (s) => String(s || '').replace(/\s+/g, ' ').trim()
const isDir = computed(() => art.value?.kind === 'dir')
function commentsText() {
  const hp = { title: line(art.value.title), file: art.value.file + (isDir.value ? '/' : ''), v: shown.value }
  const head = isDir.value ? t('Comments on the artifact "{title}" ({file}, v{v}) made in Jarbas:', hp) : t('Comments on the mockup "{title}" ({file}, v{v}) made in Jarbas:', hp)
  const tail = ' ' + (isDir.value
    ? t('Fix the boards and republish the same folder with artifact_publish (becomes v{v}).', { v: latest.value + 1 })
    : t('Fix the mockup and republish the same file with artifact_publish (becomes v{v}).', { v: latest.value + 1 }))
  let text = head
  const cids = []
  for (const c of unsent.value) {
    const by = c.owner ? '' : (viaLink(c) ? t('(from {name}, via link)', { name: line(plain(c.author)) }) : t('(from {name})', { name: line(plain(c.author)) })) + ' ' // comentário de quem não é o dono vai marcado
    const mine = c.replies.filter((r) => !viaLink(r)) // resposta de quem veio pelo link nunca é digitada na sessão
    const replies = mine.length ? ` ${t('Replies:')} ` + mine.map((r) => `${r.owner ? t('me') : line(plain(r.author))}: ${line(r.body)}`).join(' / ') : ''
    const spot = c.selector === 'body' && c.fx != null ? t('point at {x}% of the page width and {y}% of its height', { x: Math.round(c.fx * 100), y: Math.round(c.fy * 100) }) : where(c)
    const board = isDir.value ? `${line(boardTitle(boardOfC(c)))} › ` : ''
    const piece = ` ${c.n}) [${lost.value.has(c.n) ? t('item gone:') + ' ' : ''}${board}${line(spot)}] ${by}${line(c.body)}${replies}`
    if ((text + piece + tail).length > LIMIT) break
    text += piece
    cids.push(c.cid)
  }
  return { text: text + tail, cids, left: unsent.value.length - cids.length }
}
const mandando = ref(false) // a confirmação fica na tela até a resposta: fechar e abrir de novo não pode mandar duas vezes
const largaConf = () => { if (!mandando.value) confirm.value = null }
watch(() => session.value?.sessionId, largaConf) // a confirmação dizia o nome da outra sessão
function askSend(kind, extra) {
  menu.value = 'talk'
  if (mandando.value) return
  msg.value = ''
  if (kind === 'comments') confirm.value = { kind, ...commentsText() }
  else if (kind === 'fix') confirm.value = { kind, cids: [], left: 0,
    text: t(isDir.value ? 'Board "{title}" ({file}) of the artifact "{art}" has a script error in Jarbas: {err}. Fix it and republish the same folder with artifact_publish.'
      : 'Board "{title}" ({file}) of the artifact "{art}" has a script error in Jarbas: {err}. Fix it and republish the same file with artifact_publish.',
    { title: line(extra.title), file: extra.file, art: line(art.value.title), err: line(extra.err) }) }
  else if (kind === 'talk') confirm.value = { kind, cids: [], left: 0,
    text: t(isDir.value ? 'About the artifact "{title}" ({file}, v{v}) in Jarbas: {text}' : 'About the mockup "{title}" ({file}, v{v}) in Jarbas: {text}',
      { title: line(art.value.title), file: art.value.file, v: shown.value, text: line(talk.value) }).slice(0, LIMIT) }
  else confirm.value = { kind, cids: [], left: 0,
    text: isDir.value
      ? t('Also publish the folder {file} (the same one as v{v}) to Claude as a Design (Artifact, quickstart with intent design), recreating each board as .dc.html and keeping canvas.json, and send me the link: it is to share with people who are not on Tailscale.', { file: art.value.file, v: latest.value })
      : t('Also publish the mockup {file} (the same file as v{v}) to Claude Artifacts, with the Artifact tool, and send me the link: it is to share with people who are not on Tailscale.', { file: art.value.file, v: latest.value }) }
}
async function doSend() {
  const c = confirm.value
  if (!c || !session.value || busy.value) return
  busy.value = mandando.value = true
  msg.value = ''
  try {
    await post('/api/nudge', { sessionId: art.value.session, text: c.text })
  } catch (e) {
    busy.value = mandando.value = false
    if (!draft.value && !openC.value) menu.value = 'talk' // fechou o painel enquanto ia: a falha não pode ficar escondida
    return (msg.value = e.message)
  }
  busy.value = mandando.value = false
  confirm.value = null
  foram.value = new Set([...foram.value, ...c.cids])
  if (c.kind === 'talk') talk.value = ''
  if (c.cids.length) await op({ op: 'sent', cids: c.cids }, { retry: 10 })
  const sn = { name: session.value.name }
  msg.value = { comments: tn(c.cids.length, 'Sent {n} comment to session {name}.', 'Sent {n} comments to session {name}.', sn), claude: t('Asked session {name} to publish to Claude.', sn),
    fix: t('Asked session {name} to fix the board.', sn), talk: t('Sent to session {name}.', sn) }[c.kind]
}
async function copyText(t, what) {
  try {
    await navigator.clipboard.writeText(t)
    copied.value = what
    setTimeout(() => (copied.value = ''), 1500)
  } catch {}
}

function pick(n) {
  version.value = n === latest.value ? 0 : n
  const u = new URL(location.href)
  if (version.value) u.searchParams.set('v', n)
  else u.searchParams.delete('v')
  history.replaceState(null, '', u)
  lostBy.clear()
  menu.value = ''
  load()
}

// ---- exportar ----
function openExport(b) {
  exportOf.value = { board: b, fmt: 'png', s: 1 }
  menu.value = 'export'
}
const exportUrl = computed(() => {
  const e = exportOf.value
  return e ? `${srcOf(e.board)}?download=${e.fmt}${e.fmt === 'png' ? `&s=${e.s}` : ''}` : ''
})

// ---- menus e teclado ----
const toggle = (m) => (menu.value = menu.value === m ? '' : m)
function closeMenus(e) {
  if (menu.value && !e.target?.closest?.('.ap-menu, [data-menu]')) {
    if (menu.value === 'talk' && (confirm.value || talk.value.trim())) return // o texto não se perde num clique fora
    menu.value = ''
  }
}
function escape() {
  if (menu.value) {
    if (menu.value === 'talk') largaConf()
    return (menu.value = '')
  }
  if (draft.value) return cancelDraft()
  if (openN.value) return closePop()
  if (focus.value) return closeFocus()
  if (mode.value === 'comentar') return (mode.value = 'ver')
  sel.value = ''
}
function onKey(e) {
  const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(e.target?.tagName || '')
  if (e.key === 'Escape') return escape()
  if (typing) return
  const mod = e.metaKey || e.ctrlKey
  if (mod && (e.key === '=' || e.key === '+')) { e.preventDefault(); return focus.value ? null : zoomBy(1.25) }
  if (mod && e.key === '-') { e.preventDefault(); return focus.value ? null : zoomBy(0.8) }
  if (mod && e.key === '0') { e.preventDefault(); return focus.value ? null : zoomTo(1) }
  if (mod && e.key === 'Enter') { e.preventDefault(); if (menu.value || draft.value || openN.value || busy.value) return; const b = interactive.value[0] || boards.value[0]; return b && openFocus(b.id, { play: true }) }
  if (mod || e.altKey) return
  if (e.code === 'Space' && !spaceDown.value) { spaceDown.value = true; e.preventDefault() }
  else if (e.shiftKey && e.code === 'Digit1') { focus.value || fitAll(); zoomed.value = true }
  else if (e.shiftKey && e.code === 'Digit2') { focus.value || fitSel(); zoomed.value = true }
  else if (focus.value && e.key === 'ArrowRight') stepFocus(1)
  else if (focus.value && e.key === 'ArrowLeft') stepFocus(-1)
  else if (e.key === 'c' || e.key === 'C') mode.value = mode.value === 'comentar' ? 'ver' : 'comentar'
  else if (e.key === 'v' || e.key === 'V') { tool.value = 'select'; mode.value = 'ver' }
  else if (e.key === 'h' || e.key === 'H') { tool.value = 'hand'; mode.value = 'ver' }
}
const onKeyUp = (e) => e.code === 'Space' && (spaceDown.value = false)

watch(mode, (m) => {
  if (m === 'ver') draft.value = null
  tell()
})
watch(showDone, () => tell())
function setPage(pid) { // trocar de página enquadra os quadros dela
  menu.value = ''
  if (pid === curPage.value.id) return
  pageId.value = pid
  lostBy.clear()
  if (focus.value) closeFocus()
  nextTick(fitAll)
}
watch(shown, () => { for (const k in loaded) loaded[k] = false })
const clearErr = (bid) => delete errors[bid]
watch(live, () => nextTick(() => tell()))
watch(focus, () => nextTick(() => { measure(); (draft.value || openN.value) && place() }))
let ro = null
onMounted(async () => {
  window.addEventListener('message', onMessage)
  window.addEventListener('keydown', onKey)
  window.addEventListener('keyup', onKeyUp)
  window.addEventListener('pointerdown', outside)
  window.addEventListener('pointerdown', closeMenus)
  window.addEventListener('hashchange', fromHash)
  window.addEventListener('popstate', fromHash)
  window.addEventListener('blur', () => (spaceDown.value = false))
  try {
    me.value = await (await fetch('/api/whoami')).json()
  } catch {}
  await load()
  ro = new ResizeObserver(measure)
  watch(viewport, (el) => el && ro.observe(el), { immediate: true })
  timer = setInterval(() => document.visibilityState === 'visible' && !busy.value && load(), 4000) // a sessão republica → aparece sozinho
})
onBeforeUnmount(() => {
  clearInterval(timer)
  ro?.disconnect()
  window.removeEventListener('message', onMessage)
  window.removeEventListener('keydown', onKey)
  window.removeEventListener('keyup', onKeyUp)
  window.removeEventListener('pointerdown', outside)
  window.removeEventListener('pointerdown', closeMenus)
  window.removeEventListener('hashchange', fromHash)
  window.removeEventListener('popstate', fromHash)
})
// os eventos de roda e gesto precisam de passive:false para segurar o zoom da página
watch(viewport, (el, old) => {
  old?.removeEventListener('wheel', onWheel)
  old?.removeEventListener('gesturestart', onGestureStart)
  old?.removeEventListener('gesturechange', onGestureChange)
  el?.addEventListener('wheel', onWheel, { passive: false })
  el?.addEventListener('gesturestart', onGestureStart, { passive: false })
  el?.addEventListener('gesturechange', onGestureChange, { passive: false })
})

// a posição de cada quadro: no canvas, a do canvas.json; no focado, a vista do focado
function boardStyle(b) {
  const f = focused.value?.id === b.id ? fx.value : null
  if (f) return { left: 0, top: 0, width: f.w + 'px', height: f.h + 'px' }
  return { left: b.x + 'px', top: b.y + 'px', width: b.w + 'px', height: b.h + 'px', visibility: focus.value ? 'hidden' : 'visible' }
}
const planeStyle = computed(() => {
  const f = fx.value
  return f ? { transform: `translate(${f.x}px, ${f.y}px) scale(${f.k})` } : { transform: `translate(${vw.x}px, ${vw.y}px) scale(${vw.k})` }
})
const labelStyle = (b) => {
  const s = screenOf(b)
  return { left: s.x + 'px', top: s.y - 8 + 'px', width: Math.max(0, s.w) + 'px' }
}
const errStyle = (b) => {
  const s = screenOf(b)
  return { left: s.x + 'px', top: s.y + s.h + 'px', width: Math.max(0, s.w) + 'px' }
}
const svg = (n) => ICONS[n] || ''
</script>

<template>
  <div ref="root" class="ap" :class="{ dark: !!art }">
    <template v-if="art">
      <!-- topo: casa, tipo, título, … e Conversar -->
      <header class="ap-top">
        <a v-if="!pub" href="/a" class="ap-ib" :aria-label="t('Home')" :title="t('Artifacts')"><svg viewBox="0 0 24 24" aria-hidden="true" v-html="svg('home')"></svg></a>
        <span class="ap-type" aria-hidden="true"><svg viewBox="0 0 24 24" v-html="svg('type')"></svg></span>
        <h1 class="ap-title" :title="art.title">{{ art.title }}</h1>
        <span class="ap-wrap">
          <button type="button" class="ap-ib sm" data-menu :aria-label="t('More options')" :aria-expanded="menu === 'more'" @click="toggle('more')"><svg viewBox="0 0 24 24" aria-hidden="true" v-html="svg('more')"></svg></button>
          <div v-if="menu === 'more'" class="ap-menu ap-more" role="menu">
            <p class="ap-mi muted"><svg viewBox="0 0 24 24" v-html="svg('clock')"></svg>{{ t('Last updated: {when}', { when: ago(art.updated) }) }}</p>
            <button type="button" class="ap-mi" role="menuitem" @click="copyText(linkNow, 'link')"><svg viewBox="0 0 24 24" v-html="svg('link')"></svg>{{ copied === 'link' ? t('Copied') : t('Copy link') }}</button>
            <button type="button" class="ap-mi" role="menuitem" @click="openExport(boardById(sel) || boards[0])"><svg viewBox="0 0 24 24" v-html="svg('download')"></svg>{{ t('Export') }}</button>
            <hr />
            <p class="ap-mh">{{ t('Versions') }}</p>
            <button v-for="v in [...art.versions].reverse().slice(0, 12)" :key="v.n" type="button" class="ap-mi" role="menuitemradio" :aria-checked="v.n === shown" @click="pick(v.n)">
              <svg viewBox="0 0 24 24" :style="{ visibility: v.n === shown ? 'visible' : 'hidden' }" v-html="svg('check')"></svg>
              <span class="ap-mt">v{{ v.n }}<small> · {{ when(v.at) }}<template v-if="v.nBoards > 1"> · {{ t('{n} boards', { n: v.nBoards }) }}</template></small></span></button>
            <hr />
            <p class="ap-mi muted"><svg viewBox="0 0 24 24" v-html="svg('info')"></svg><span class="ap-mt">{{ art.file }}<template v-if="art.cwd"> · {{ folder(art.cwd) }}</template></span></p>
            <button v-if="owner && session" type="button" class="ap-mi" role="menuitem" @click="askSend('claude')"><svg viewBox="0 0 24 24" v-html="svg('claude')"></svg>{{ t('Also publish to Claude') }}</button>
          </div>
        </span>
        <span class="ap-sp"></span>
        <span v-if="!conn" class="ap-off" role="status"><ErrorArt kind="inline" />{{ t('No connection') }}</span>
        <span v-if="owner" class="ap-wrap">
          <button type="button" class="ap-ghost" data-menu :aria-expanded="menu === 'talk'" @click="largaConf(); toggle('talk')"><svg viewBox="0 0 24 24" aria-hidden="true" v-html="svg('comment')"></svg><span class="ap-hide-s">{{ t('Chat') }}</span></button>
          <div v-if="menu === 'talk'" class="ap-menu ap-talk" role="dialog" :aria-label="t('Chat with the session')">
            <template v-if="confirm">
              <p class="ap-mh">{{ t('Will be typed into session {name}', { name: session?.name }) }}</p>
              <p class="ap-typed">{{ confirm.text }}</p>
              <p v-if="confirm.left" class="ap-note">{{ tn(confirm.left, '{n} comment did not fit (2000 character limit). It goes in the next send.', '{n} comments did not fit (2000 character limit). They go in the next send.') }}</p>
              <p v-if="msg" class="ap-err" role="alert"><ErrorArt kind="inline" /><span>{{ msg }}</span></p>
              <div class="ap-acts">
                <button type="button" class="ap-btn" @click="largaConf" :disabled="mandando">{{ t('Cancel') }}</button>
                <button type="button" class="ap-btn p" :disabled="busy" @click="doSend">{{ busy ? t('Sending…') : t('Send') }}</button>
              </div>
            </template>
            <template v-else-if="!art.session"><p class="ap-note">{{ t('This artifact did not come from a known session.') }}</p></template>
            <template v-else-if="!session">
              <p class="ap-note">{{ t('The session that made this artifact is not open. Copy the comments and paste them wherever you like.') }}</p>
              <button v-if="unsent.length" type="button" class="ap-btn" @click="copyText(commentsText().text, 'texto')">{{ copied === 'texto' ? t('Copied') : t('Copy comments') }}</button>
            </template>
            <template v-else>
              <p class="ap-mh">{{ t('Session {name}', { name: session.name }) }}</p>
              <textarea v-model="talk" rows="3" :placeholder="t('What should the session change?')" @keydown.meta.enter="talk.trim() && askSend('talk')" @keydown.ctrl.enter="talk.trim() && askSend('talk')"></textarea>
              <div class="ap-acts"><button type="button" class="ap-btn p" :disabled="!talk.trim()" @click="askSend('talk')">{{ t('Continue') }}</button></div>
              <p v-if="msg" class="ap-msg" role="status">{{ msg }}</p>
              <button v-if="unsent.length" type="button" class="ap-btn wide" @click="askSend('comments')">{{ tn(unsent.length, 'Send {n} comment with @Claude', 'Send {n} comments with @Claude') }}</button>
              <p v-else class="ap-note">{{ open.some(toClaude) ? t('Everything with @Claude has been sent. Resolve the ones the new version addressed.') : t('Comments with @Claude go to the session from here.') }}</p>
            </template>
          </div>
        </span>
        <button v-else-if="!pub" type="button" class="ap-ghost" @click="copyText(shareUrl, 'link')">{{ copied === 'link' ? t('Copied') : t('Copy link') }}</button>
      </header>
      <p v-if="pub" class="ap-banner">{{ t('Content is user-generated and not verified.') }}</p>

      <!-- segunda barra: página (ou o quadro no focado) à esquerda; play, comentários e compartilhar à direita -->
      <nav class="ap-sub">
        <template v-if="focused">
          <button type="button" class="ap-ib" :aria-label="t('Back to canvas')" :title="t('Back to canvas (Esc)')" @click="closeFocus()"><svg viewBox="0 0 24 24" aria-hidden="true" v-html="svg('back')"></svg></button>
          <span class="ap-wrap">
            <button type="button" class="ap-pg" data-menu :aria-expanded="menu === 'page'" @click="toggle('page')"><span class="ap-mt">{{ focused.title }}</span><svg viewBox="0 0 24 24" aria-hidden="true" v-html="svg('down')"></svg></button>
            <div v-if="menu === 'page'" class="ap-menu ap-pages" role="menu">
              <button v-for="b in boards" :key="b.id" type="button" class="ap-mi" role="menuitemradio" :aria-checked="b.id === focused.id" @click="openFocus(b.id, { fit: focus.fit, play: playing.has(b.id), replace: true })">
                <svg viewBox="0 0 24 24" :style="{ visibility: b.id === focused.id ? 'visible' : 'hidden' }" v-html="svg('check')"></svg><span class="ap-mt">{{ b.title }}</span></button>
            </div>
          </span>
        </template>
        <span v-else class="ap-wrap">
          <button type="button" class="ap-pg" data-menu :aria-expanded="menu === 'page'" @click="toggle('page')"><span class="ap-mt">{{ curPage.name }}</span><svg viewBox="0 0 24 24" aria-hidden="true" v-html="svg('down')"></svg></button>
          <div v-if="menu === 'page'" class="ap-menu ap-pages" role="menu">
            <button v-for="p in pages" :key="p.id" type="button" class="ap-mi" role="menuitemradio" :aria-checked="p.id === curPage.id" @click="setPage(p.id)">
              <svg viewBox="0 0 24 24" :style="{ visibility: p.id === curPage.id ? 'visible' : 'hidden' }" v-html="svg('check')"></svg><span class="ap-mt">{{ p.name }}</span></button>
          </div>
        </span>
        <span class="ap-sp"></span>
        <template v-if="focused">
          <button type="button" class="ap-ib" :aria-label="t('Full screen')" :title="t('Full screen')" @click="fullscreen"><svg viewBox="0 0 24 24" aria-hidden="true" v-html="svg('full')"></svg></button>
          <span class="ap-fit" role="group" :aria-label="t('Size')">
            <button type="button" :aria-pressed="focus.fit === 'fill'" @click="focus = { ...focus, fit: 'fill' }">{{ t('Fill') }}</button>
            <button type="button" :aria-pressed="focus.fit === 'fit'" @click="focus = { ...focus, fit: 'fit' }">{{ t('Fit') }}</button>
          </span>
        </template>
        <span v-else class="ap-wrap">
          <button type="button" class="ap-ib ap-chev" data-menu :disabled="!boards.length" :title="boards.length ? t('Play') : t('This page has no artboards to play yet.')"
                  :aria-label="t('Play')" :aria-expanded="menu === 'play'" @click="toggle('play')"><svg viewBox="0 0 24 24" aria-hidden="true" v-html="svg('play')"></svg><svg class="c" viewBox="0 0 24 24" aria-hidden="true" v-html="svg('down')"></svg></button>
          <div v-if="menu === 'play'" class="ap-menu ap-play" role="menu">
            <template v-if="statics.length">
              <p class="ap-mh">{{ t('Static artboards') }}</p>
              <button v-for="(b, i) in statics" :key="b.id" type="button" class="ap-mi" role="menuitem" @click="openFocus(b.id, { play: true })"><span class="ap-mt">{{ b.title }}</span><kbd v-if="i === 0 && !interactive.length">⌘↵</kbd></button>
            </template>
            <template v-if="interactive.length">
              <p class="ap-mh">{{ t('Animated') }}</p>
              <button v-for="(b, i) in interactive" :key="b.id" type="button" class="ap-mi" role="menuitem" @click="openFocus(b.id, { play: true })"><span class="ap-mt">{{ b.title }}</span><kbd v-if="i === 0">⌘↵</kbd></button>
            </template>
          </div>
        </span>
        <span class="ap-wrap">
          <button type="button" class="ap-ib ap-chev" :class="{ on: mode === 'comentar' }" data-menu :aria-label="t('Comments')" :aria-expanded="menu === 'comments'" @click="toggle('comments')">
            <svg viewBox="0 0 24 24" aria-hidden="true" v-html="svg('comment')"></svg><span v-if="open.length" class="ap-count">{{ open.length }}</span><svg class="c" viewBox="0 0 24 24" aria-hidden="true" v-html="svg('down')"></svg></button>
          <div v-if="menu === 'comments'" ref="cpanel" class="ap-menu ap-cpanel" role="dialog" :aria-label="t('Comments')">
            <button type="button" class="ap-mi" :aria-pressed="mode === 'comentar'" @click="mode = mode === 'comentar' ? 'ver' : 'comentar'; menu = ''">
              <svg viewBox="0 0 24 24" v-html="svg('comment')"></svg><span class="ap-mt">{{ mode === 'comentar' ? t('Stop commenting') : t('Comment') }}</span><kbd>C</kbd></button>
            <hr />
            <p v-if="!items.length" class="ap-note pad"><template v-for="x in [t('No comments. In {mode}, click an item on a board.').split('{mode}')]">{{ x[0] }}<b>{{ t('Comment') }}</b>{{ x[1] }}</template></p>
            <p v-else class="ap-mh">{{ tn(open.length, '{n} open comment', '{n} open comments') }}<template v-if="done.length"> · {{ tn(done.length, '{n} resolved comment', '{n} resolved comments') }}</template></p>
            <article v-for="c in open" :key="c.cid" class="ap-c" :class="{ flash: flash === c.n }" :data-n="c.n">
              <div class="ap-h">
                <button type="button" class="ap-n" :class="{ lost: lost.has(c.n) }" :title="t('Go to comment {n}', { n: c.n })" @click="goComment(c)">{{ lost.has(c.n) ? '?' : c.n }}</button>
                <b>{{ who(c) }}</b>
                <span v-if="viaLink(c)" class="chip g">{{ t('via link') }}</span>
                <span class="mono">v{{ c.version }}<template v-if="lost.has(c.n)"> · {{ t('loose: the item is gone in v{v}', { v: shown }) }}</template></span>
                <span v-if="c.sent" class="chip g">{{ t('sent in v{v}', { v: c.sent }) }}</span>
                <span v-else-if="toClaude(c)" class="chip">@Claude</span>
              </div>
              <p class="ap-where"><template v-if="isDir">{{ boardTitle(boardOfC(c)) }} › </template>{{ where(c) }}</p>
              <p class="ap-body">{{ c.body }}</p>
              <p v-for="(r, i) in c.replies" :key="i" class="ap-reply"><b>{{ who(r) }}</b> {{ r.body }}</p>
              <div v-if="replyTo === c.cid" class="ap-replybox">
                <input v-if="pub && !named" v-model="name" class="ap-name" maxlength="40" :placeholder="t('Your name')" :aria-label="t('Your name')" />
                <textarea v-model="replyBody" rows="2" :placeholder="t('Reply')" @keydown.meta.enter="sendReply(c)" @keydown.ctrl.enter="sendReply(c)"></textarea>
                <div class="ap-acts">
                  <button type="button" class="ap-btn" :disabled="busy" @click="replyBody = ''; replyTo = null">{{ t('Cancel') }}</button>
                  <button type="button" class="ap-btn p" :disabled="busy || !replyBody.trim() || noName" @click="sendReply(c)">{{ t('Reply') }}</button>
                </div>
              </div>
              <div v-else class="ap-links">
                <button type="button" class="linkish" @click="startReply(c)">{{ t('Reply') }}</button>
                <button v-if="owner" type="button" class="linkish" @click="op({ op: 'resolve', cid: c.cid })">{{ t('Resolve') }}</button>
                <button v-if="owner || c.author === me.login" type="button" class="linkish" @click="op({ op: 'delete', cid: c.cid })">{{ t('Delete') }}</button>
              </div>
            </article>
            <button v-if="done.length" type="button" class="linkish ap-toggle" @click="showDone = !showDone">{{ showDone ? t('Hide resolved') : t('Show resolved') }}</button>
            <template v-if="showDone">
              <article v-for="c in done" :key="c.cid" class="ap-c done" :class="{ flash: flash === c.n }" :data-n="c.n">
                <div class="ap-h"><span class="ap-n r">{{ c.n }}</span><b>{{ who(c) }}</b><span class="mono">v{{ c.version }} · {{ t('resolved') }}</span></div>
                <p class="ap-body">{{ c.body }}</p>
                <div v-if="owner" class="ap-links"><button type="button" class="linkish" @click="op({ op: 'reopen', cid: c.cid })">{{ t('Reopen') }}</button></div>
              </article>
            </template>
            <p v-if="msg && !draft && !openC" class="ap-msg" role="status">{{ msg }}</p>
            <button v-if="owner && session && unsent.length" type="button" class="ap-btn p wide" @click="askSend('comments')">{{ t('Send {n} to the session', { n: unsent.length }) }}</button>
          </div>
        </span>
        <span v-if="owner" class="ap-wrap">
          <button type="button" class="ap-share" :class="{ on: art.shared }" data-menu :aria-label="t('Share, {state}', { state: art.shared ? t('link') : t('private') })" :aria-expanded="menu === 'share'" @click="toggle('share')">
            <svg viewBox="0 0 24 24" aria-hidden="true" v-html="svg(art.shared ? 'globe' : 'share')"></svg><span class="ap-hide-s">{{ t('Share') }}</span></button>
          <div v-if="menu === 'share'" class="ap-menu ap-sharebox" role="dialog" :aria-label="t('Who can open')">
            <p class="ap-sh-t">{{ t('Who can open') }}</p>
            <button type="button" class="ap-choice" :class="{ on: !art.shared }" :aria-pressed="!art.shared" :disabled="sharing" @click="setShared(false)">
              <span class="ap-radio"></span><span><b>{{ t('Private') }}</b><small>{{ t('You and anyone on your Tailscale.') }}</small></span></button>
            <button type="button" class="ap-choice" :class="{ on: art.shared }" :aria-pressed="!!art.shared" :disabled="sharing" @click="setShared(true)">
              <span class="ap-radio"></span><span><b>{{ t('Anyone with the link') }}</b><small>{{ t('Can view and comment over the internet while the Mac is on. New versions show up there right away.') }}</small></span></button>
            <div class="ap-linkrow">
              <input readonly :value="linkNow" :aria-label="t('Share link')" @focus="$event.target.select()" />
              <button type="button" class="ap-btn p" @click="copyText(linkNow, 'link')">{{ copied === 'link' ? t('Copied') : t('Copy') }}</button>
            </div>
            <p class="ap-note">{{ art.shared ? t('Comments from the link arrive here marked “via link” and do not go to the session.') : t('This link only opens for you and your Tailscale.') }}</p>
            <p v-if="msg" class="ap-err" role="alert"><ErrorArt kind="inline" /><span>{{ msg }}</span></p>
          </div>
        </span>
      </nav>

      <!-- o canvas -->
      <div ref="viewport" class="ap-view" :class="{ grab, panning: !!drag, comentar: mode === 'comentar', focused: !!focused, fill: focus?.fit === 'fill' }"
           @pointerdown="onDown" @pointermove="onMove" @pointerup="onUp" @pointercancel="onUp">
        <div class="ap-plane" :style="planeStyle">
          <div v-for="n in noteStyles" v-show="!focused" :key="n.n.id" class="ap-note1" :style="n.style">{{ n.n.text }}</div>
          <div v-for="b in boards" :key="b.id" class="ap-board" :class="{ sel: sel === b.id }" :data-board="b.id" :style="boardStyle(b)">
            <iframe v-if="live.has(b.id)" :key="liveKey(b)" :src="srcOf(b)" :data-board="b.id" :title="`${art.title} · ${b.title}`"
                    sandbox="allow-scripts allow-forms" referrerpolicy="no-referrer"
                    :class="{ on: focused?.id === b.id || playing.has(b.id) || mode === 'comentar' }" @load="loaded[b.id] = true"></iframe>
            <div v-if="!live.has(b.id) || !loaded[b.id]" class="ap-skel" :class="{ idle: !live.has(b.id) }"><span v-if="!live.has(b.id)">{{ b.title }}</span></div>
          </div>
        </div>

        <!-- rótulos e faixas de erro: fora do plano, no tamanho da tela -->
        <template v-if="!focused">
          <div v-for="b in boards" :key="b.id" class="ap-lbl" :class="{ sel: sel === b.id, tiny: b.w * vw.k < 90 }" :style="labelStyle(b)">
            <span class="ap-lt" @click="sel = b.id" @dblclick="openFocus(b.id)">{{ b.title }}</span>
            <span v-if="b.interactive" class="ap-zap" :title="t('Interactive')"><svg viewBox="0 0 24 24" aria-hidden="true" v-html="svg('zap')"></svg></span>
            <span class="ap-li">
              <button v-if="!b.interactive" type="button" class="ap-ib xs" :title="t('Open full screen')" :aria-label="t('Open {title} full screen', { title: b.title })" @click="openFocus(b.id)"><svg viewBox="0 0 24 24" aria-hidden="true" v-html="svg('expand')"></svg></button>
              <button type="button" class="ap-ib xs" :title="t('Export')" :aria-label="t('Export {title}', { title: b.title })" @click="openExport(b)"><svg viewBox="0 0 24 24" aria-hidden="true" v-html="svg('download')"></svg></button>
              <template v-if="b.interactive">
                <button type="button" class="ap-ib xs" :title="t('Restart')" :aria-label="t('Restart {title}', { title: b.title })" @click="restart(b.id)"><svg viewBox="0 0 24 24" aria-hidden="true" v-html="svg('restart')"></svg></button>
                <button type="button" class="ap-ib xs" :class="{ on: playing.has(b.id) }" :title="playing.has(b.id) ? t('Pause') : t('Play')" :aria-label="playing.has(b.id) ? t('Pause {title}', { title: b.title }) : t('Play {title}', { title: b.title })" @click="togglePlay(b.id)">
                  <svg viewBox="0 0 24 24" aria-hidden="true" v-html="svg(playing.has(b.id) ? 'pause' : 'play')"></svg></button>
                <button type="button" class="ap-ib xs" :title="t('Open full screen')" :aria-label="t('Open {title} full screen', { title: b.title })" @click="openFocus(b.id)"><svg viewBox="0 0 24 24" aria-hidden="true" v-html="svg('expand')"></svg></button>
              </template>
            </span>
          </div>
        </template>
        <template v-for="b in boards" :key="'e' + b.id">
          <div v-if="errors[b.id] && (!focused || focused.id === b.id)" class="ap-errband" :style="focused ? { left: fx.x + 'px', bottom: '12px', width: fx.w * fx.k + 'px' } : errStyle(b)" role="alert">
            <span class="ap-mt">{{ t('Script error: {msg}', { msg: errors[b.id] }) }}</span>
            <button v-if="owner && session" type="button" class="ap-btn sm" @click="askSend('fix', { title: b.title, file: b.file, err: errors[b.id] })">{{ t('Ask Claude to fix it') }}</button>
            <button type="button" class="ap-ib xs" :aria-label="t('Close')" @click="clearErr(b.id)"><svg viewBox="0 0 24 24" aria-hidden="true" v-html="svg('x')"></svg></button>
          </div>
        </template>

        <!-- pílula do zoom (aparece depois de um zoom) -->
        <span v-if="zoomed && !focused" class="ap-wrap ap-zpill">
          <button type="button" class="ap-zbtn" data-menu :aria-expanded="menu === 'zoom'" @click="toggle('zoom')">{{ pct }}</button>
          <div v-if="menu === 'zoom'" class="ap-menu ap-zoom" role="menu">
            <div class="ap-mi row"><span class="ap-mt">{{ t('Zoom') }}</span>
              <button type="button" class="ap-ib xs" :aria-label="t('Zoom out')" @click="zoomBy(0.8)"><svg viewBox="0 0 24 24" v-html="svg('minus')"></svg></button>
              <span class="ap-zv">{{ pct }}</span>
              <button type="button" class="ap-ib xs" :aria-label="t('Zoom in')" @click="zoomBy(1.25)"><svg viewBox="0 0 24 24" v-html="svg('plus')"></svg></button></div>
            <button type="button" class="ap-mi" role="menuitem" @click="fitAll(); menu = ''"><span class="ap-mt">{{ t('Fit artboards') }}</span><kbd>⇧1</kbd></button>
            <button type="button" class="ap-mi" role="menuitem" :disabled="!sel" @click="fitSel(); menu = ''"><span class="ap-mt">{{ t('Fit selection') }}</span><kbd>⇧2</kbd></button>
            <button type="button" class="ap-mi" role="menuitem" @click="zoomTo(1); menu = ''"><span class="ap-mt">100%</span><kbd>⌘0</kbd></button>
          </div>
        </span>

        <!-- barra de baixo: só no Mac do dono -->
        <div v-if="owner && !small && !focused" class="ap-tools" role="toolbar" :aria-label="t('Tools')">
          <button type="button" class="ap-tool" :class="{ on: tool === 'select' && mode === 'ver' }" :title="t('Select (V)')" :aria-label="t('Select')" @click="tool = 'select'; mode = 'ver'"><svg viewBox="0 0 24 24" aria-hidden="true" v-html="svg('select')"></svg></button>
          <button type="button" class="ap-tool" :class="{ on: tool === 'hand' && mode === 'ver' }" :title="t('Hand (H)')" :aria-label="t('Hand')" @click="tool = 'hand'; mode = 'ver'"><svg viewBox="0 0 24 24" aria-hidden="true" v-html="svg('hand')"></svg></button>
          <button type="button" class="ap-tool" :class="{ on: mode === 'comentar' }" :title="t('Comment (C)')" :aria-label="t('Comment')" @click="mode = mode === 'comentar' ? 'ver' : 'comentar'"><svg viewBox="0 0 24 24" aria-hidden="true" v-html="svg('comment')"></svg></button>
          <span class="ap-tsep"></span>
          <button type="button" class="ap-tool ask" data-menu @click="largaConf(); menu = 'talk'"><svg viewBox="0 0 24 24" aria-hidden="true" v-html="svg('claude')"></svg>{{ t('Ask Claude') }}</button>
        </div>
        <p v-if="mode === 'comentar' && !draft && !openC" class="ap-hint" role="status"><template v-for="x in [t('Click an item or anywhere on a board to comment. {key} exits.').split('{key}')]">{{ x[0] }}<kbd>Esc</kbd>{{ x[1] }}</template></p>
      </div>

      <!-- exportar -->
      <div v-if="menu === 'export' && exportOf" class="ap-menu ap-export" role="dialog" :aria-label="t('Export')">
        <p class="ap-sh-t">{{ t('Export') }}</p>
        <p class="ap-note">{{ exportOf.board.title }} · {{ Math.round(exportOf.board.w) }}×{{ Math.round(exportOf.board.h) }}</p>
        <span class="ap-fit" role="group" :aria-label="t('Format')">
          <button type="button" :aria-pressed="exportOf.fmt === 'png'" @click="exportOf.fmt = 'png'">PNG</button>
          <button type="button" :aria-pressed="exportOf.fmt === 'html'" @click="exportOf.fmt = 'html'">HTML</button>
        </span>
        <span v-if="exportOf.fmt === 'png'" class="ap-fit" role="group" :aria-label="t('Scale')">
          <button type="button" :aria-pressed="exportOf.s === 1" @click="exportOf.s = 1">1x</button>
          <button type="button" :aria-pressed="exportOf.s === 2" @click="exportOf.s = 2">2x</button>
        </span>
        <div class="ap-acts">
          <button type="button" class="ap-btn" @click="menu = ''">{{ t('Cancel') }}</button>
          <a class="ap-btn p" :href="exportUrl" download @click="menu = ''">{{ t('Download') }}</a>
        </div>
      </div>

      <!-- o balão do comentário, no ponto em que você clicou -->
      <div v-if="draft" class="ap-pop" :style="popStyle" role="dialog" :aria-label="t('New comment')" @keydown.esc="cancelDraft">
        <input v-if="pub && !named" v-model="name" class="ap-name" maxlength="40" :placeholder="t('Your name')" :aria-label="t('Your name')" />
        <div v-if="!pub" class="ap-pop-to">
          <button v-if="draft.claude" type="button" class="ap-mention" :title="t('Remove: stays a plain comment')" @click="draft.claude = false">@Claude<span aria-hidden="true">×</span></button>
          <button v-else type="button" class="linkish ap-add" @click="draft.claude = true">+ @Claude</button>
          <span class="ap-pop-where">{{ draft.text || (draft.selector === 'body' ? t('point on the page') : draft.selector.split(' > ').at(-1)) }}</span>
        </div>
        <textarea id="ap-draft" v-model="draft.body" rows="3" :placeholder="draft.claude && !pub ? t('What should Claude change here?') : t('Your comment')"
                  @keydown.meta.enter="saveDraft" @keydown.ctrl.enter="saveDraft"></textarea>
        <p v-if="pub" class="ap-note">{{ t('Whoever made the artifact sees your name and your comment.') }}<template v-if="named"> {{ t('Commenting as {name}.', { name }) }} <button type="button" class="linkish" @click="named = false">{{ t('Change name') }}</button></template></p>
        <p v-else class="ap-note">{{ draft.claude ? t('Goes to the session when you send it.') : t('Stays a plain comment, for whoever opens the link.') }}</p>
        <p v-if="msg" class="ap-err" role="alert"><ErrorArt kind="inline" /><span>{{ msg }}</span></p>
        <div class="ap-acts">
          <button type="button" class="ap-btn" @click="draft.body = ''; cancelDraft()">{{ t('Cancel') }}</button>
          <button type="button" class="ap-btn p" :disabled="busy || !draft.body.trim() || noName" @click="saveDraft">{{ t('Comment') }}</button>
        </div>
      </div>

      <!-- o balão de um comentário existente, aberto pelo clique no pino -->
      <div v-else-if="openC" class="ap-pop" :style="popStyle" role="dialog" :aria-label="t('Comment {n}', { n: openC.n })" @keydown.esc="closePop">
        <div class="ap-h">
          <span class="ap-n" :class="{ r: openC.resolved }">{{ openC.n }}</span><b>{{ who(openC) }}</b><span v-if="viaLink(openC)" class="chip g">{{ t('via link') }}</span><span class="mono">v{{ openC.version }}<template v-if="openC.resolved"> · {{ t('resolved') }}</template></span>
          <span v-if="openC.sent" class="chip g">{{ t('sent in v{v}', { v: openC.sent }) }}</span>
          <span v-else-if="toClaude(openC) && !openC.resolved" class="chip">@Claude</span>
          <button type="button" class="ap-x" :aria-label="t('Close')" @click="closePop">×</button>
        </div>
        <p class="ap-body">{{ openC.body }}</p>
        <p v-for="(r, i) in openC.replies" :key="i" class="ap-reply"><b>{{ who(r) }}</b> {{ r.body }}</p>
        <input v-if="pub && !named" v-model="name" class="ap-name" maxlength="40" :placeholder="t('Your name')" :aria-label="t('Your name')" />
        <textarea id="ap-pop-reply" v-model="popReply" rows="2" :placeholder="t('Reply')" @keydown.meta.enter="sendPopReply" @keydown.ctrl.enter="sendPopReply"></textarea>
        <p v-if="msg" class="ap-err" role="alert"><ErrorArt kind="inline" /><span>{{ msg }}</span></p>
        <div class="ap-acts ap-pop-acts">
          <button v-if="owner" type="button" class="linkish" @click="op({ op: openC.resolved ? 'reopen' : 'resolve', cid: openC.cid })">{{ openC.resolved ? t('Reopen') : t('Resolve') }}</button>
          <button v-if="owner || openC.author === me.login" type="button" class="linkish" @click="op({ op: 'delete', cid: openC.cid })">{{ t('Delete') }}</button>
          <span class="ap-sp"></span>
          <button type="button" class="ap-btn p" :disabled="busy || !popReply.trim() || noName" @click="sendPopReply">{{ t('Reply') }}</button>
        </div>
      </div>
    </template>

    <main v-else-if="missing && pub" class="ap-empty ap-oops">
      <ErrorArt kind="gone" />
      <p class="eyebrow">{{ t('Artifact') }}</p>
      <h1>{{ t('This link does not exist or is no longer public') }}</h1>
      <p>{{ t('Ask whoever sent it for a new link.') }}</p>
    </main>

    <main v-else-if="missing" class="ap-empty ap-oops">
      <ErrorArt kind="gone" />
      <p class="eyebrow">{{ t('Artifacts') }}</p>
      <h1>{{ t('This artifact no longer exists') }}</h1>
      <p>{{ t('The link may be wrong.') }}</p>
      <a v-if="owner" href="/a" class="ap-btn">{{ t('See all artifacts') }}</a>
    </main>

    <main v-else-if="offline" class="ap-empty ap-oops">
      <ErrorArt kind="offline" />
      <p class="eyebrow">{{ id ? t('Artifact') : t('Artifacts') }}</p>
      <h1>{{ t('Could not reach Jarbas') }}</h1>
      <p>{{ t('The network dropped or the Mac is restarting. Retrying on its own.') }}</p>
      <button type="button" class="ap-btn p" @click="load">{{ t('Try now') }}</button>
    </main>

    <main v-else-if="onlyOwner" class="ap-empty ap-oops">
      <ErrorArt kind="owner" />
      <p class="eyebrow">{{ t('Artifacts') }}</p>
      <h1>{{ t('The artifact list is for the owner only') }}</h1>
      <p>{{ t('Open the link to the artifact you were sent.') }}</p>
    </main>

    <main v-else-if="list" class="ap-empty" :class="{ 'ap-oops': !list.length }">
      <ErrorArt v-if="!list.length" kind="empty" />
      <p class="eyebrow">{{ t('Artifacts') }}</p>
      <h1>{{ list.length ? t('Mockups published by sessions') : t('No mockups yet') }}</h1>
      <p v-if="!enabled" class="ap-offmsg">{{ t('Turned off in Settings: sessions publish to Claude Artifacts. The ones already here still open.') }}</p>
      <p v-if="!list.length">{{ t('When a session publishes a mockup, it shows up here.') }}</p>
      <ul v-else class="ap-index">
        <li v-for="a in list" :key="a.id">
          <a :href="`/a/${encodeURIComponent(a.id)}`"><b>{{ a.title }}</b>
            <span class="mono">{{ folder(a.cwd) || a.file }} · v{{ a.versions.at(-1)?.n }}<template v-if="a.versions.at(-1)?.nBoards > 1"> · {{ t('{n} boards', { n: a.versions.at(-1).nBoards }) }}</template> · {{ when(a.updated) }}<span v-if="a.shared" class="chip ap-pubchip">{{ t('public') }}</span></span></a>
        </li>
      </ul>
    </main>
  </div>
</template>

<style scoped>
/* A tela do artefato é sempre escura, como o Claude Design; a marca (#ff5900) entra no lugar do azul/clay. */
.ap { height: 100vh; height: 100dvh; overflow: auto; display: flex; flex-direction: column; background: var(--paper); }
.ap.dark {
  --ap-canvas: #171717; --ap-chrome: #1f1f1f; --ap-border: #3a3a3a; --ap-menu: #303030; --ap-menu-line: #3d3d3d;
  --ap-hover: rgba(255, 255, 255, 0.08); --ap-active: #3a3a3a; --ap-ink: rgba(255, 255, 255, 0.93); --ap-dim: #b6b6b6; --ap-label: #8f8f8f; --ap-brand: #ff5900;
  overflow: hidden; background: var(--ap-canvas); color: var(--ap-ink); font-family: v-bind(SANS); color-scheme: dark;
  --paper: #262626; --ink: var(--ap-ink); --line: #444; --rule: #3a3a3a; --muted: var(--ap-dim); --quiet: #777; --card: #2a2a2a; --body: #cfcfcf;
  --tint: rgba(255, 89, 0, 0.16); --orange-ink: #ff8a4c;
}
.ap.dark svg { width: 18px; height: 18px; stroke: currentColor; fill: none; stroke-width: 1.5; stroke-linecap: round; stroke-linejoin: round; flex-shrink: 0; }
.ap-top { height: 44px; flex-shrink: 0; display: flex; align-items: center; gap: 4px; padding: 0 12px 0 max(8px, env(safe-area-inset-left)); background: var(--ap-chrome); border-bottom: 1px solid var(--ap-border); }
.ap-type { display: inline-flex; color: var(--ap-brand); padding: 0 4px 0 2px; }
.ap-type svg { width: 16px !important; height: 16px !important; }
.ap-title { font-size: 15px; line-height: 20px; font-weight: 500; margin: 0 2px 0 0; letter-spacing: 0; color: var(--ap-ink); min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 46ch; }
.ap-sp { flex: 1; }
.ap-wrap { position: relative; display: inline-flex; }
.ap-ib { display: inline-flex; align-items: center; justify-content: center; gap: 2px; min-width: 32px; height: 32px; padding: 0 6px; border: 0; border-radius: 8px; background: transparent; color: var(--ap-dim); cursor: pointer; text-decoration: none; }
.ap-ib:hover, .ap-ib[aria-expanded='true'], .ap-ib.on { background: var(--ap-hover); color: #fff; }
.ap-ib.on { color: var(--ap-brand); }
.ap-ib:disabled { opacity: 0.4; cursor: default; background: transparent; }
.ap-ib.sm { min-width: 28px; height: 28px; padding: 0; }
.ap-ib.xs { min-width: 24px; height: 24px; padding: 0; border-radius: 6px; }
.ap-ib.xs svg { width: 16px; height: 16px; }
.ap-chev .c { width: 14px !important; height: 14px !important; margin-left: -1px; }
.ap-ghost { display: inline-flex; align-items: center; gap: 6px; height: 32px; padding: 0 10px; border: 0; border-radius: 8px; background: transparent; color: var(--ap-ink); font: 500 14px/1 v-bind(SANS); cursor: pointer; }
.ap-ghost:hover, .ap-ghost[aria-expanded='true'] { background: var(--ap-hover); }
.ap-off { display: inline-flex; gap: 6px; align-items: center; font-size: 13px; color: #e58a8a; margin-right: 8px; }
.ap-banner { margin: 0; padding: 8px 16px; background: #2a2a2a; border-bottom: 1px solid #363636; color: #bebebe; font-size: 14px; }
.ap-sub { height: 38px; flex-shrink: 0; display: flex; align-items: center; gap: 2px; padding: 0 17px 0 max(9px, env(safe-area-inset-left)); background: var(--ap-chrome); }
.ap-pg { display: inline-flex; align-items: center; gap: 4px; height: 28px; max-width: 40vw; padding: 0 8px; border: 0; border-radius: 8px; background: transparent; color: var(--ap-ink); font: 400 15px/1 v-bind(SANS); cursor: pointer; }
.ap-pg:hover, .ap-pg[aria-expanded='true'] { background: var(--ap-hover); }
.ap-pg svg { width: 14px; height: 14px; color: var(--ap-dim); }
.ap-mt { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ap-count { font-size: 11px; min-width: 16px; height: 16px; line-height: 16px; border-radius: 8px; background: var(--ap-brand); color: #080808; text-align: center; padding: 0 4px; margin-left: 2px; }
.ap-share { display: inline-flex; align-items: center; gap: 6px; height: 30px; margin-left: 2px; padding: 0 10px; border: 0; border-radius: 8px; background: transparent; color: var(--ap-ink); font: 500 14px/1 v-bind(SANS); cursor: pointer; }
.ap-share svg { width: 16px !important; height: 16px !important; }
.ap-share:hover, .ap-share[aria-expanded='true'] { background: var(--ap-hover); }
.ap-share.on svg { color: var(--ap-brand); }
.ap-fit { display: inline-flex; padding: 2px; gap: 2px; border-radius: 8px; background: #242424; margin: 0 4px; }
.ap-fit button { height: 26px; padding: 0 10px; border: 0; border-radius: 6px; background: transparent; color: var(--ap-dim); font: 500 13px/1 v-bind(SANS); cursor: pointer; }
.ap-fit button[aria-pressed='true'] { background: var(--ap-active); color: #fff; }

/* menus: um estilo só para …, página, play, comentários, compartilhar, zoom e exportar */
.ap-menu { position: absolute; top: calc(100% + 6px); left: 0; z-index: 40; min-width: 192px; box-sizing: border-box; padding: 6px; background: var(--ap-menu); border: 1px solid var(--ap-menu-line);
  border-radius: 14px; box-shadow: 0 16px 48px rgba(0, 0, 0, 0.5), 0 2px 8px rgba(0, 0, 0, 0.3); display: flex; flex-direction: column; color: var(--ap-ink); font-size: 15px; }
.ap-menu hr { border: 0; border-top: 1px solid var(--ap-menu-line); margin: 6px -6px; }
.ap-mi { display: flex; align-items: center; gap: 10px; min-height: 30px; padding: 4px 8px; border: 0; border-radius: 8px; background: transparent; color: var(--ap-ink); font: 400 15px/1.2 v-bind(SANS); text-align: left; cursor: pointer; margin: 0; min-width: 0; }
.ap-mi svg { width: 16px !important; height: 16px !important; color: var(--ap-dim); }
.ap-mi:hover:not(p):not(.row):not(:disabled) { background: var(--ap-hover); }
.ap-mi:disabled { opacity: 0.45; cursor: default; }
.ap-mi.muted { color: var(--ap-dim); font-size: 13px; cursor: default; }
.ap-mi.row { cursor: default; }
.ap-mi[aria-pressed='true'] svg { color: var(--ap-brand); }
.ap-mi small { color: var(--ap-dim); font-size: 13px; }
.ap-mi kbd, .ap-hint kbd { margin-left: auto; font: 12px/1 v-bind(SANS); color: var(--ap-dim); padding-left: 12px; }
.ap-mh { margin: 6px 8px 4px; font-size: 12px; color: var(--ap-dim); }
.ap-more { width: 260px; }
.ap-pages { max-height: 60vh; overflow: auto; }
.ap-play { width: 320px; right: 0; left: auto; max-height: 60vh; overflow: auto; }
.ap-talk { width: 360px; right: 0; left: auto; gap: 8px; padding: 12px; }
.ap-cpanel { width: 360px; right: 0; left: auto; max-height: min(70vh, 640px); overflow: auto; gap: 8px; padding: 8px; }
.ap-sharebox { width: 340px; right: 0; left: auto; padding: 14px; gap: 10px; }
.ap-zpill { position: absolute; right: 16px; bottom: 16px; z-index: 20; }
.ap-zbtn { height: 30px; padding: 0 10px; border: 1px solid #343434; border-radius: 10px; background: #111; color: var(--ap-ink); font: 500 13px/1 v-bind(SANS); cursor: pointer; }
.ap-zoom { top: auto; bottom: calc(100% + 6px); left: auto; right: 0; width: 260px; }
.ap-zv { min-width: 44px; text-align: center; font-size: 13px; }
.ap-zoom .row .ap-mt { flex: 1; }
.ap-export { position: fixed; top: 96px; right: 16px; left: auto; width: 300px; padding: 14px; gap: 10px; align-items: flex-start; }
.ap-export .ap-fit { margin: 0; }
.ap-export .ap-acts { align-self: stretch; }

/* o canvas */
.ap-view { position: relative; flex: 1; min-height: 0; overflow: hidden; background: var(--ap-canvas); touch-action: none; cursor: default; user-select: none; -webkit-user-select: none; }
.ap-view.grab { cursor: grab; }
.ap-view.grab.panning { cursor: grabbing; }
.ap-view.grab iframe { pointer-events: none !important; }
.ap-view.fill { touch-action: auto; }
.ap-plane { position: absolute; left: 0; top: 0; transform-origin: 0 0; will-change: transform; }
.ap-board { position: absolute; box-shadow: 0 0 0 1px rgba(255, 255, 255, 0.14); }
.ap-board.sel { box-shadow: 0 0 0 1.5px var(--ap-brand); }
.ap-view.focused .ap-board { box-shadow: none; }
.ap-board iframe { position: absolute; inset: 0; width: 100%; height: 100%; border: 0; display: block; pointer-events: none; background: transparent; }
.ap-board iframe.on { pointer-events: auto; }
.ap-skel { position: absolute; inset: 0; background: #222; display: flex; align-items: center; justify-content: center; }
.ap-skel:not(.idle) { animation: ap-pulse 1.4s ease-in-out infinite; }
.ap-skel span { color: #666; font-size: 28px; font-weight: 500; padding: 24px; text-align: center; }
@keyframes ap-pulse { 50% { background: #2a2a2a; } }
.ap-note1 { position: absolute; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; color: #fff; font-weight: 700; line-height: 1.15; letter-spacing: -0.01em; pointer-events: none; }
.ap-lbl { position: absolute; z-index: 5; height: 24px; transform: translateY(-100%); display: flex; align-items: center; gap: 6px; pointer-events: none; }
.ap-lt { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 13px; line-height: 16px; color: var(--ap-label); pointer-events: auto; cursor: default; }
.ap-lbl.sel .ap-lt { color: var(--ap-brand); }
.ap-zap { display: inline-flex; color: var(--ap-brand); }
.ap-zap svg { width: 12px !important; height: 12px !important; }
.ap-li { margin-left: auto; display: inline-flex; gap: 2px; pointer-events: auto; }
.ap-lbl.tiny .ap-li, .ap-lbl.tiny .ap-zap { display: none; }
.ap-li .ap-ib { color: var(--ap-label); }
.ap-li .ap-ib:hover, .ap-li .ap-ib.on { color: #fff; }
.ap-ib:focus-visible, .ap-mi:focus-visible, .ap-pg:focus-visible, .ap-tool:focus-visible, .ap-share:focus-visible, .ap-ghost:focus-visible { outline: 1px solid var(--ap-brand); outline-offset: 0; border-radius: 8px; }
.ap-errband { position: absolute; z-index: 6; box-sizing: border-box; min-width: 260px; display: flex; align-items: center; gap: 8px; padding: 6px 6px 6px 10px; background: #3a1f1f; border: 1px solid #6b3434;
  color: #f2c4c4; font-size: 13px; border-radius: 8px; margin-top: 8px; }
.ap-errband .ap-mt { flex: 1; }
.ap-tools { position: absolute; left: 50%; bottom: 30px; transform: translateX(-50%); z-index: 20; display: flex; align-items: center; gap: 2px; height: 44px; padding: 0 5px; background: #111;
  border: 1px solid #343434; border-radius: 12px; box-shadow: 0 8px 28px rgba(0, 0, 0, 0.45); }
.ap-tool { display: inline-flex; align-items: center; justify-content: center; gap: 8px; min-width: 34px; height: 34px; padding: 0 8px; border: 0; border-radius: 8px; background: transparent; color: var(--ap-dim);
  font: 500 14px/1 v-bind(SANS); cursor: pointer; }
.ap-tool:hover { background: var(--ap-hover); color: #fff; }
.ap-tool.on { background: #343434; color: var(--ap-brand); }
.ap-tool.ask { color: var(--ap-ink); padding: 0 12px 0 10px; }
.ap-tool.ask svg { color: var(--ap-brand); }
.ap-tsep { width: 1px; height: 22px; background: #343434; margin: 0 4px; }
.ap-hint { position: absolute; left: 50%; top: 12px; transform: translateX(-50%); z-index: 20; margin: 0; padding: 7px 14px; border-radius: 10px; background: #111; border: 1px solid #343434; color: var(--ap-ink); font-size: 13px; white-space: nowrap; display: flex; gap: 8px; }

/* comentários */
.chip { font-size: 11px; border-radius: 20px; padding: 0 8px; line-height: 18px; background: var(--tint); color: var(--orange-ink); white-space: nowrap; }
.chip.g { background: rgba(255, 255, 255, 0.08); color: var(--ap-dim); }
.ap-c { border: 1px solid transparent; border-radius: 10px; padding: 8px; display: flex; flex-direction: column; gap: 4px; transition: border-color 0.2s; }
.ap-c:hover { background: rgba(255, 255, 255, 0.04); }
.ap-c.flash { border-color: var(--ap-brand); }
.ap-c.done { opacity: 0.65; }
.ap-h { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; font-size: 13px; }
.ap-h .mono { font-size: 11px; color: var(--ap-dim); font-family: inherit; }
.ap-n { width: 20px; height: 20px; border: 0; padding: 0; border-radius: 10px 10px 10px 2px; background: var(--ap-brand); color: #080808; font: 500 11px/20px v-bind(SANS); text-align: center; flex-shrink: 0; cursor: pointer; }
.ap-n.r { background: #1f7a4d; color: #fff; }
.ap-n.lost { background: transparent; border: 1.5px dashed var(--ap-dim); color: var(--ap-dim); line-height: 17px; }
.ap-where { margin: 0; font-size: 12px; color: var(--ap-dim); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ap-body { margin: 0; font-size: 14px; color: var(--ap-ink); overflow-wrap: anywhere; }
.ap-reply { margin: 2px 0 0; padding-left: 10px; border-left: 2px solid var(--ap-border); font-size: 13px; color: var(--body); overflow-wrap: anywhere; }
.ap-links { display: flex; gap: 14px; margin-top: 2px; font-size: 13px; }
.ap-links .linkish, .ap-toggle, .ap-add, .ap-pop .linkish { color: var(--ap-dim); background: none; border: 0; padding: 0; cursor: pointer; font: inherit; }
.ap-links .linkish:hover, .ap-toggle:hover, .ap-pop .linkish:hover { color: #fff; text-decoration: underline; }
.ap-toggle { align-self: flex-start; font-size: 13px; margin-left: 8px; }
.ap.dark textarea, .ap-name, .ap-linkrow input { width: 100%; box-sizing: border-box; border: 1px solid #4a4a4a; border-radius: 8px; padding: 8px; font: 14px/1.4 v-bind(SANS); background: #262626; color: var(--ap-ink); resize: vertical; }
.ap.dark textarea:focus, .ap-name:focus { outline: 1px solid var(--ap-brand); border-color: var(--ap-brand); }
.ap-acts { display: flex; gap: 6px; justify-content: flex-end; }
.ap-btn { display: inline-flex; align-items: center; justify-content: center; border: 1px solid #4a4a4a; background: transparent; color: var(--ink); border-radius: 8px; padding: 6px 12px; font: 500 13px/1.2 v-bind(SANS); cursor: pointer; text-decoration: none; }
.ap-btn:hover { background: var(--ap-hover); }
.ap-btn.p { background: var(--ap-brand, var(--orange)); border-color: var(--ap-brand, var(--orange)); color: #080808; }
.ap-btn.sm { padding: 3px 8px; font-size: 12px; white-space: nowrap; }
.ap-btn.wide { width: 100%; }
.ap-btn:disabled { opacity: 0.5; cursor: not-allowed; }
.ap-msg { margin: 0; font-size: 13px; color: var(--body); background: rgba(255, 255, 255, 0.06); border-radius: 8px; padding: 8px 10px; }
.ap-note { font-size: 12px; color: var(--ap-dim, var(--muted)); margin: 0; line-height: 1.4; }
.ap-note.pad { padding: 4px 8px 8px; }
.ap-typed { margin: 0; font-size: 12.5px; line-height: 18px; color: var(--ap-ink); background: #262626; border: 1px solid #444; border-radius: 8px; padding: 10px; overflow-wrap: anywhere; white-space: pre-wrap; max-height: 40vh; overflow: auto; }
.ap-pop { position: fixed; z-index: 50; width: 300px; box-sizing: border-box; background: var(--ap-menu); border: 1px solid var(--ap-menu-line); border-radius: 14px;
  padding: 10px; display: flex; flex-direction: column; gap: 8px; box-shadow: 0 16px 48px rgba(0, 0, 0, 0.5); max-height: calc(100vh - 16px); overflow: auto; color: var(--ap-ink); }
.ap-pop-acts { align-items: center; gap: 14px; font-size: 13px; }
.ap-x { margin-left: auto; border: 0; background: transparent; color: var(--ap-dim); font-size: 18px; line-height: 1; cursor: pointer; padding: 0 2px; }
.ap-pop-to { display: flex; align-items: center; gap: 8px; min-width: 0; }
.ap-pop-where { font-size: 12px; color: var(--ap-dim); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; }
.ap-mention { display: inline-flex; gap: 6px; align-items: center; border: 0; border-radius: 6px; padding: 2px 6px 2px 8px; background: var(--tint); color: var(--orange-ink); font-weight: 600; font-size: 13px; cursor: pointer; flex-shrink: 0; }
.ap-mention span { font-weight: 400; opacity: 0.7; }
.ap-add { font-size: 13px; flex-shrink: 0; }
.ap-sh-t { margin: 0; font-size: 15px; font-weight: 500; }
.ap-choice { display: flex; gap: 10px; align-items: flex-start; text-align: left; padding: 10px; border: 1px solid #444; border-radius: 10px; background: transparent; color: var(--ap-ink); cursor: pointer; font: inherit; }
.ap-choice.on { border-color: var(--ap-brand); background: var(--tint); }
.ap-choice b { display: block; font-weight: 500; font-size: 14px; }
.ap-choice small { color: var(--body); font-size: 12px; line-height: 1.4; }
.ap-radio { width: 16px; height: 16px; border-radius: 50%; border: 1.5px solid #777; flex-shrink: 0; margin-top: 2px; box-sizing: border-box; }
.ap-choice.on .ap-radio { border: 5px solid var(--ap-brand); }
.ap-linkrow { display: flex; gap: 6px; }
.ap-linkrow input { flex: 1; min-width: 0; font-size: 12px; }
.ap-err { margin: 0; font-size: 12.5px; line-height: 1.35; color: #e58a8a; display: flex; gap: 8px; align-items: flex-start; }

/* lista e telas de erro (fora do artefato: o tema do Jarbas) */
.ap-oops { padding-top: clamp(32px, 12vh, 120px); }
.ap-oops > p { color: var(--body); max-width: 46ch; }
.ap-oops > .ap-btn { display: inline-flex; }
.ap-empty .ap-btn { border-color: var(--line); color: var(--ink); border-radius: 20px; padding: 6px 14px; }
.ap-empty .ap-btn.p { background: var(--orange); border-color: var(--orange); color: #080808; }
.ap-pubchip { margin-left: 8px; font-family: var(--mono); }
.ap-empty { max-width: 720px; width: 100%; margin: 0 auto; padding: 32px max(16px, env(safe-area-inset-right)) 32px max(16px, env(safe-area-inset-left)); }
.ap-empty h1 { font-size: 28px; line-height: 32px; letter-spacing: -0.8px; font-weight: 400; margin: 6px 0 12px; text-wrap: balance; }
.ap-offmsg { background: var(--warn-bg); border: 1px solid var(--warn-line); color: var(--warn); border-radius: 10px; padding: 10px 12px; }
.ap-index { list-style: none; padding: 0; margin: 16px 0 0; display: flex; flex-direction: column; }
.ap-index a { display: flex; flex-direction: column; gap: 4px; padding: 14px 0; border-top: 1px solid var(--rule); text-decoration: none; }

@media (max-width: 820px) {
  .ap-top { padding-top: env(safe-area-inset-top); height: calc(44px + env(safe-area-inset-top)); }
  .ap-ib { min-width: 40px; height: 40px; }
  .ap-ib.xs { min-width: 32px; height: 32px; }
  .ap-hide-s { display: none; }
  .ap-share { padding: 0 9px; }
  .ap-title { max-width: none; flex: 1; }
  .ap-top .ap-sp { display: none; }
  .ap-sub { padding-right: 8px; }
  .ap-fit button { padding: 0 8px; }
  .ap-talk, .ap-cpanel, .ap-sharebox, .ap-play, .ap-more, .ap-pages, .ap-export { position: fixed; left: 8px; right: 8px; top: auto; bottom: max(8px, env(safe-area-inset-bottom)); width: auto; max-height: 70vh; overflow: auto; }
  .ap-zoom { position: absolute; }
  .ap-pop { left: 8px; right: 8px; top: auto !important; bottom: max(8px, env(safe-area-inset-bottom)); width: auto; }
  .ap-hint { white-space: normal; width: max-content; max-width: calc(100% - 24px); }
}
</style>

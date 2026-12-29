<script>
import { reactive as reativo } from 'vue'
// servidor → pedido a caminho ou recém-respondido. Fora do componente: sair da tela e voltar mostra o envio como está
const envios = reativo(new Map())
const faltas = reativo({}) // um por pedido: ver outro (ou sair da tela) não apaga o que você escrevia
const julgando = reativo(new Set()) // pedidos com o "Ficou bom" ou o "Reenviar" a caminho
</script>
<script setup>
// Servidores do srv, agrupados pela sessão que recebe os pedidos de cada um, e a tela ao vivo de um deles.
// A tela é uma aba de verdade do Chrome do Mac (grupo Jarbas, logada): o app mostra o print dela algumas vezes por segundo,
// o toque vira clique lá e "Selecionar" transforma o próximo toque na escolha de um elemento para o pedido de correção.
// Iframe não serve: no iPhone *.localhost é o próprio celular, e no Mac o CRM perde o login dentro de outro site.
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { clock, post } from './api.js'
import DrawShot from './DrawShot.vue'
import { flatten, shrink } from './draw.js'
import { t, tn } from './i18n.js'

const props = defineProps({ canAnswer: Boolean, selected: { type: String, default: null }, pedido: { type: String, default: null } })
const emit = defineEmits(['open', 'pedido'])

const data = ref(null)
const err = ref('')
const msg = ref(null)
const STATUS = { busy: 'working', idle: 'idle', waiting: 'waiting for you' }
const kind = (repo) => (/^nectar-reloaded/.test(repo) ? 'vue' : /^nectarcrm/.test(repo) ? 'crm' : repo.replace(/^nectar-?/, '') || repo)

async function load() {
  try {
    const r = await fetch('/api/servers')
    if (!r.ok) throw new Error()
    data.value = await r.json()
    err.value = ''
  } catch {
    err.value = t('Could not read the srv servers.')
  }
}
const groups = computed(() => {
  const by = new Map()
  const loose = []
  for (const s of data.value?.servers ?? []) {
    if (!s.session) { loose.push(s); continue }
    if (!by.has(s.session.sessionId)) by.set(s.session.sessionId, { who: s.session, items: [] })
    by.get(s.session.sessionId).items.push(s)
  }
  return { list: [...by.values()].sort((a, b) => a.who.name.localeCompare(b.who.name)), loose }
})
const cur = computed(() => data.value?.servers.find((s) => s.name === props.selected) ?? null)

async function bind(server, sessionId, el) {
  try { data.value = await post('/api/servers/bind', { server, sessionId }) } catch (e) {
    msg.value = { err: true, text: e.message }
    if (el) el.value = '' // não vinculou: o seletor não pode ficar na sessão escolhida
  }
}

// ---- tela ao vivo ----
const shot = ref(null) // {src, vw, vh, dpr}
const liveErr = ref('')
const stage = ref(null)
const img = ref(null)
let loopId = 0
const wait = (ms) => new Promise((r) => setTimeout(r, ms))

async function tela(op, extra = {}) {
  return post('/api/tela', { op, server: props.selected, ...extra })
}
function scaleFor() {
  const box = stage.value?.getBoundingClientRect()
  if (!box || !shot.value) return 0.5
  const want = (box.width * (window.devicePixelRatio || 1)) / (shot.value.vw * (shot.value.dpr || 1))
  return Math.min(1, Math.max(0.3, Math.round(want * 20) / 20))
}
// loopId muda a cada servidor aberto: o que foi pedido no de antes não mexe na tela, nos pontos nem no texto do de agora
let erroDoLaco = false
async function grab() {
  const id = loopId
  const r = await tela('shot', { scale: scaleFor() })
  if (id !== loopId) return
  shot.value = { src: `data:${r.mime};base64,${r.image}`, vw: r.viewport[0], vh: r.viewport[1], dpr: r.dpr }
}
async function run(id) {
  shot.value = null
  liveErr.value = ''
  try {
    await tela('open')
    for (let i = 0; i < 40 && !stage.value && id === loopId; i++) await wait(250) // a lista ainda carregando
    if (id !== loopId) return
    await autoSize()
  } catch (e) {
    if (id === loopId) liveErr.value = e.message
    return
  }
  while (id === loopId) {
    if (document.hidden || choosing.value) { await wait(500); continue } // a extensão faz uma coisa por vez: a seleção vai na frente
    try {
      await grab()
      if (id === loopId && erroDoLaco) liveErr.value = '' // o erro de um toque ou de um texto seu fica à vista
      erroDoLaco = false
    } catch (e) {
      if (id !== loopId) return
      liveErr.value = e.message
      erroDoLaco = true
      await wait(2000)
    }
    await wait(350)
  }
}
// no celular a aba passa a ter o tamanho da tela dele (o CRM vira a versão estreita); no Mac volta ao da janela
async function autoSize() {
  size.value = null
  const box = stage.value?.getBoundingClientRect()
  if (box && window.innerWidth <= 720) await tela('size', { w: Math.round(box.width), h: Math.round(box.height) })
  else await tela('size', { reset: true })
}
const SIZES = [{ w: 390, h: 844, k: 'm' }, { w: 768, h: 1024, k: 't' }, { w: 1280, h: 800, k: 'd' }]
const size = ref(null)
async function setSize(s) {
  const id = loopId
  try {
    if (size.value === s.w) await autoSize()
    else { await tela('size', { w: s.w, h: s.h }); if (id === loopId) size.value = s.w }
    if (id === loopId) await grab().catch(() => {})
  } catch (e) {
    if (id === loopId) liveErr.value = e.message
  }
}
function start() {
  loopId++
  picking.value = choosing.value = false
  cancel()
  size.value = null
  const v = envios.get(props.selected)
  if (v) { points.value = v.pontos; errors.value = v.erros; refAtt.value = v.ref; sid.value = v.quem }
  respondeu()
  if (props.selected) run(loopId)
}
function respondeu() { // a resposta do envio deste servidor chegou, com você aqui ou ao voltar
  const v = envios.get(props.selected)
  if (!v || v.indo) return
  envios.delete(props.selected)
  if (v.motivo) return (msg.value = { err: true, text: v.motivo })
  msg.value = { text: v.r.queued ? naFila(v.r) : t('Sent to {session}. I will let you know when it is ready to check.', { session: v.r.session }) }
  picking.value = false
  cancel()
  load()
}
watch(() => props.selected, () => { msg.value = null; start() }) // o recado era do servidor de antes
watch(() => envios.get(props.selected)?.indo, (indo) => { if (indo === false) respondeu() }) // depois do de cima: ao voltar, é o start() que mostra a resposta

const pointAt = (cx, cy) => {
  const r = img.value.getBoundingClientRect()
  return { x: Math.round(((cx - r.left) / r.width) * shot.value.vw), y: Math.round(((cy - r.top) / r.height) * shot.value.vh) }
}
async function act(op, extra) {
  if (!props.canAnswer) return
  const id = loopId
  if (!erroDoLaco) liveErr.value = ''
  try {
    const r = await tela(op, extra)
    if (id === loopId) await grab().catch(() => {})
    return r
  } catch (e) {
    if (id !== loopId) return
    liveErr.value = e.message
    setTimeout(() => { if (!erroDoLaco && liveErr.value === e.message) liveErr.value = '' }, 8000)
  }
}
async function tap(cx, cy) {
  if (!shot.value || !props.canAnswer) return
  const p = pointAt(cx, cy)
  if (picking.value) {
    if (choosing.value || sending.value) return // ainda lendo o ponto anterior, ou mandando
    if (points.value.length >= 12) { picking.value = false; return }
    choosing.value = true
    const id = loopId
    try {
      const got = await tela('pick', p)
      if (id !== loopId) return
      points.value.push(reactive({ pick: got, text: '', strokes: [] }))
      openPt.value = points.value.length - 1
      if (pageErrors.value) errors.value = pageErrors.value
      if (window.innerWidth > 720) setTimeout(() => document.getElementById('sv-text')?.focus(), 0)
    } catch (e) {
      if (id === loopId) liveErr.value = e.message
    } finally {
      if (id === loopId) choosing.value = false
    }
    return
  }
  act('click', p)
}
// mouse: clique e roda; dedo: toque é clique, arrastar é rolar
let wheelDy = 0, wheelT = null
function onWheel(e) {
  if (!shot.value) return
  e.preventDefault()
  wheelDy += e.deltaY * (shot.value.vw / img.value.getBoundingClientRect().width)
  clearTimeout(wheelT)
  wheelT = setTimeout(() => { const dy = Math.round(wheelDy); wheelDy = 0; if (dy) act('scroll', { dy }) }, 120)
}
let touch = null
function onTouchStart(e) { const t = e.touches[0]; touch = { x: t.clientX, y: t.clientY } }
function onTouchEnd(e) {
  if (!touch) return
  const t = e.changedTouches[0]
  const dy = t.clientY - touch.y, dx = t.clientX - touch.x
  const start = touch
  touch = null
  e.preventDefault()
  if (Math.abs(dy) < 10 && Math.abs(dx) < 10) return tap(start.x, start.y)
  if (Math.abs(dy) > Math.abs(dx)) act('scroll', { dy: Math.round(-dy * (shot.value.vw / img.value.getBoundingClientRect().width) * 1.5) })
}
function onClick(e) { if (e.pointerType !== 'touch') tap(e.clientX, e.clientY) }

const typing = ref(false)
const typed = ref('')
const digitando = ref(false)
async function sendTyped(enter) {
  if (digitando.value) return
  digitando.value = true
  const texto = typed.value, id = loopId
  try {
    if (texto && !(await act('type', { text: texto }))) return // não digitou: o texto fica no campo, e sem Enter
    if (typed.value === texto) typed.value = ''
    if (enter && id === loopId) await act('key', { key: 'Enter' })
  } finally {
    digitando.value = false
  }
}
const busyLogin = ref(false)
async function signIn() {
  busyLogin.value = true
  await act('login')
  busyLogin.value = false
}

// ---- pedido: pontos numerados, cada um com a sua nota e o print riscado; erros da página e "deveria ficar assim" ----
const picking = ref(false)
const choosing = ref(false)
const points = ref([]) // [{pick: {element, shots, url}, text, strokes}]
const openPt = ref(0)
const errors = ref([])
const refAtt = ref(null) // {artifact, title} | {image, title}
const refMenu = ref(false)
const arts = ref([])
const sid = ref('')
const sending = computed(() => !!envios.get(props.selected)?.indo)
const showWhat = ref(false)
const aoWhat = ({ el }) => { el.parentElement.scrollTop = el.offsetTop - el.parentElement.offsetTop } // abre à vista, na parte que rola
// os erros da aba vão no pedido: lidos ao ligar o Selecionar, enquanto você mira (a 1ª leitura liga o depurador e demora)
const pageErrors = ref(null)
watch(picking, (on) => {
  if (!on || points.value.length || !props.selected) return
  pageErrors.value = null
  const id = loopId
  tela('errors').then((r) => { if (id !== loopId) return; pageErrors.value = r.errors; if (points.value.length) errors.value = r.errors }).catch(() => {})
})
const target = computed(() => (sid.value ? data.value?.sessions.find((x) => x.sessionId === sid.value) : cur.value?.session) ?? null)
const canSend = computed(() => props.canAnswer && points.value.length > 0 && points.value.every((p) => p.text.trim()) && !!target.value && !sending.value)
const shotOf = (p) => p.pick.shots.ponto || p.pick.shots.tela
const short = (el) => el.selector.split(' > ').pop()
const where = (el) => [short(el), el.vue ? el.vue.split('/').pop() : el.component].filter(Boolean).join(' · ')
const pinStyle = (p) => {
  const b = imgBox.value, r = p.pick.element.rect
  if (!b || !shot.value) return { display: 'none' }
  return { left: `${b.left + ((r.x + r.w) / shot.value.vw) * b.w - 10}px`, top: `${b.top + (r.y / shot.value.vh) * b.h - 10}px` }
}
const boxStyle = (p) => {
  const b = imgBox.value, r = p.pick.element.rect
  if (!b || !shot.value) return { display: 'none' }
  const kx = b.w / shot.value.vw, ky = b.h / shot.value.vh
  return { left: `${b.left + r.x * kx}px`, top: `${b.top + r.y * ky}px`, width: `${r.w * kx}px`, height: `${r.h * ky}px` }
}
const errSummary = computed(() => {
  const net = errors.value.filter((e) => / → /.test(e)).length
  const con = errors.value.length - net
  return [con && tn(con, '{n} console error', '{n} console errors'), net && tn(net, '{n} failed request', '{n} failed requests')].filter(Boolean).join(' · ')
})
function cancel() { points.value = []; openPt.value = 0; errors.value = []; refAtt.value = null; refMenu.value = false; sid.value = ''; showWhat.value = false }
function drop(i) {
  points.value.splice(i, 1)
  openPt.value = Math.max(0, Math.min(openPt.value - (i < openPt.value ? 1 : 0), points.value.length - 1)) // o aberto continua aberto
  if (!points.value.length) cancel()
}
async function openRefs() {
  refMenu.value = !refMenu.value
  if (refMenu.value && !arts.value.length) {
    try { arts.value = ((await (await fetch('/api/artifacts')).json()).items || []).slice(0, 8) } catch { arts.value = [] }
  }
}
async function refFile(e) {
  const f = e.target.files?.[0]
  e.target.value = ''
  if (!f) return
  const id = loopId
  try { const image = await shrink(f); if (id === loopId) { refAtt.value = { image, title: f.name || 'print' }; refMenu.value = false } } catch (err) { msg.value = { err: true, text: err.message } }
}
function onPaste(e) {
  if (!points.value.length) return
  const f = [...(e.clipboardData?.items || [])].find((i) => i.type.startsWith('image/'))?.getAsFile()
  if (f) { e.preventDefault(); refFile({ target: { files: [f], value: '' } }) }
}
const naFila = (r) => (r.atras ? `${t('It goes in after the request already waiting for {session}.', { session: r.session })} ${r.motivo || ''}`.trim() : t('{session} is working: I will send it when it stops.', { session: r.session }))
async function send() {
  if (!canSend.value) return
  const onde = props.selected, quem = sid.value || undefined, erros = errors.value, ref_ = refAtt.value, url = points.value[0].pick.url, last = points.value[points.value.length - 1].pick // antes de esperar: trocar de servidor limpa tudo isto
  const pontos = points.value
  envios.set(onde, { indo: true, pontos, erros, ref: ref_, quem: quem || '', motivo: '', r: null })
  try {
    const pts = await Promise.all(pontos.map(async (p) => ({ text: p.text.trim(), element: p.pick.element, ponto: await flatten(shotOf(p), p.strokes) })))
    const refBody = ref_?.artifact ? { artifact: ref_.artifact } : ref_?.image ? { image: ref_.image } : undefined
    const r = await post('/api/pedido', { server: onde, url, sessionId: quem,
      points: pts, tela: last.shots.tela, errors: erros, ref: refBody })
    Object.assign(envios.get(onde), { r, indo: false })
  } catch (e) {
    Object.assign(envios.get(onde), { motivo: e.message || t("Couldn't send."), indo: false })
  }
}

// ---- pins sobre a tela: a posição do print dentro do palco ----
const imgBox = ref(null)
function measure() {
  const s = stage.value?.getBoundingClientRect(), r = img.value?.getBoundingClientRect()
  imgBox.value = s && r ? { left: r.left - s.left, top: r.top - s.top, w: r.width, h: r.height } : null
}
function onKey(e) { if (e.key === 'Escape' && picking.value) picking.value = false }

// ---- antes e depois ----
const ST = { trabalhando: 'working', conferindo: 'taking the after', conferir: 'to check', ok: 'looks good', fila: 'queued', fechou: 'session closed' }
const acomp = computed(() => data.value?.acomp ?? [])
const ped = computed(() => acomp.value.find((e) => e.id === props.pedido) ?? null)
const cmpPt = ref(0)
const slide = ref(50)
const again = computed({ get: () => faltas[props.pedido] || '', set: (v) => { faltas[props.pedido] = v } })
const judging = computed(() => julgando.has(props.pedido))
const printUrl = (n) => (n ? `/api/pedidos/print/${encodeURIComponent(n)}` : null)
const tabName = (t) => { const w = (t || '').trim(); return w.length > 24 ? w.slice(0, 23).trimEnd() + '…' : w }
const minutes = (e) => (e.doneAt && e.sentAt ? Math.max(1, Math.round((e.doneAt - e.sentAt) / 60)) : null)
watch(() => props.pedido, () => { msg.value = null; cmpPt.value = 0; slide.value = 50 })
watch(() => [ped.value?.id, ped.value?.status], ([id, st], [antesId, antes]) => {
  if (id !== antesId || antes !== 'fila' || st === antes) return
  msg.value = null // "mando quando ela parar" já não vale
})
watch([() => ped.value?.naoFoi && ped.value.falta, () => ped.value?.id], ([f]) => { if (f && faltas[props.pedido] === undefined) again.value = f }, { immediate: true }) // o que não entrou volta para o campo
async function verdict(ok) {
  if (!ped.value || judging.value || (!ok && !again.value.trim())) return
  const id = ped.value.id, falta = again.value
  julgando.add(id)
  try {
    const r = await post('/api/pedido/conferir', ok ? { id, ok: true } : { id, ok: false, text: falta.trim() })
    if (props.pedido === id) msg.value = { text: ok ? t('Closed. Looks good.') : r.queued ? naFila(r) : t('Resent to {session}.', { session: r.session }) }
    if (faltas[id] === falta) delete faltas[id] // o que você digitou depois de enviar fica
    await load()
  } catch (e) {
    if (props.pedido === id) msg.value = { err: true, text: e.message }
  }
  julgando.delete(id)
}

let poll = null
const onVisible = () => { if (!document.hidden) load() }
onMounted(() => {
  load()
  poll = setInterval(() => { if (!document.hidden) load() }, 10000)
  document.addEventListener('visibilitychange', onVisible)
  window.addEventListener('keydown', onKey)
  window.addEventListener('resize', measure)
  document.addEventListener('paste', onPaste)
  start()
})
onBeforeUnmount(() => {
  loopId++
  clearInterval(poll)
  document.removeEventListener('visibilitychange', onVisible)
  window.removeEventListener('keydown', onKey)
  window.removeEventListener('resize', measure)
  document.removeEventListener('paste', onPaste)
})
</script>

<template>
  <div class="sv" :class="{ open: !!selected || !!pedido }">
    <aside class="sv-list" :aria-label="t('Servers in srv')">
      <p v-if="err" class="sv-msg err">{{ err }}</p>
      <p v-else-if="!data" class="mono sv-empty">{{ t('Loading…') }}</p>
      <template v-else>
        <template v-if="acomp.length">
          <div class="sv-grp"><span class="nm">{{ t('Requests') }}</span></div>
          <button v-for="e in acomp.slice(0, 6)" :key="e.id" type="button" class="fi" :class="{ on: e.id === pedido }" @click="emit('pedido', e.id)">
            <span class="fi-t">{{ e.pedido }}</span>
            <small class="mono"><span class="st" :class="e.status">{{ t(ST[e.status] ?? e.status) }}</span>{{ e.name }} · {{ clock(e.sentAt * 1000) }}<template v-if="e.round > 1"> · {{ t('attempt {n}', { n: e.round }) }}</template></small>
          </button>
        </template>
        <template v-for="g in groups.list" :key="g.who.sessionId">
          <div class="sv-grp"><span class="nm">{{ g.who.name }}</span><span class="st mono">● {{ t(STATUS[g.who.status] ?? g.who.status) }}</span></div>
          <button v-for="s in g.items" :key="s.name" type="button" class="sv-row" :class="{ on: s.name === selected }" :title="s.url" @click="emit('open', s.name)">
            <span class="dot" :class="{ off: s.state !== 'no ar' }"></span><span class="u">{{ s.name }}</span><span class="k">{{ s.state === 'no ar' ? kind(s.repo) : s.state }}</span>
          </button>
        </template>
        <template v-if="groups.loose.length">
          <div class="sv-grp"><span class="nm">{{ t('No open session') }}</span></div>
          <template v-for="s in groups.loose" :key="s.name">
            <button type="button" class="sv-row" :class="{ on: s.name === selected }" :title="s.url" @click="emit('open', s.name)">
              <span class="dot" :class="{ off: s.state !== 'no ar' }"></span><span class="u">{{ s.name }}</span><span class="k">{{ s.state === 'no ar' ? kind(s.repo) : s.state }}</span>
            </button>
            <div v-if="s.state === 'no ar' && data.sessions.length && canAnswer" class="sv-note">
              <b v-if="s.owner && s.owner !== 'terminal'">{{ s.ownerOpen ? t('The session that started this server ({owner}) does not receive requests through Jarbas.', { owner: s.owner }) : t('{owner} was closed.', { owner: s.owner }) }}</b>
              <b v-else>{{ t('Server started from the terminal.') }}</b>
              {{ s.suggest[0] ? t('Looks like it belongs to session {name}.', { name: s.suggest[0].name }) : t('Choose the session that receives its requests.') }}
              <div class="row">
                <button v-if="s.suggest[0]" type="button" class="sb p" @click="bind(s.name, s.suggest[0].sessionId)">{{ t('Link') }}</button>
                <select :aria-label="t('Choose the session')" @change="(e) => e.target.value && bind(s.name, e.target.value, e.target)">
                  <option value="">{{ s.suggest[0] ? t('Choose another') : t('Choose a session…') }}</option>
                  <option v-for="x in data.sessions" :key="x.sessionId" :value="x.sessionId">{{ x.name }}</option>
                </select>
              </div>
            </div>
          </template>
        </template>
        <p v-if="!data.servers.length" class="sv-empty">{{ t('No servers in srv. Start one with') }} <code>srv up</code> {{ t('in the project folder.') }}</p>
      </template>
    </aside>

    <section class="sv-live" :aria-label="t('Live screen')">
      <template v-if="cur">
        <div class="sv-bar">
          <button type="button" class="sb icon only-m" :aria-label="t('Back to the list')" @click="emit('open', null)">‹</button>
          <span v-if="cur.session" class="chip"><span class="d"></span>{{ cur.session.name }}</span>
          <div class="where">
            <b class="only-m">{{ cur.session?.name ?? cur.name }}</b>
            <span class="mono">{{ cur.name }} · {{ liveErr ? t('stopped') : shot ? t('live') : t('opening…') }}</span>
          </div>
          <template v-if="canAnswer">
            <button type="button" class="sb icon only-d" :title="t('Back')" :aria-label="t('Back')" @click="act('back')">‹</button>
            <button type="button" class="sb icon only-d" :title="t('Reload')" :aria-label="t('Reload')" @click="act('reload')">↻</button>
            <button type="button" class="sb icon" :class="{ on: typing }" :title="t('Type on screen')" :aria-label="t('Type on screen')" @click="typing = !typing">Aa</button>
            <span class="sizes" role="group" :aria-label="t('Tab size on the Mac')">
              <button v-for="z in SIZES" :key="z.w" type="button" :class="{ on: size === z.w }" :aria-pressed="size === z.w" :title="`${z.w}×${z.h}`" @click="setSize(z)">
                <svg v-if="z.k === 'm'" viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.4"><rect x="3.5" y="1" width="5" height="10" rx="1" /></svg>
                <svg v-else-if="z.k === 't'" viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.4"><rect x="2" y="1" width="8" height="10" rx="1" /></svg>
                <svg v-else viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.4"><rect x="1" y="2" width="10" height="7" rx="1" /><path d="M4 11h4" /></svg>{{ z.w }}
              </button>
            </span>
            <button type="button" class="sb p" :class="{ on: picking }" @click="picking = !picking">
              <span class="cur"></span>{{ picking ? (points.length ? t('Selecting · {n}', { n: points.length }) : t('Selecting')) : points.length ? t('+ point · {n}', { n: points.length }) : t('Select') }}
            </button>
          </template>
        </div>
        <form v-if="typing" class="sv-type" @submit.prevent="sendTyped(true)">
          <input v-model="typed" class="mono" :readonly="digitando" :placeholder="t('Type into the focused field on screen (never a password)')" autocomplete="off" />
          <button type="button" class="sb" :disabled="digitando" @click="sendTyped(false)">{{ t('Type') }}</button>
          <button type="submit" class="sb p">{{ t('Type + Enter') }}</button>
          <button type="button" class="sb" :disabled="busyLogin" :title="t('Signs in with the password saved in Chrome or in ~/.jarbas/.env')" @click="signIn">{{ busyLogin ? t('Signing in…') : t('Sign in with saved password') }}</button>
        </form>
        <p v-if="liveErr" class="sv-msg err">{{ liveErr }}</p>
        <p v-if="msg" class="sv-msg" :class="{ err: msg.err }" role="status">{{ msg.text }}</p>
        <div ref="stage" class="stage" :class="{ picking }" @wheel="onWheel">
          <img v-if="shot" ref="img" :src="shot.src" :alt="t('Live screen of the server')" draggable="false"
               @load="measure" @click="onClick" @touchstart.passive="onTouchStart" @touchend="onTouchEnd" />
          <p v-else-if="!liveErr" class="mono sv-empty">{{ t('Opening the tab in Chrome on the Mac…') }}</p>
          <template v-for="(p, i) in points" :key="i">
            <span class="ebox" :class="{ cur: i === openPt }" :style="boxStyle(p)"></span>
            <span class="pin on-stage" :class="{ cur: i === openPt }" :style="pinStyle(p)">{{ i + 1 }}</span>
          </template>
          <p v-if="shot" class="hint" :class="{ beside: points.length }">{{ choosing ? t('Reading the element…') : picking ? (points.length ? t('Tap another point · Esc to finish') : t('Tap the element you want to fix')) : points.length ? t('Select to add another point') : t('Tap clicks on the screen · Select picks an element') }}</p>
        <div v-if="points.length" class="sv-sheet" :inert="sending" role="dialog" :aria-label="t('Fix request')" @wheel.stop @click.stop>
          <div class="grab only-m"></div>
          <div class="sh-h"><b>{{ t('Request') }}</b><small class="mono">{{ tn(points.length, '{n} point', '{n} points') }}</small>
            <button v-if="!picking && points.length < 12" type="button" class="lnk" @click="picking = true">{{ t('+ point') }}</button></div>
          <div class="sh-b">
            <div v-for="(p, i) in points" :key="p" class="pt" data-toque :class="{ open: i === openPt }" @click="openPt = i">
              <span class="pin">{{ i + 1 }}</span>
              <div class="c">
                <div class="s mono" :title="p.pick.element.selector">{{ where(p.pick.element) }}</div>
                <template v-if="i === openPt">
                  <DrawShot v-if="shotOf(p)" :src="shotOf(p)" :strokes="p.strokes" />
                  <textarea id="sv-text" v-model="p.text" :readonly="sending" :placeholder="t('What to fix at point {n}?', { n: i + 1 })" @keydown.meta.enter="send" @keydown.ctrl.enter="send"></textarea>
                </template>
                <div v-else class="tx" :class="{ hold: !p.text.trim() }">{{ p.text.trim() || t('Note for point {n}…', { n: i + 1 }) }}<span v-if="p.strokes.length" class="mono"> · {{ t('marked up') }}</span></div>
              </div>
              <button type="button" class="rm" :aria-label="t('Remove point {n}', { n: i + 1 })" @click.stop="drop(i)">×</button>
            </div>
            <div class="extras">
              <div v-if="errors.length" class="ex"><span class="ic e">!</span><div class="c"><b>{{ errSummary }}</b><small class="mono" :title="errors.join('\n')">{{ errors.join(' · ') }}</small></div>
                <button type="button" class="rm" :aria-label="t('Do not send the errors')" @click="errors = []">×</button></div>
              <div v-if="refAtt" class="ex"><img v-if="refAtt.image" class="thumbref" :src="refAtt.image" alt="" /><span v-else class="thumbref art">◫</span>
                <div class="c"><b>{{ t('Should look like this') }}</b><small>{{ refAtt.artifact ? t('mockup “{title}”', { title: refAtt.title }) : t('reference screenshot') }}</small></div>
                <button type="button" class="rm" :aria-label="t('Remove the reference')" @click="refAtt = null">×</button></div>
              <template v-else>
                <button type="button" class="lnk" @click="openRefs">{{ t('+ Should look like this') }}</button>
                <div v-if="refMenu" class="refs">
                  <button v-for="a in arts" :key="a.id" type="button" class="ref-i" @click="refAtt = { artifact: a.id, title: a.title }; refMenu = false"><span>◫</span>{{ a.title }}</button>
                  <p v-if="!arts.length" class="mono sv-empty" style="padding: 6px 4px">{{ t('No mockups in Jarbas.') }}</p>
                  <label class="ref-i"><span>⇪</span>{{ t('A screenshot (or paste with ⌘V)') }}<input type="file" accept="image/*" hidden @change="refFile" /></label>
                </div>
              </template>
            </div>
            <div v-if="showWhat" class="what mono" @vue:mounted="aoWhat">
              <div>{{ t('Screen: {url}', { url: points[0].pick.url }) }}</div>
              <div v-for="(p, i) in points" :key="i">{{ i + 1 }}) {{ p.pick.element.selector }}<template v-if="p.pick.element.text"> “{{ p.pick.element.text }}”</template></div>
              <div>{{ t('+ a screenshot of each point (with the markings) and of the screen, saved on the Mac') }}</div>
            </div>
          </div>
          <div class="sh-f">
            <div class="to">{{ t('Goes to') }}
              <span v-if="cur.session && !sid" class="chip"><span class="d"></span>{{ cur.session.name }}</span>
              <select v-model="sid" :aria-label="t('Session that receives the request')">
                <option value="">{{ cur.session ? t('change…') : t('Choose a session…') }}</option>
                <option v-for="x in data.sessions" :key="x.sessionId" :value="x.sessionId">{{ x.name }}</option>
              </select>
            </div>
            <div class="bal-f">
              <button type="button" class="lnk" @click="showWhat = !showWhat">{{ showWhat ? t('Hide') : t('See what is sent') }}</button>
              <span><button type="button" class="sb" @click="picking = false; cancel()">{{ t('Cancel') }}</button> <button type="button" class="sb p" :disabled="!canSend" @click="send">{{ sending ? t('Sending…') : points.length > 1 ? t('Send {n} points', { n: points.length }) : t('Send') }}</button></span>
            </div>
          </div>
        </div>
        </div>
      </template>
      <div v-else-if="pedido" class="cmp">
        <template v-if="!ped">
          <button type="button" class="sb icon only-m" :aria-label="t('Back to the list')" @click="emit('pedido', null)">‹</button>
          <p class="mono sv-empty">{{ data ? t('This request is no longer in the list.') : t('Loading…') }}</p>
        </template>
        <template v-else>
          <div class="cmp-h">
            <button type="button" class="sb icon only-m" :aria-label="t('Back to the list')" @click="emit('pedido', null)">‹</button>
            <div class="where"><h3>{{ ped.pedido }}</h3><small class="mono">{{ ped.name }} · {{ ped.server }}</small></div>
            <span class="timeline mono">
              <span>{{ t('sent {time}', { time: clock(ped.sentAt * 1000) }) }}</span>
              <span v-if="minutes(ped)">{{ t('worked {n} min', { n: minutes(ped) }) }}</span>
              <span class="st" :class="ped.status">{{ t(ST[ped.status] ?? ped.status) }}</span>
            </span>
          </div>
          <p v-if="msg" class="sv-msg" :class="{ err: msg.err }" role="status">{{ msg.text }}</p>
          <p v-if="ped.naoFoi && !msg" class="sv-msg err" role="status">{{ t('Your request did not go in: {error}', { error: ped.naoFoi }) }}</p>
          <div v-if="ped.points.length > 1" class="ptabs" role="tablist">
            <button v-for="(p, i) in ped.points" :key="i" type="button" role="tab" :aria-selected="i === cmpPt" :class="{ on: i === cmpPt }" @click="cmpPt = i"><i class="pin">{{ i + 1 }}</i>{{ tabName(p.text) }}</button>
          </div>
          <template v-for="(p, i) in ped.points" :key="i">
            <template v-if="i === cmpPt">
              <div class="pair">
                <div class="side2"><div class="lb"><b>{{ t('BEFORE') }}</b><span class="mono">{{ ped.round > 1 ? t('fix {n}', { n: ped.round - 1 }) : clock(ped.sentAt * 1000) }}</span></div>
                  <div class="win"><img v-if="p.antes || ped.tela" :src="printUrl(p.antes || ped.tela)" :alt="t('Before')" /></div></div>
                <div class="side2 after"><div class="lb"><b>{{ t('AFTER') }}</b><span class="mono">{{ p.depois ? (p.moved ? t('the element moved') : t('{time} · same selector', { time: clock(ped.doneAt * 1000) })) : '' }}</span></div>
                  <div class="win"><img v-if="p.depois" :src="printUrl(p.depois)" :alt="t('After')" />
                    <p v-else class="mono sv-empty">{{ ped.error || (ped.status === 'conferindo' ? t('Taking the screenshot now…') : ped.status === 'fechou' ? t('The session closed before finishing.') : t('The session is still working. The after shows up when it stops.')) }}</p></div></div>
              </div>
              <div v-if="p.depois && (p.antes || ped.tela)" class="slider" :style="{ '--x': slide + '%' }">
                <img :src="printUrl(p.antes || ped.tela)" :alt="t('Before')" />
                <img class="after" :src="printUrl(p.depois)" :alt="t('After')" />
                <span class="t1">{{ t('BEFORE') }}</span><span class="t2">{{ t('AFTER') }}</span><span class="handle"></span>
                <input v-model="slide" type="range" min="0" max="100" :aria-label="t('Compare before and after')" />
              </div>
            </template>
          </template>
          <div class="said">
            <div class="said-c"><h5>{{ t('You asked') }}</h5><p>{{ ped.points[cmpPt]?.text || ped.pedido }}</p></div>
            <div v-if="ped.reply" class="said-c"><h5>{{ t('The session replied') }}</h5><p>{{ ped.reply }}</p></div>
          </div>
          <div v-if="canAnswer && (ped.status === 'conferir' || ped.status === 'ok')" class="verdict">
            <button v-if="ped.status === 'conferir'" type="button" class="big ok" :disabled="judging" @click="verdict(true)">{{ t('✓ Looks good') }}</button>
            <span v-else class="big ok closed">{{ t('✓ Looks good') }}</span>
            <form class="redo" @submit.prevent="verdict(false)">
              <input v-model="again" :placeholder="t('Not right: what is still missing?')" :aria-label="t('What is still missing')" />
              <button type="submit" class="sb p" :disabled="judging || !again.trim()">{{ t('Resend') }}</button>
            </form>
          </div>
        </template>
      </div>
      <div v-else class="sv-pickone">
        <p class="mono">{{ t('Choose a server to see its live screen.') }}</p>
        <template v-if="data?.pedidos?.length || data?.fila?.length">
          <h3>{{ t('Requests') }}</h3>
          <div v-for="q in data.fila" :key="q.id" class="req"><p>{{ q.pedido }}</p><small class="mono">{{ q.server }} → {{ q.name }} · <b class="q">{{ t('queued') }}</b></small></div>
          <div v-for="(p, i) in data.pedidos" :key="i" class="req"><p>{{ p.pedido }}</p><small class="mono">{{ clock(p.at) }} · {{ p.server }} → {{ p.name }} · <b :class="p.ok ? 'ok' : 'no'">{{ p.ok ? t('sent') : p.error || t('not sent') }}</b></small></div>
        </template>
      </div>
    </section>
  </div>
</template>

<style scoped>
.sv { display: flex; height: calc(100dvh - 81px); min-height: 0; }
.sv-list { width: 320px; flex: none; border-right: 1px solid var(--rule); overflow: auto; padding-bottom: 16px; }
.sv-grp { display: flex; align-items: center; gap: 8px; padding: 16px 20px 6px; }
.sv-grp .nm { font-weight: 700; font-size: 14px; }
.sv-grp .st { margin-left: auto; font-size: 11px; color: var(--muted); }
.sv-row { display: flex; align-items: center; gap: 9px; width: 100%; padding: 8px 20px; border: 0; border-left: 3px solid transparent; background: none; text-align: left; color: var(--ink); cursor: pointer; font: inherit; }
.sv-row:hover { background: var(--card); }
.sv-row.on { background: var(--tint); border-left-color: var(--orange); }
.dot { width: 8px; height: 8px; border-radius: 50%; background: var(--ok); flex: none; }
.dot.off { background: var(--quiet); }
.u { font: 500 12px var(--mono); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; flex: 1; }
.k { font: 500 10.5px var(--mono); color: var(--muted); border: 1px solid var(--line); border-radius: 4px; padding: 1px 5px; }
.sv-note { margin: 4px 20px 8px; padding: 10px; border-radius: 10px; background: var(--tint); border: 1px solid var(--warn-line); font-size: 12.5px; color: var(--body); }
.sv-note b { color: var(--ink); }
.row { display: flex; gap: 6px; margin-top: 8px; flex-wrap: wrap; }
select { font: inherit; font-size: 12.5px; padding: 6px 8px; border: 1px solid var(--line); border-radius: 8px; background: var(--paper); color: var(--ink); max-width: 100%; }
.sv-empty { padding: 24px 20px; color: var(--muted); }
.sv-msg { margin: 8px 16px 0; padding: 8px 12px; border-radius: 10px; font-size: 13px; background: color-mix(in srgb, var(--ok) 14%, var(--paper)); color: var(--ink); }
.sv-msg.err { background: var(--warn-bg); color: var(--err); }

.sb { height: 34px; padding: 0 14px; border-radius: 40px; border: 1px solid var(--quiet); background: var(--paper); color: var(--ink); font: inherit; font-size: 13px; font-weight: 500; cursor: pointer; display: inline-flex; align-items: center; gap: 6px; }
.sb.p { background: var(--accent); border-color: var(--accent); color: var(--on-accent); }
.sb.p.on { background: var(--ink); border-color: var(--ink); color: var(--paper); }
.sb.icon { width: 34px; padding: 0; justify-content: center; font-size: 15px; }
.sb.icon.on { border-color: var(--ink); }
.sb:disabled { opacity: .45; cursor: not-allowed; }
.cur { width: 10px; height: 10px; border: 2px solid currentColor; border-radius: 2px; }
.chip { display: inline-flex; align-items: center; gap: 6px; border: 1px solid var(--line); border-radius: 999px; padding: 4px 10px 4px 8px; font-size: 12.5px; font-weight: 500; white-space: nowrap; }
.chip .d { width: 7px; height: 7px; border-radius: 50%; background: var(--ok); }

.sv-live { flex: 1; min-width: 0; display: flex; flex-direction: column; background: var(--card); position: relative; }
.sv-bar { display: flex; align-items: center; gap: 8px; padding: 10px 14px; border-bottom: 1px solid var(--rule); background: var(--paper); }
.where { flex: 1; min-width: 0; display: flex; flex-direction: column; }
.where .mono { font-size: 11px; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.sv-type { display: flex; gap: 6px; padding: 8px 14px; border-bottom: 1px solid var(--rule); background: var(--paper); flex-wrap: wrap; }
.sv-type input { flex: 1; min-width: 160px; height: 34px; border: 1px solid var(--line); border-radius: 8px; padding: 0 10px; background: var(--paper); color: var(--ink); font-size: 12.5px; }
.stage { flex: 1; min-height: 0; position: relative; display: flex; align-items: flex-start; justify-content: center; padding: 12px; overflow: clip; }
.stage img { max-width: 100%; max-height: 100%; border-radius: 8px; box-shadow: 0 0 0 1px var(--line); cursor: pointer; user-select: none; -webkit-user-select: none; touch-action: none; }
.stage.picking img { cursor: crosshair; box-shadow: 0 0 0 2px var(--orange); }
.hint { position: absolute; left: 50%; bottom: 18px; transform: translateX(-50%); margin: 0; background: #080808; color: #fff; font-size: 12px; padding: 7px 12px; border-radius: 999px; white-space: nowrap; pointer-events: none; opacity: .9; }

.sv-sheet { position: absolute; right: 16px; top: 16px; bottom: 16px; width: 380px; display: flex; flex-direction: column; z-index: 5; background: var(--paper); border: 1.5px solid var(--ink); border-radius: 14px; overflow: hidden; }
.sh-h { display: flex; align-items: center; gap: 8px; padding: 12px 14px 10px; border-bottom: 1px solid var(--rule); }
.sh-h b { font-size: 14px; }
.sh-h small { font-size: 11px; color: var(--muted); }
.sh-h .lnk { margin-left: auto; }
.sh-b { flex: 1; min-height: 0; overflow: auto; padding: 8px 0; }
.pt { display: flex; gap: 10px; padding: 8px 10px 8px 14px; align-items: flex-start; cursor: pointer; }
.pt .c { flex: 1; min-width: 0; }
.pt .s { font-size: 10.5px; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; margin: 2px 0 6px; }
.pt .tx { font-size: 13px; color: var(--ink); }
.pt .tx.hold { color: var(--muted); }
.pt .tx .mono { font-size: 10.5px; color: var(--orange-ink); }
.pt.open { background: var(--card); border-top: 1px solid var(--rule); border-bottom: 1px solid var(--rule); padding-bottom: 12px; cursor: default; }
.pt textarea { width: 100%; margin: 8px 0 0; min-height: 60px; }
.rm { border: 0; background: none; color: var(--muted); font-size: 16px; line-height: 1; padding: 2px 4px; cursor: pointer; flex: none; }
.rm:hover { color: var(--ink); }
.pin { width: 20px; height: 20px; border-radius: 50%; background: var(--orange); color: var(--on-orange); font: 700 10.5px var(--mono); display: grid; place-items: center; flex: none; font-style: normal; }
.pin.on-stage { position: absolute; width: 22px; height: 22px; font-size: 11px; z-index: 3; pointer-events: none; box-shadow: 0 0 0 2px #fff, 0 0 0 3.5px #080808, 0 6px 14px rgba(0,0,0,.35); }
.pin.on-stage.cur { transform: scale(1.18); }
.ebox { position: absolute; z-index: 2; pointer-events: none; border: 2px dashed var(--orange); border-radius: 6px; background: rgba(255, 89, 0, .06); }
.ebox.cur { border-style: solid; }
.extras { padding: 8px 14px 4px; display: flex; flex-direction: column; gap: 8px; align-items: flex-start; }
.ex { align-self: stretch; border: 1px solid var(--line); border-radius: 10px; padding: 8px 6px 8px 10px; display: flex; gap: 9px; align-items: center; font-size: 12.5px; color: var(--body); }
.ex .ic { width: 24px; height: 24px; border-radius: 6px; display: grid; place-items: center; flex: none; font: 700 12px var(--mono); }
.ex .ic.e { background: var(--warn-bg); color: var(--err); }
.ex b { color: var(--ink); font-weight: 500; }
.ex small { display: block; font-size: 10.5px; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.ex .c { flex: 1; min-width: 0; }
.thumbref { width: 44px; height: 30px; border-radius: 5px; border: 1px solid var(--line); flex: none; object-fit: cover; }
.thumbref.art { display: grid; place-items: center; color: var(--orange-ink); background: var(--tint); }
.refs { align-self: stretch; border: 1px solid var(--line); border-radius: 10px; padding: 4px; display: flex; flex-direction: column; }
.ref-i { display: flex; gap: 8px; align-items: center; border: 0; background: none; color: var(--ink); font: inherit; font-size: 12.5px; text-align: left; padding: 7px 8px; border-radius: 7px; cursor: pointer; }
.ref-i:hover { background: var(--card); }
.ref-i span { color: var(--orange-ink); width: 14px; }
.sh-f { border-top: 1px solid var(--rule); padding: 10px 0 12px; }
.sizes { display: inline-flex; border: 1px solid var(--line); border-radius: 999px; padding: 2px; gap: 2px; background: var(--paper); flex: none; }
.sizes button { font: 500 11px var(--mono); padding: 4px 9px; border-radius: 999px; color: var(--muted); display: inline-flex; align-items: center; gap: 5px; border: 0; background: none; cursor: pointer; }
.sizes button.on { background: var(--ink); color: var(--paper); }
.sizes svg { width: 11px; height: 11px; }
.hint.beside { left: calc(50% - 200px); }
textarea { display: block; width: calc(100% - 28px); margin: 10px 14px 0; border: 1.5px solid var(--ink); border-radius: 10px; padding: 9px 10px; min-height: 76px; resize: vertical; font: inherit; font-size: 14px; background: var(--paper); color: var(--ink); box-sizing: border-box; }
textarea:focus { outline: 2px solid var(--accent-ink); outline-offset: 1px; }
.to { display: flex; align-items: center; gap: 8px; padding: 10px 14px; font-size: 13px; color: var(--body); flex-wrap: wrap; }
.what { margin: 8px 14px 4px; padding: 9px 10px; border-radius: 8px; background: var(--card); font-size: 11px; color: var(--body); display: flex; flex-direction: column; gap: 3px; word-break: break-all; }
.bal-f { display: flex; justify-content: space-between; align-items: center; gap: 8px; padding: 0 14px; }
.lnk { border: 0; background: none; color: var(--orange-ink); font: inherit; font-size: 13px; font-weight: 500; cursor: pointer; padding: 0; }

.sv-pickone { padding: 28px 32px; overflow: auto; }
.sv:has(~ .ms-pill) .sv-pickone { padding-bottom: 98px; }
.sv-pickone h3 { margin: 24px 0 8px; font-size: 15px; }
.req { padding: 10px 0; border-bottom: 1px solid var(--rule); }
.req p { margin: 0; font-size: 14px; color: var(--body); }
.req small { color: var(--muted); font-size: 11px; }
.req .ok { color: var(--ok); } .req .no { color: var(--err); } .req .q { color: var(--orange-ink); }

.fi { display: block; width: 100%; text-align: left; padding: 9px 20px; border: 0; border-left: 3px solid transparent; background: none; color: var(--ink); font: inherit; cursor: pointer; }
.fi:hover { background: var(--card); }
.fi.on { background: var(--tint); border-left-color: var(--orange); }
.fi-t { display: block; font-size: 13px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.fi small { display: flex; gap: 6px; align-items: center; font-size: 10.5px; color: var(--muted); margin-top: 3px; }
.st { font: 600 10.5px var(--mono); border-radius: 999px; padding: 1px 7px; background: var(--card); color: var(--body); border: 1px solid var(--line); white-space: nowrap; }
.st.conferir { background: var(--orange); border-color: var(--orange); color: var(--on-orange); }
.st.ok { background: none; border-color: var(--ok); color: var(--ok); }
.st.fechou { color: var(--err); }

.cmp { flex: 1; min-height: 0; padding: 18px 22px; display: flex; flex-direction: column; gap: 14px; overflow: auto; background: var(--paper); }
.cmp-h { display: flex; align-items: center; gap: 10px; }
.cmp-h h3 { margin: 0; font-size: 17px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.cmp-h small { font-size: 11px; color: var(--muted); }
.timeline { display: flex; align-items: center; font-size: 11px; color: var(--muted); flex: none; }
.timeline > span { display: flex; align-items: center; }
.timeline > span:not(:last-child)::after { content: ""; width: 22px; height: 1px; background: var(--line); margin: 0 8px; }
.ptabs { display: flex; gap: 6px; flex-wrap: wrap; }
.ptabs button { display: inline-flex; align-items: center; gap: 7px; border: 1px solid var(--line); border-radius: 999px; padding: 4px 11px 4px 5px; font: inherit; font-size: 12.5px; color: var(--body); background: none; cursor: pointer; }
.ptabs button.on { border-color: var(--ink); color: var(--ink); }
.ptabs .pin { width: 18px; height: 18px; font-size: 10px; }
.pair { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.side2 { border: 1px solid var(--line); border-radius: 12px; overflow: hidden; background: var(--card); min-width: 0; }
.side2 .lb { display: flex; justify-content: space-between; gap: 8px; padding: 8px 12px; font: 600 11px var(--mono); color: var(--muted); }
.side2 .lb b { color: var(--ink); font-weight: 600; }
.side2.after { border-color: var(--ok); }
.side2.after .lb b { color: var(--ok); }
.win { height: 240px; display: grid; place-items: center; background: var(--card); overflow: hidden; }
.win img { max-width: 100%; max-height: 100%; object-fit: contain; }
.win .sv-empty { color: var(--muted); text-align: center; padding: 16px; }
.slider { flex: none; display: none; position: relative; border-radius: 12px; overflow: hidden; border: 1px solid var(--line); background: var(--card); }
.slider img { display: block; width: 100%; height: 220px; object-fit: contain; }
.slider img.after { position: absolute; inset: 0; clip-path: inset(0 0 0 var(--x, 50%)); background: var(--card); }
.slider .handle { position: absolute; top: 0; bottom: 0; left: var(--x, 50%); width: 2px; background: #fff; box-shadow: 0 0 0 1px #080808; z-index: 3; }
.slider .handle::after { content: "‹ ›"; position: absolute; top: 50%; left: 50%; transform: translate(-50%, -50%); width: 30px; height: 30px; border-radius: 50%; background: #080808; color: #fff; font: 600 12px var(--mono); display: grid; place-items: center; border: 1.5px solid #fff; }
.slider input { position: absolute; inset: 0; width: 100%; height: 100%; opacity: 0; cursor: ew-resize; z-index: 4; margin: 0; }
.slider .t1, .slider .t2 { position: absolute; top: 8px; font: 600 10px var(--mono); padding: 2px 7px; border-radius: 999px; z-index: 3; }
.slider .t1 { left: 8px; background: #080808; color: #fff; }
.slider .t2 { right: 8px; background: #1f7a4d; color: #fff; }
.said { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.said-c { border: 1px solid var(--line); border-radius: 12px; padding: 12px 14px; background: var(--paper); min-width: 0; }
.said-c h5 { margin: 0 0 6px; font: 600 11px var(--mono); color: var(--muted); letter-spacing: .04em; text-transform: uppercase; }
.said-c p { margin: 0; color: var(--body); font-size: 13px; white-space: pre-line; overflow-wrap: anywhere; }
.verdict { display: flex; gap: 10px; align-items: center; }
.big { height: 40px; padding: 0 18px; border-radius: 999px; font: inherit; font-size: 14px; font-weight: 500; display: inline-flex; align-items: center; gap: 8px; border: 1px solid var(--quiet); background: var(--paper); color: var(--ink); cursor: pointer; flex: none; }
.big.ok { background: #1f7a4d; border-color: #1f7a4d; color: #fff; }
.big.closed { opacity: .6; cursor: default; }
.big:disabled { opacity: .5; }
.redo { flex: 1; min-width: 0; border: 1.5px solid var(--ink); border-radius: 999px; height: 40px; display: flex; align-items: center; padding: 0 4px 0 16px; gap: 6px; }
.redo input { flex: 1; min-width: 0; border: 0; background: none; color: var(--ink); font: inherit; font-size: 13.5px; outline: none; }
.only-m { display: none; }

@media (max-width: 1023px) {
  .sv-bar { flex-wrap: wrap; }
  .sizes { order: 9; }
}
@media (max-width: 720px) {
  .sv { height: auto; min-height: calc(100dvh - 140px); }
  .sv-list { width: 100%; border: 0; padding-bottom: calc(100px + env(safe-area-inset-bottom)); } /* passa da barra de baixo */
  .sv:has(~ .ms-pill) .sv-list { padding-bottom: calc(154px + env(safe-area-inset-bottom)); }
  .sv-live { display: none; }
  .sv.open .sv-list { display: none; }
  .sv.open .sv-live { display: flex; position: fixed; inset: 0; z-index: 60; padding-top: env(safe-area-inset-top); }
  .only-m { display: inline-flex; }
  .where .only-m { display: block; font-size: 14px; }
  .only-d, .sv-bar > .chip { display: none; }
  .stage { padding: 0; align-items: flex-start; }
  .stage img { border-radius: 0; box-shadow: none; }
  .sv-sheet { left: 0; right: 0; bottom: 0; width: auto; border: 0; border-radius: 20px 20px 0 0; box-shadow: 0 -10px 30px rgba(0,0,0,.18); padding-bottom: calc(env(safe-area-inset-bottom) + 14px); max-height: 85%; }
  .grab { width: 40px; height: 5px; border-radius: 3px; background: var(--quiet); margin: 10px auto 2px; display: block; }
  .sv-pickone { display: none; }
  .sv.open .cmp { padding: 12px 14px calc(env(safe-area-inset-bottom) + 14px); }
  .cmp-h h3 { font-size: 15px; white-space: normal; }
  .cmp-h { flex-wrap: wrap; }
  .timeline { flex-basis: 100%; }
  .pair { grid-template-columns: 1fr; }
  .pair:has(+ .slider) { display: none; }
  .slider { display: block; }
  .said { grid-template-columns: 1fr; }
  .verdict { flex-direction: column; align-items: stretch; }
  .big { justify-content: center; }
  .sv-sheet { top: auto; max-height: 62%; }
  .hint.beside { left: 50%; top: 12px; bottom: auto; }
}
</style>

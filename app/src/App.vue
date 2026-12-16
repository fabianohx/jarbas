<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import GoalPanel from './GoalPanel.vue'
import InteractiveMode from './InteractiveMode.vue'
import SessionPage from './SessionPage.vue'
import SettingsPage from './SettingsPage.vue'
import ServersPage from './ServersPage.vue'
import StateDot from './StateDot.vue'
import { post, previewLabel } from './api.js'
import { nowOf } from './status.js'

const state = ref(null)
const live = ref(false)
const tab = ref('pending')
const now = ref(Date.now())
const openId = ref(null)
const closeBtn = ref(null)
let source, ticker

const me = ref({ canAnswer: false })
const sending = ref(null) // pergunta enviando agora
const feedback = ref({}) // pergunta -> { ok, text }
const pushState = ref('unsupported') // on | off | denied | install | unsupported
const pushMsg = ref('')
const PUSH_TEXT = {
  off: 'Receba um aviso neste aparelho quando uma sessão precisar de você.',
  install: 'Para receber avisos no iPhone, abra o Jarbas pela Tela de Início: Compartilhar → Adicionar à Tela de Início.',
  denied: 'Os avisos estão bloqueados neste navegador. Libere nas configurações do site e recarregue.',
}
const appHeaders = { 'Content-Type': 'application/json', 'X-Jarbas': '1' }
const b64ToBytes = (b64) => Uint8Array.from(atob((b64 + '='.repeat((4 - (b64.length % 4)) % 4)).replace(/-/g, '+').replace(/_/g, '/')), (c) => c.charCodeAt(0))
const device = () => (/iPhone|iPad/.test(navigator.userAgent) ? 'iPhone' : /Mac/.test(navigator.userAgent) ? 'Mac' : 'outro') + ' · ' + location.host

async function saveSubscription(sub) {
  const r = await fetch('/api/push/subscribe', { method: 'POST', headers: appHeaders, body: JSON.stringify({ subscription: sub.toJSON(), device: device() }) })
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || 'Não deu para registrar o aparelho.')
}
async function initPush() {
  if (!('serviceWorker' in navigator)) return
  const reg = await navigator.serviceWorker.register('/sw.js')
  navigator.serviceWorker.addEventListener('message', (e) => { if (e.data?.open) openById(e.data.open); else if (e.data?.hash) { location.hash = e.data.hash; fromHash() } })
  const ios = /iPhone|iPad/.test(navigator.userAgent)
  const standalone = window.matchMedia('(display-mode: standalone)').matches || navigator.standalone
  if (!('PushManager' in window) || !('Notification' in window)) {
    pushState.value = ios && !standalone ? 'install' : 'unsupported'
    return
  }
  if (Notification.permission === 'denied') return (pushState.value = 'denied')
  const sub = await reg.pushManager.getSubscription()
  if (sub && Notification.permission === 'granted') {
    pushState.value = 'on'
    saveSubscription(sub).catch(() => {}) // garante que o servidor conhece este aparelho
  } else {
    pushState.value = 'off'
  }
}
async function enablePush() {
  pushMsg.value = ''
  try {
    if ((await Notification.requestPermission()) !== 'granted') {
      pushState.value = Notification.permission === 'denied' ? 'denied' : 'off'
      return
    }
    const reg = await navigator.serviceWorker.ready
    const { key } = await (await fetch('/api/push/key')).json()
    const sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64ToBytes(key) })
    await saveSubscription(sub)
    pushState.value = 'on'
    pushMsg.value = 'Avisos ativos neste aparelho.'
  } catch (err) {
    pushMsg.value = err.message || 'Não deu para ativar os avisos.'
  }
}
async function testPush() {
  pushMsg.value = 'Mandando um aviso de teste…'
  try {
    const r = await (await fetch('/api/push/test', { method: 'POST', headers: appHeaders, body: '{}' })).json()
    pushMsg.value = r.ok ? 'Aviso de teste enviado.' : 'O serviço de push recusou: ' + (r.results || []).map((x) => x.status).join(', ')
  } catch {
    pushMsg.value = 'Sem conexão com o Jarbas.'
  }
}
function openById(id) {
  if (pending.value.some((p) => p.sessionId === id)) explain({ sessionId: id })
}

const shadowOnly = computed(() => decided.value.length > 0 && decided.value.every((d) => d.mode === 'sombra'))
const differ = (d) => d.contested || d.verdict === 'diferente'
const short = (t) => (t && t.length > 80 ? t.slice(0, 79) + '…' : t || '')
const verdictText = (d) => ({ igual: 'você respondeu igual', diferente: `você respondeu “${short(d.reply)}”`, pendente: 'ainda sem resposta sua', auto: 'o Jarbas respondeu' })[d.verdict] || ''

const qkey = (p) => p.sessionId + '|' + p.since // uma pergunta: a sessão e o marco dela
const other = ref(false) // campo "Outra resposta…" aberto na barra
const otherText = ref('')

// por que não dá para responder pelo app; '' quando dá
function blocked(p) {
  if (!me.value.canAnswer) return 'Só o dono desta máquina responde pelo app.'
  if (!p.answerable) return p.source === 'permissao' ? 'Permissões só no terminal.' : 'Este diálogo só pode ser respondido no terminal.'
  if (!p.canSend) return 'Responder pelo app não está liberado para esta sessão.'
  return ''
}
const busy = (p) => sending.value === qkey(p) || feedback.value[qkey(p)]?.ok

async function reply(p, body) {
  if (blocked(p) || busy(p)) return
  const k = qkey(p)
  sending.value = k
  feedback.value = { ...feedback.value, [k]: null }
  let res
  try {
    const r = await fetch('/api/answer', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Jarbas': '1' },
      body: JSON.stringify({ sessionId: p.sessionId, since: p.since, ...body }),
    })
    const data = await r.json().catch(() => ({}))
    res = r.ok ? { ok: true, text: 'Enviado. A sessão seguiu.' } : { ok: false, text: data.error || 'Não deu para enviar.' }
  } catch {
    res = { ok: false, text: 'Sem conexão com o Jarbas.' }
  }
  feedback.value = { ...feedback.value, [k]: res }
  sending.value = null
  if (res.ok) { other.value = false; otherText.value = '' }
  return res
}
// objetivo da sessão, proposta do Jarbas e responder sozinho
const nowMs = ref(Date.now())
const secTicker = setInterval(() => { nowMs.value = Date.now() }, 1000)
function autoLeft(p) {
  if (!p.autoAt) return null
  return Math.max(0, Math.round((Date.parse(p.autoAt) - nowMs.value) / 1000))
}
// tela da sessão
const sessionOpen = ref(null)
const interactive = ref(false) // modo interativo: a fila em tela cheia
const openSession = computed(() => sessions.value.find((s) => s.sessionId === sessionOpen.value) ?? null)
function showSession(id) {
  openId.value = null
  scopeOpen.value = false
  sessionOpen.value = id
}
const showNow = (s) => where(s) === 'atua' && s.state === 'trabalhando' && !s.apiWait
function rowClick(e, s) {
  if (e.target.closest('button:not(.name-btn), a, input')) return
  showSession(s.sessionId)
}
async function cancelAuto(p) {
  try {
    await post('/api/auto', { sessionId: p.sessionId, since: p.since, cancel: true })
    p.autoAt = null
  } catch (e) {
    feedback.value = { ...feedback.value, [qkey(p)]: { ok: false, text: e.message } }
  }
}
// cards que o Jarbas abre sozinho (sessão parada sem pergunta): o botão manda a proposta
const SEND_LABEL = { regra: 'Mandar a instrução', proximo: 'Mandar o próximo passo', circulo: 'Pedir outra abordagem', contexto: 'Compactar agora', fechamento: 'Conferir e fechar' }
async function hideClose(p) {
  try {
    await post('/api/goal', { sessionId: p.sessionId, hideClose: p.goal?.text || '' })
  } catch (e) {
    feedback.value = { ...feedback.value, [qkey(p)]: { ok: false, text: e.message } }
  }
}
function editProposal(p) {
  otherText.value = p.proposal
  other.value = true
}

function sendOther(p) {
  const text = otherText.value.trim()
  if (text) reply(p, { text })
}

// quanto o Jarbas faz: nível por sessão (Fora, Avisa, Age), nível de sessão nova e pastas ignoradas
const levelWant = ref({}) // sessionId -> nível enquanto o servidor não confirma
const defaultWant = ref(null)
const scopeMsg = ref('')
const ignorePath = ref('')
const scopeInfo = computed(() => state.value?.scope ?? { default: 'fora', ignored: [], home: '' })
const defaultLevel = computed(() => defaultWant.value ?? scopeInfo.value.default)
const newSessionsIn = computed(() => defaultLevel.value !== 'fora')
const lvl = (s) => (s.scope === 'ignorada' ? 'ignorada' : levelWant.value[s.sessionId] ?? s.level ?? (s.scope === 'atua' ? 'avisa' : 'fora'))
// o efeito vem do servidor (desligado = fora); só a escolha ainda não confirmada é deduzida aqui
const where = (s) => (s.scope !== 'ignorada' && levelWant.value[s.sessionId] ? (levelWant.value[s.sessionId] === 'fora' ? 'fora' : 'atua') : s.scope)
const LEVELS = [['fora', 'Fora'], ['avisa', 'Avisa'], ['age', 'Age']]
// acerto da sombra: igual ao que você fez, nas últimas vezes
const TRUST_MIN = 5
const meter = (sh) => [...(sh?.last ?? []), ...Array(Math.max(0, TRUST_MIN - (sh?.last?.length ?? 0))).fill(null)]
const canPromote = (s) => lvl(s) === 'avisa' && s.shadow?.total >= TRUST_MIN && s.shadow.same / s.shadow.total >= 0.9
const actsBySession = computed(() => decided.value.reduce((m, d) => (d.mode === 'auto' ? m.set(d.session, (m.get(d.session) ?? 0) + 1) : m), new Map()))
const actsToday = (s) => actsBySession.value.get(s.name) ?? 0
function trustText(s) {
  const sh = s.shadow
  if (!sh?.total) return 'Sombra ainda sem casos'
  if (sh.total < TRUST_MIN) return `${sh.same} de ${sh.total} · pouco ainda para medir`
  if (canPromote(s)) return `${sh.same} de ${sh.total} iguais` // ao lado do “Deixar agir”: cabe no celular
  return `${sh.same} de ${sh.total} iguais a você` + (sh.miss && sh.same < sh.total ? ` · errou em “${sh.miss}”` : '')
}
function seeActs() {
  scopeOpen.value = false
  tab.value = 'decided'
}
const tilde = (p) => (p && scopeInfo.value.home && p.startsWith(scopeInfo.value.home) ? '~' + p.slice(scopeInfo.value.home.length) : p || '')
const cwds = computed(() => [...new Set(sessions.value.map((s) => tilde(s.cwd)).filter(Boolean))].sort())

async function postScope(body) {
  scopeMsg.value = ''
  try {
    const r = await fetch('/api/scope', { method: 'POST', headers: appHeaders, body: JSON.stringify(body) })
    const data = await r.json().catch(() => ({}))
    if (!r.ok) throw new Error(data.error || 'Não deu para mudar.')
    if (state.value) state.value = { ...state.value, scope: data.scope }
    return true
  } catch (err) {
    scopeMsg.value = err.message || 'Sem conexão com o Jarbas.'
    return false
  }
}
// Reavaliar: relê a sessão do zero, olha a tela e retoma se caiu por erro de conexão
const reevalMsg = ref({})
const reevalBusy = ref({})
async function reevaluate(s) {
  const id = s.sessionId
  reevalBusy.value = { ...reevalBusy.value, [id]: true }
  let msg
  try {
    const r = await fetch('/api/reevaluate', { method: 'POST', headers: appHeaders, body: JSON.stringify({ sessionId: id }) })
    const data = await r.json().catch(() => ({}))
    msg = r.ok ? data.note : data.error || 'Não deu para reavaliar.'
  } catch {
    msg = 'Sem conexão com o Jarbas.'
  }
  reevalBusy.value = { ...reevalBusy.value, [id]: false }
  reevalMsg.value = { ...reevalMsg.value, [id]: msg }
  setTimeout(() => {
    if (reevalMsg.value[id] === msg) reevalMsg.value = { ...reevalMsg.value, [id]: '' }
  }, 15000)
}
const pausedWant = ref(null)
const paused = computed(() => pausedWant.value ?? !!scopeInfo.value.paused)
async function setPaused() {
  if (!me.value.canAnswer) return
  pausedWant.value = !paused.value
  if (!(await postScope({ paused: pausedWant.value }))) pausedWant.value = null
}
const retryWant = ref(null)
const retryOn = computed(() => retryWant.value ?? !!scopeInfo.value.retry)
async function setRetry() {
  if (!me.value.canAnswer) return
  retryWant.value = !retryOn.value
  if (!(await postScope({ retry: retryWant.value }))) retryWant.value = null
}
// o card inteiro abre o Entender; botões, links e campos seguem fazendo o que fazem
function cardClick(e, p) {
  if (e.target.closest('button, a, input, textarea, select, label')) return
  if (window.getSelection()?.toString()) return
  explain(p)
}
const decText = (d) => (d.mode === 'sombra' ? `teria respondido “${d.answer}”` : d.gaveUp ? 'desistiu de retomar' : d.what === 'login' ? (d.ok ? `entrou em ${d.host} e avisou a sessão` : `não conseguiu entrar em ${d.host}: ${d.error}`) : d.ok ? `${d.what === 'answer' ? 'respondeu sozinho' : d.what === 'nudge' ? 'mandou o próximo passo' : 'retomou com'} “${d.answer}”` : `não conseguiu digitar “${d.answer}”`)
async function setDefault(l) {
  if (!me.value.canAnswer || l === defaultLevel.value) return
  defaultWant.value = l
  if (!(await postScope({ default: l }))) defaultWant.value = null
}
async function setLevel(s, l) {
  if (!me.value.canAnswer || lvl(s) === 'ignorada' || lvl(s) === l) return
  levelWant.value = { ...levelWant.value, [s.sessionId]: l }
  if (!(await postScope({ sessionId: s.sessionId, level: l }))) {
    const { [s.sessionId]: _, ...rest } = levelWant.value
    levelWant.value = rest
  }
}
async function addIgnore() {
  const path = ignorePath.value.trim()
  if (path && (await postScope({ ignore: path, on: true }))) ignorePath.value = ''
}
const removeIgnore = (path) => postScope({ ignore: path, on: false })
const scopeOpen = ref(false)
const scopeClose = ref(null)
const attachedCount = computed(() => sessions.value.filter((s) => where(s) === 'atua').length)
// o que o chip do topo diz: quantas sessões abertas o Jarbas cobre agora e, à parte, onde as novas entram sozinhas
const modeSummary = computed(() => (attachedCount.value === 0 ? 'nenhuma' : `${attachedCount.value} de ${sessions.value.length}`))
const newLevelLabel = computed(() => (newSessionsIn.value ? LEVELS.find(([k]) => k === defaultLevel.value)?.[1] : ''))
const scopeTitle = computed(() => `O Jarbas atua em ${modeSummary.value} sessões abertas. ${newLevelLabel.value ? `Toda sessão nova entra sozinha em ${newLevelLabel.value}.` : 'Sessão nova fica de fora até você incluir.'}`)
async function openScope() {
  openId.value = null
  scopeOpen.value = true
  scopeMsg.value = ''
  await nextTick()
  scopeClose.value?.focus()
}
// o retrato novo confirma o que ficou: solta o otimista
watch(state, (st) => {
  if (!st) return
  const left = {}
  for (const [sid, want] of Object.entries(levelWant.value)) {
    const s = st.sessions.find((x) => x.sessionId === sid)
    if (s && s.level !== want && s.scope !== 'ignorada') left[sid] = want
  }
  levelWant.value = left
  if (defaultWant.value && st.scope?.default === defaultWant.value) defaultWant.value = null
  if (retryWant.value !== null && !!st.scope?.retry === retryWant.value) retryWant.value = null
  if (pausedWant.value !== null && !!st.scope?.paused === pausedWant.value) pausedWant.value = null
})

const pending = computed(() => state.value?.pending ?? [])
const decided = computed(() => state.value?.decided ?? [])
const sessions = computed(() => state.value?.sessions ?? [])
// Sessões em grupos pelo estado; as que estão fora do Jarbas vão para o fim, apagadas
const SES_GROUPS = [['espera', 'Espera você'], ['trabalhando', 'Trabalhando'], ['parada', 'Parada'], ['fora', 'Fora do Jarbas']]
const LEVEL_LABEL = { age: 'Age', avisa: 'Avisa', fora: 'Fora', ignorada: 'Ignorada' }
const groupOf = (s) => (where(s) !== 'atua' ? 'fora' : ['espera', 'trabalhando'].includes(s.state) ? s.state : 'parada')
const sessionGroups = computed(() => SES_GROUPS.map(([key, label]) => ({ key, label, items: sessions.value.filter((s) => groupOf(s) === key) })).filter((g) => g.items.length))
const projectOf = (s) => s.project?.name || (s.cwd || '').split('/').filter(Boolean).pop() || ''

const headline = computed(() => {
  const n = pending.value.length
  if (!state.value || state.value.warming) return ['Lendo', 'as sessões…']
  if (n === 0) return ['Nada', 'espera você.']
  return [n === 1 ? '1 decisão' : `${n} decisões`, n === 1 ? 'espera você.' : 'esperam você.']
})

const sessionsSummary = computed(() => {
  const count = (w) => sessions.value.filter((s) => where(s) === w).length
  const parts = [[count('atua'), 'com o Jarbas'], [count('fora'), 'fora'], [count('ignorada'), count('ignorada') === 1 ? 'ignorada' : 'ignoradas']]
  return parts.filter(([n]) => n).map(([n, l]) => `${n} ${l}`).join(' · ')
})
const ageLine = computed(() => {
  const n = sessions.value.filter((s) => lvl(s) === 'age').length
  return n ? ` Age sozinho em ${n}.` : ''
})
const scopeLine = computed(() => {
  if (!state.value || state.value.warming) return ''
  if (paused.value) return 'O Jarbas está desligado: não lê, não avisa e não digita em nenhuma sessão.'
  const on = sessions.value.filter((s) => where(s) === 'atua').length
  const waitingOut = sessions.value.filter((s) => where(s) !== 'atua' && s.state === 'espera').map((s) => s.name)
  const out = waitingOut.length ? ` ${waitingOut.slice(0, 2).join(' e ')}${waitingOut.length > 2 ? ` e mais ${waitingOut.length - 2}` : ''} também ${waitingOut.length === 1 ? 'espera' : 'esperam'}, mas ${waitingOut.length === 1 ? 'está' : 'estão'} fora.` : ''
  if (newSessionsIn.value) {
    const n = scopeInfo.value.ignored.length
    const off = sessions.value.filter((s) => where(s) === 'fora').length
    const but = [off && (off === 1 ? '1 que você tirou' : `${off} que você tirou`), n && (n === 1 ? 'as de 1 pasta ignorada' : `as de ${n} pastas ignoradas`)].filter(Boolean)
    return `O Jarbas atua em todas as sessões${but.length ? `, menos ${but.join(' e ')}` : ''}.` + ageLine.value + out
  }
  if (!on) return 'O Jarbas ainda não atua em nenhuma sessão.' + out
  return `O Jarbas atua em ${on === 1 ? '1 sessão' : on + ' sessões'} que você escolheu.` + ageLine.value + out
})

// Faixa de fichas: quantas sessões em cada nível e o estado dos avisos, no lugar das frases
const levelCount = computed(() => {
  const c = { age: 0, avisa: 0, fora: 0 }
  for (const s of sessions.value) if (lvl(s) in c) c[lvl(s)]++
  return c
})
const outWaiting = computed(() => sessions.value.filter((s) => where(s) !== 'atua' && s.state === 'espera').length)
const PUSH_PILL = { off: 'ativar avisos', install: 'avisos: abra pela Tela de Início', denied: 'avisos bloqueados neste navegador' }
const pushPill = () => (pushState.value === 'off' ? enablePush() : (pushMsg.value = pushMsg.value === PUSH_TEXT[pushState.value] ? '' : PUSH_TEXT[pushState.value]))

// Jarbas decidiu: uma linha por decisão; o pedido e a regra só abrem no clique
const decOpen = ref('')
const decKey = (d) => d.at + d.sessionId
const decGlyph = (d) => (d.mode === 'sombra' ? '◌' : d.gaveUp || !d.ok ? '✕' : d.what === 'login' || d.what === 'answer' || d.what === 'nudge' ? '✓' : '↻')
const decBad = (d) => (d.mode === 'sombra' ? differ(d) : d.gaveUp || !d.ok)
const decShort = (d) => {
  if (d.mode === 'sombra') return `teria respondido “${short(d.answer)}”${d.verdict === 'igual' ? ' · igual a você' : differ(d) ? ' · diferente de você' : ''}`
  if (d.what === 'login') return d.ok ? `entrou em ${d.host}` : `não entrou: ${(d.error || '').replace(/^./, (c) => c.toLowerCase())}`
  return decText(d)
}

const clock = (iso) => (iso ? new Date(iso) : new Date()).toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' })

const dateLine = computed(() => {
  const d = state.value?.generatedAt ? new Date(state.value.generatedAt) : new Date()
  const day = d.toLocaleDateString('pt-BR', { weekday: 'long' }).replace('-feira', '')
  const month = d.toLocaleDateString('pt-BR', { month: 'short' }).replace('.', '')
  return `${day}, ${d.getDate()} ${month} · ${clock(d)}`
})

function ago(iso) {
  if (!iso) return ''
  const min = Math.max(0, Math.round((now.value - new Date(iso)) / 60000))
  if (min < 1) return 'agora'
  if (min < 60) return `há ${min} min`
  if (min < 1440) return `há ${Math.round(min / 60)} h`
  return `há ${Math.round(min / 1440)} d`
}

const rec = (p) => p.options.find((o) => o.recommended) ?? p.options[0]
// card: as respostas com o que cada uma faz; até 3 em rádio, mais que isso num menu
const choices = (p) => (p.options?.length ? (p.options.length > 3 ? 'select' : 'radio') : '')
const picks = ref({})
const cardPick = (p) => picks.value[qkey(p)] ?? primary(p)?.label
const setPick = (p, label) => (picks.value = { ...picks.value, [qkey(p)]: label })
const cardOpt = (p) => p.options.find((o) => o.label === cardPick(p))

const current = computed(() => pending.value.find((p) => p.sessionId === openId.value) ?? null)
const claudeRec = (p) => p.options.find((o) => o.recommended)
const agreement = (p) => {
  const c = claudeRec(p)
  if (!c || !p.jarbas?.choice) return ''
  return c.label === p.jarbas.choice ? 'igual ao Claude' : `o Claude recomenda “${c.label}”`
}
const primary = (p) => p.options.find((o) => p.rule?.label && o.label === p.rule.answer) ?? p.options.find((o) => o.label === p.jarbas?.choice) ?? rec(p)
const chosen = ref(null) // opção tocada na barra; começa na do Jarbas
const selected = (p) => p.options.find((o) => o.label === chosen.value) ?? primary(p)

async function explain(p) {
  scopeOpen.value = false
  openId.value = p.sessionId
  await nextTick()
  closeBtn.value?.focus()
}
function closeExplain() {
  openId.value = null
  other.value = false
}
function onKey(e) {
  if (e.key !== 'Escape') return
  if (scopeOpen.value) scopeOpen.value = false
  else if (interactive.value) interactive.value = false
  else if (openId.value) closeExplain()
  else if (sessionOpen.value) sessionOpen.value = null
}
// a pergunta foi respondida e saiu da lista: fecha a barra
watch(current, (c) => { if (!c) openId.value = null })
watch([openId, scopeOpen, sessionOpen, interactive], ([id, sc, so, im]) => {
  document.body.style.overflow = id || sc || so || im ? 'hidden' : ''
  other.value = false
  otherText.value = ''
  chosen.value = null
})
watch(() => current.value?.since, () => (chosen.value = null)) // pergunta nova na mesma sessão

// "Precisa de você" mostra as três listas; "Jarbas decidiu" e "Sessões" viram telas só com a lista delas (no Mac e no celular)
function go(name) {
  tab.value = name
  window.scrollTo({ top: 0 })
}

// a aba e a sessão aberta vão para o endereço (#/decidiu, #/sessoes, #/sessao/<id>): o refresh e o voltar respeitam
const HASH = { pending: '', decided: 'decidiu', sessions: 'sessoes', servers: 'servidores' }
const settingsOpen = ref(false)
const serverOpen = ref(null) // #/servidores/<nome>: a tela ao vivo desse servidor
const pedidoOpen = ref(null) // #/pedido/<id>: o antes e depois de um pedido de correção
function fromHash() {
  const h = location.hash.replace(/^#\/?/, '')
  settingsOpen.value = h === 'ajustes'
  const m = h.match(/^sessao\/(.+)$/)
  sessionOpen.value = m ? decodeURIComponent(m[1]) : null
  interactive.value = h === 'responder'
  const sv = h.match(/^servidores(?:\/(.+))?$/)
  serverOpen.value = sv && sv[1] ? decodeURIComponent(sv[1]) : null
  const pd = h.match(/^pedido\/([\w-]+)$/)
  pedidoOpen.value = pd ? pd[1] : null
  tab.value = m ? 'sessions' : sv || pd ? 'servers' : (Object.keys(HASH).find((k) => HASH[k] === h) ?? 'pending')
}
function toHash() {
  const want = settingsOpen.value ? '#/ajustes' : interactive.value ? '#/responder' : sessionOpen.value ? `#/sessao/${encodeURIComponent(sessionOpen.value)}` : tab.value === 'servers' && serverOpen.value ? `#/servidores/${encodeURIComponent(serverOpen.value)}` : tab.value === 'servers' && pedidoOpen.value ? `#/pedido/${pedidoOpen.value}` : HASH[tab.value] ? `#/${HASH[tab.value]}` : ''
  if (location.hash !== want) history.pushState(null, '', want || location.pathname + location.search)
}
fromHash()
watch([tab, sessionOpen, interactive, settingsOpen, serverOpen, pedidoOpen], toHash)

onMounted(async () => {
  window.addEventListener('popstate', fromHash)
  try {
    state.value = await (await fetch('/api/state')).json()
  } catch {}
  try {
    me.value = await (await fetch('/api/whoami')).json()
  } catch {}
  const wanted = new URLSearchParams(location.search).get('open')
  if (wanted) {
    history.replaceState(null, '', '/')
    openById(wanted)
  }
  initPush().catch(() => {})
  connect()
  ticker = setInterval(() => (now.value = Date.now()), 30000)
  window.addEventListener('keydown', onKey)
  document.addEventListener('visibilitychange', onVisible)
})

// O navegador desiste do EventSource quando o servidor responde com erro (ex.: 404 do proxy enquanto o Jarbas
// reinicia) e a tela congela no retrato velho. Então a gente reconecta sozinho, e de novo ao voltar para o app.
let retryTimer = null
function connect() {
  clearTimeout(retryTimer)
  source?.close()
  source = new EventSource('/api/events')
  source.onopen = () => (live.value = true)
  source.onerror = () => {
    live.value = false
    if (source.readyState === EventSource.CLOSED) retryTimer = setTimeout(connect, 3000)
  }
  source.onmessage = (e) => {
    live.value = true
    state.value = JSON.parse(e.data)
  }
}
function onVisible() {
  if (document.visibilityState === 'visible' && (!source || source.readyState === EventSource.CLOSED)) connect()
}

onBeforeUnmount(() => {
  source?.close()
  clearTimeout(retryTimer)
  clearInterval(ticker)
  clearInterval(secTicker)
  window.removeEventListener('keydown', onKey)
  document.removeEventListener('visibilitychange', onVisible)
})
</script>

<template>
  <header class="top">
    <a class="brand" href="/" @click.prevent="go('pending')">
      <svg width="32" height="32" viewBox="0 0 32 32" aria-hidden="true"><circle cx="16" cy="16" r="16" style="fill: var(--ink)" /><path d="M16 7c3 4.5 5 7.6 5 10.2a5 5 0 0 1-10 0C11 14.6 13 11.5 16 7z" style="fill: var(--paper)" /></svg>
      <span>jarbas</span>
    </a>
    <nav class="tabs" aria-label="Listas">
      <button type="button" class="tab" :class="{ on: tab === 'pending' }" @click="go('pending')">
        <span class="full">Precisa de você</span><span class="short">Para você</span> <span class="n">{{ pending.length }}</span>
      </button>
      <button type="button" class="tab" :class="{ on: tab === 'decided' }" @click="go('decided')">
        <span class="full">Jarbas decidiu</span><span class="short">Decidiu</span> <span class="n">{{ decided.length }}</span>
      </button>
      <button type="button" class="tab" :class="{ on: tab === 'sessions' }" @click="go('sessions')">
        Sessões <span class="n">{{ sessions.length }}</span>
      </button>
      <button type="button" class="tab" :class="{ on: tab === 'servers' }" @click="go('servers')">Servidores</button>
    </nav>
    <button type="button" class="scope-btn" :class="{ none: (modeSummary === 'nenhuma' && !newLevelLabel) || paused }" aria-haspopup="dialog" :title="paused ? '' : scopeTitle" @click="openScope">
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="8.5" /><circle cx="12" cy="12" r="4" /><circle cx="12" cy="12" r="0.6" fill="currentColor" /></svg>
      <template v-if="paused"><span class="mono">desligado</span></template><template v-else><span class="scope-word">Atua em</span><span class="mono">{{ modeSummary }}</span><span v-if="newLevelLabel" class="mono scope-new"><span class="scope-word">· novas entram em </span><span class="scope-plus">+</span>{{ newLevelLabel }}</span></template>
    </button>
    <button type="button" class="scope-btn set-btn" aria-label="Ajustes" @click="settingsOpen = true">
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M4 7h10M18 7h2M4 17h4M12 17h8" /><circle cx="16" cy="7" r="2" /><circle cx="10" cy="17" r="2" /></svg>
      <span class="scope-word">Ajustes</span>
    </button>
    <span class="mono live" :class="{ off: !live }">
      <i></i>{{ state?.host ?? '…' }} · {{ live ? 'ao vivo' : 'reconectando…' }}
    </span>
  </header>

  <ServersPage v-if="tab === 'servers'" :can-answer="me.canAnswer" :selected="serverOpen" :pedido="pedidoOpen"
                 @open="(n) => { serverOpen = n; pedidoOpen = null }" @pedido="(id) => { pedidoOpen = id; serverOpen = null }" />

  <main v-else class="main" :class="{ solo: tab !== 'pending' }">
    <section id="pending" class="pending view" :class="{ on: tab === 'pending' }" aria-labelledby="pend">
      <p class="mono date">
        {{ dateLine }}<template v-if="pushState === 'on'"> · avisos ativos · <button type="button" class="linkish" @click="testPush">testar</button></template>
      </p>
      <h1 id="pend">{{ headline[0] }}<br />{{ headline[1] }}</h1>
      <div v-if="scopeLine" class="strip mono" :title="scopeLine">
        <template v-if="paused"><span class="pill warn">Jarbas desligado</span></template>
        <template v-else>
          <span class="pill"><span class="d age" aria-hidden="true"></span>Age {{ levelCount.age }}</span>
          <span class="pill"><span class="d" aria-hidden="true"></span>Avisa {{ levelCount.avisa }}</span>
          <span class="pill"><span class="d off" aria-hidden="true"></span>Fora {{ levelCount.fora }}</span>
        </template>
        <button type="button" class="linkish" @click="openScope">Mudar</button>
        <span v-if="outWaiting" class="pill warn">{{ outWaiting }} {{ outWaiting === 1 ? 'espera' : 'esperam' }} fora do Jarbas</span>
        <button v-if="me.canAnswer && PUSH_PILL[pushState]" type="button" class="pill" :class="{ warn: pushState === 'denied' }" @click="pushPill">{{ PUSH_PILL[pushState] }}</button>
      </div>
      <button v-if="pending.length >= 2" type="button" class="im-go" @click="interactive = true">
        <span class="im-go-tx"><b>Responder em sequência</b><small class="mono">uma por vez, em tela cheia</small></span>
        <span class="im-go-n mono">{{ pending.length }}</span>
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M9 6l6 6-6 6" /></svg>
      </button>
      <p v-if="state?.quota?.weekly >= 80" class="push-row quota-row" role="status">Cota semanal em {{ state.quota.weekly }}%: o Jarbas segurou o que faz sozinho. Respostas e próximos passos ficam com você<template v-if="state.quota.weekly <= 95 && state.sessions?.some((x) => x.deperto)">, menos nas sessões acompanhadas de perto (param acima de 95%)</template>.</p>
      <p v-if="pushMsg" class="mono note" role="status">{{ pushMsg }}</p>

      <article v-for="p in pending" :key="p.sessionId" class="card" @click="cardClick($event, p)">
        <div class="meta">
          <span class="sq-name" aria-hidden="true"></span>
          <span class="mono name">{{ p.name }}</span>
          <span class="mono">· {{ ago(p.since) }}</span>
          <button v-if="p.others?.length" type="button" class="mono more" :aria-label="`Mais ${p.others.length} ${p.others.length === 1 ? 'pendência' : 'pendências'}`" @click="explain(p)">+{{ p.others.length }}<span class="more-word">&nbsp;{{ p.others.length === 1 ? 'pendência' : 'pendências' }}</span></button>
        </div>
        <h2 :id="`q-${p.sessionId}`">{{ p.question }}</h2>
        <p v-if="p.context && !choices(p)" class="ctx">{{ p.context }}</p>
        <fieldset v-if="choices(p) === 'radio'" class="choices" :disabled="!!blocked(p) || busy(p)">
          <legend class="mono">Escolha uma</legend>
          <label v-for="o in p.options" :key="o.label" class="choice" :class="{ on: cardPick(p) === o.label }">
            <input type="radio" :name="`c-${p.sessionId}`" :value="o.label" :checked="cardPick(p) === o.label" @change="setPick(p, o.label)" />
            <span class="t">{{ o.label }}<span v-if="o === primary(p)" class="mono rec-tag">Jarbas recomenda</span></span>
            <span v-if="o.effect" class="e">{{ o.effect }}</span>
          </label>
        </fieldset>
        <div v-else-if="choices(p) === 'select'" class="choice-select">
          <label class="mono" :for="`s-${p.sessionId}`">Escolha uma de {{ p.options.length }}</label>
          <select :id="`s-${p.sessionId}`" :value="cardPick(p)" :disabled="!!blocked(p) || busy(p)" @change="setPick(p, $event.target.value)">
            <option v-for="o in p.options" :key="o.label" :value="o.label">{{ o.label }}{{ o === primary(p) ? ' · Jarbas recomenda' : '' }}</option>
          </select>
          <p v-if="cardOpt(p)?.effect" class="e">{{ cardOpt(p).effect }}</p>
        </div>
        <a v-if="p.preview" class="preview" :href="p.preview.url" target="_blank" rel="noopener">
          <img v-if="p.preview.img" :src="p.preview.img" alt="Prévia do protótipo que a sessão publicou" loading="lazy" />
          <span v-else class="preview-wait mono">Gerando a prévia…</span>
          <span class="preview-link"><span>{{ previewLabel(p.preview)[0] }}</span><span class="mono">{{ previewLabel(p.preview)[1] }}</span><span aria-hidden="true">↗</span></span>
        </a>
        <p v-if="p.proposal && !choices(p)" class="prop-line"><span class="mono prop-tag" :class="{ mine: p.rule }">{{ p.rule ? `Instrução sua${p.rule.sombra ? ' · em sombra' : ''}` : 'Jarbas propõe' }}</span><span class="prop-text">{{ p.proposal }}</span></p>
        <div v-if="autoLeft(p) !== null" class="auto-bar" role="status">
          <span class="mono auto-sec">{{ autoLeft(p) }}s</span>
          <span v-if="p.rule">Vou mandar a sua instrução: <b>“{{ p.autoAnswer }}”</b>.</span>
          <span v-else>Vou responder <b>“{{ p.autoAnswer }}”</b>: decisão simples e reversível.</span>
          <button type="button" class="auto-cancel" :disabled="!me.canAnswer" @click="cancelAuto(p)">Cancelar</button>
        </div>
        <div v-if="p.login" class="login-box" role="status">
          <span v-if="!p.login.ready">Para eu entrar sozinho em <b>{{ p.login.host }}</b>, ligue a extensão do Jarbas no Chrome (pasta <code class="mono">jarbas/extension</code>).</span>
          <span v-else-if="p.login.via === 'env'">Vou entrar em <b>{{ p.login.host }}</b> com o login do <code class="mono">~/.jarbas/.env</code>, pela extensão do Jarbas, numa aba em segundo plano, e avisar a sessão.</span>
          <span v-else>Vou entrar em <b>{{ p.login.host }}</b> com a senha salva no Chrome, pela extensão do Jarbas, numa aba em segundo plano, e avisar a sessão. Para valer em todo worktree, ponha o login em <code class="mono">~/.jarbas/.env</code>.</span>
        </div>
        <p v-if="p.conflict" class="mono note warn">Na mesma pasta e branch ({{ p.conflict.branch }}) que {{ p.conflict.with.join(', ') }}.</p>
        <p v-if="p.stuck" class="mono note err">Travou: {{ p.autoHeld }}. Veja a sessão.</p>
        <p v-else-if="p.autoHeld && p.auto" class="mono note">Não vou mandar sozinho: {{ p.autoHeld }}.</p>
        <div class="actions">
          <button v-if="SEND_LABEL[p.source]" type="button" class="btn rec" :disabled="!!blocked(p) || busy(p)" :title="blocked(p)" @click="reply(p, { text: p.proposal })">{{ p.yours ? 'Mandar essa resposta' : SEND_LABEL[p.source] }}</button>
          <button v-if="p.source === 'fechamento'" type="button" class="btn alt" :disabled="!me.canAnswer" @click="hideClose(p)">Dispensar</button>
          <button v-if="choices(p)" type="button" class="btn rec" :disabled="!!blocked(p) || busy(p)" :title="blocked(p)" @click="reply(p, { label: cardPick(p) })">Mandar<span class="send-what">: {{ cardPick(p) }}</span></button>
          <button type="button" class="link-btn" @click="explain(p)">Entender</button>
        </div>
        <p v-if="sending === qkey(p)" class="mono note">Enviando para a sessão…</p>
        <p v-else-if="feedback[qkey(p)]" class="mono note" :class="feedback[qkey(p)].ok ? 'ok' : 'err'" role="status">{{ feedback[qkey(p)].text }}</p>
        <p v-else-if="blocked(p) && p.source !== 'login'" class="mono note">Responda no terminal. {{ blocked(p) }}</p>
      </article>
    </section>

    <aside class="side">
      <section id="decided" class="view" :class="{ on: tab === 'decided' }" style="flex-direction: column" aria-labelledby="dec">
        <div class="list-head">
          <h2 id="dec">Jarbas decidiu</h2>
          <span class="mono n">{{ decided.length }} hoje<template v-if="shadowOnly">, em sombra</template></span>
          <span v-if="decided.filter(differ).length" class="mono dchip">{{ decided.filter(differ).length }} {{ decided.filter(differ).length === 1 ? 'diferente' : 'diferentes' }} de você</span>
        </div>
        <ul v-if="decided.length" class="log">
          <li v-for="d in decided" :key="decKey(d)" :class="{ open: decOpen === decKey(d) }">
            <button type="button" class="log-row" :aria-expanded="decOpen === decKey(d)" @click="decOpen = decOpen === decKey(d) ? '' : decKey(d)">
              <span class="mono log-at">{{ clock(d.at) }}</span>
              <span class="mono log-g" :class="{ bad: decBad(d) && d.mode !== 'sombra', sh: d.mode === 'sombra' }" aria-hidden="true">{{ decGlyph(d) }}</span>
              <span class="log-tx"><span class="mono log-s">{{ d.session }}</span><span class="log-x" :class="{ err: decBad(d) }">{{ decShort(d) }}</span></span>
            </button>
            <div v-if="decOpen === decKey(d)" class="why mono">
              <span v-if="d.ask"><b>pedido</b> {{ d.ask }}</span>
              <span v-if="d.rule"><b>regra</b> {{ d.rule }}</span>
              <span v-if="d.mode === 'sombra' && verdictText(d)"><b>você</b> {{ verdictText(d) }}</span>
            </div>
          </li>
        </ul>
        <p v-if="decided.length" class="mono log-key">✓ fez · ↻ retomou · ◌ sombra · ✕ falhou</p>
        <p v-if="!decided.length" class="empty">Nada decidido hoje.<template v-if="!retryOn"> Por enquanto o Jarbas só observa.</template></p>
      </section>

      <section id="sessions" class="view" :class="{ on: tab === 'sessions' }" style="flex-direction: column" aria-labelledby="ses">
        <div class="list-head">
          <h2 id="ses">Sessões</h2>
          <span class="mono">{{ sessionsSummary }}</span>
        </div>
        <template v-for="g in sessionGroups" :key="g.key">
          <h3 class="sg-h" :class="g.key">{{ g.label }} <span class="mono">{{ g.items.length }}</span></h3>
          <div class="sg-list" :class="{ out: g.key === 'fora' }">
            <div v-for="s in g.items" :key="s.sessionId" class="sg-row" @click="rowClick($event, s)">
              <StateDot :state="s.state" :api-wait="s.apiWait" />
              <div class="sg-body">
                <div class="sg-top">
                  <button type="button" class="name-btn sg-name" :aria-label="`Abrir a sessão ${s.name}`">{{ s.name }}</button>
                  <span v-if="projectOf(s)" class="mono sg-proj" :title="tilde(s.cwd)"><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" aria-hidden="true"><path d="M3 7h6l2 2h10v10H3z" /></svg>{{ projectOf(s) }}</span>
                  <span v-if="showNow(s)" class="mono sg-tag">{{ ago(s.startedAt || s.since) }}</span>
                  <span v-if="s.conflict" class="mono sg-tag warn" :title="`Mesma pasta e branch (${s.conflict.branch}) que ${s.conflict.with.join(', ')}`">mesma branch</span>
                  <span v-if="s.circles" class="mono sg-tag warn" :title="`${s.circles.what}: ${s.circles.error}`">em círculos</span>
                  <span v-if="s.ctx" class="mono sg-tag" title="Contexto da sessão">ctx {{ s.ctx.pct }}%</span>
                  <span v-if="s.deperto" class="mono sg-tag perto" :title="`Acompanhando de perto: faltam ${s.deperto.restanteMin} min`">de perto</span>
                </div>
                <p v-if="s.apiWait" class="sg-line warn">Esperando a API · tenta de novo em {{ s.apiWait }}</p>
                <p v-else-if="s.line" class="sg-line">{{ s.line }}</p>
                <p v-if="showNow(s)" class="mono sg-meta"><template v-if="nowOf(s, ago).act">{{ nowOf(s, ago).act }}<br></template>{{ [nowOf(s, ago).left, nowOf(s, ago).you].filter(Boolean).join(' · ') }}</p>
              </div>
              <span class="mono sg-lvl" :class="lvl(s)">{{ LEVEL_LABEL[lvl(s)] }}</span>
            </div>
          </div>
        </template>
      </section>
    </aside>
  </main>

  <Transition name="drawer">
    <div v-if="scopeOpen" class="drawer-wrap">
      <div class="scrim" aria-hidden="true" @click="scopeOpen = false"></div>
      <aside class="drawer scope" role="dialog" aria-modal="true" aria-labelledby="sc-t">
        <span class="grabber" aria-hidden="true"></span>
        <div class="drawer-top">
          <h2 id="sc-t" class="scope-title">Quanto o Jarbas faz</h2>
          <button ref="scopeClose" type="button" class="close" aria-label="Fechar" @click="scopeOpen = false">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" style="stroke: var(--ink)" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18" /></svg>
          </button>
        </div>
        <div class="drawer-body scope-body">
          <dl class="legend">
            <dt>Fora</dt><dd>Não lê nem avisa.</dd>
            <dt>Avisa</dt><dd>Cards e avisos; anota o que faria (sombra). Você decide.</dd>
            <dt class="age">Age</dt><dd>Responde e segue sozinho no simples. Commit, push, deploy e apagar continuam com você.</dd>
          </dl>
          <p v-if="!me.canAnswer" class="mono note">Só o dono desta máquina muda essas escolhas.</p>

          <label class="pick-row master" :class="{ off: paused }">
            <span class="ses-text">
              <span class="auto-title">{{ paused ? 'Jarbas desligado' : 'Jarbas ligado' }}</span>
              <span class="mono path wrap">{{ paused ? 'Não lê, não avisa e não digita em nenhuma sessão. As escolhas abaixo ficam guardadas.' : 'Desligue para parar tudo na hora: leitura, avisos, sombra e o que ele digita.' }}</span>
            </span>
            <input type="checkbox" role="switch" :checked="!paused" :disabled="!me.canAnswer" @change="setPaused" />
            <span class="tgl" aria-hidden="true"></span>
          </label>

          <section class="block" :class="{ dim: paused }" aria-labelledby="sc-s">
            <div class="ign-head"><h3 id="sc-s" class="eyebrow">Sessões abertas agora</h3><span class="mono">{{ sessionsSummary }}</span></div>
            <div>
              <div v-for="s in sessions" :key="s.sessionId" class="lvl-row" :class="{ ignored: lvl(s) === 'ignorada' }">
                <div class="lvl-head">
                  <StateDot :state="s.state" :api-wait="s.apiWait" />
                  <span class="name" :title="tilde(s.cwd)">{{ s.name }}</span>
                  <span v-if="lvl(s) === 'ignorada'" class="mono ign">pasta ignorada</span>
                  <span v-else class="seg" role="group" :aria-label="`Nível em ${s.name}`">
                    <button v-for="[k, label] in LEVELS" :key="k" type="button" :class="{ on: lvl(s) === k, age: k === 'age' }" :aria-pressed="lvl(s) === k" :disabled="!me.canAnswer || paused" @click="setLevel(s, k)">{{ label }}</button>
                  </span>
                </div>
                <div v-if="lvl(s) !== 'ignorada'" class="lvl-meta mono">
                  <template v-if="lvl(s) === 'fora'">Não lê nem avisa</template>
                  <template v-else-if="lvl(s) === 'age'"><span>{{ s.levelAt ? `Age desde ${clock(s.levelAt)}` : 'Age (sessão nova)' }} · {{ actsToday(s) === 1 ? '1 ação' : `${actsToday(s)} ações` }} hoje · <button type="button" class="linkish" @click="seeActs">ver</button></span></template>
                  <template v-else>
                    <span v-if="s.shadow?.total" class="meter" aria-hidden="true"><i v-for="(v, i) in meter(s.shadow)" :key="i" :class="{ ok: v === true, no: v === false }"></i></span>
                    <span class="trust" :title="s.shadow?.miss ? `Última diferente: ${s.shadow.miss}` : null">{{ trustText(s) }}</span>
                    <button v-if="canPromote(s)" type="button" class="more up" :disabled="!me.canAnswer || paused" @click="setLevel(s, 'age')">Deixar agir</button>
                  </template>
                </div>
              </div>
            </div>
          </section>

          <section class="block" :class="{ dim: paused }" aria-labelledby="sc-new">
            <div class="new-head">
              <h3 id="sc-new" class="eyebrow">Sessão nova entra em</h3>
              <span class="seg" role="group" aria-label="Nível de sessão nova">
                <button v-for="[k, label] in LEVELS" :key="k" type="button" :class="{ on: defaultLevel === k, age: k === 'age' }" :aria-pressed="defaultLevel === k" :disabled="!me.canAnswer || paused" @click="setDefault(k)">{{ label }}</button>
              </span>
            </div>
            <label class="pick-row">
              <span class="ses-text">
                <span class="auto-title">Retomar depois de erro de conexão</span>
                <span class="mono path wrap">Vale em Avisa e Age. Quando a resposta do Claude cai no meio, digita “continua” na sessão. Até 3 vezes em 30 min; depois avisa você. Limite de uso e login ficam com você.</span>
              </span>
              <input type="checkbox" role="switch" :checked="retryOn" :disabled="!me.canAnswer" @change="setRetry" />
              <span class="tgl" aria-hidden="true"></span>
            </label>
          </section>

          <section class="block" :class="{ dim: paused }" aria-labelledby="ign">
            <div class="ign-head"><h3 id="ign" class="eyebrow">Pastas ignoradas</h3><span class="mono">vencem qualquer nível</span></div>
            <div v-for="g in scopeInfo.ignored" :key="g.path" class="ign-row">
              <span class="mono">{{ g.label }}</span>
              <button type="button" class="x" :aria-label="`Parar de ignorar ${g.label}`" :disabled="!me.canAnswer" @click="removeIgnore(g.path)">×</button>
            </div>
            <p v-if="!scopeInfo.ignored.length" class="mono">Nenhuma.</p>
            <form class="ign-add" @submit.prevent="addIgnore">
              <input v-model="ignorePath" type="text" list="cwds" placeholder="~/caminho/da/pasta" aria-label="Pasta para ignorar" autocapitalize="off" autocorrect="off" spellcheck="false" :disabled="!me.canAnswer" />
              <datalist id="cwds"><option v-for="c in cwds" :key="c" :value="c" /></datalist>
              <button type="submit" class="btn alt" :disabled="!me.canAnswer || !ignorePath.trim()">Ignorar</button>
            </form>
          </section>
          <p v-if="scopeMsg" class="mono note err" role="status">{{ scopeMsg }}</p>
        </div>
      </aside>
    </div>
  </Transition>

  <Transition name="drawer">
    <div v-if="current" class="drawer-wrap">
      <div class="scrim" aria-hidden="true" @click="closeExplain"></div>
      <aside class="drawer" role="dialog" aria-modal="true" aria-labelledby="ent-q">
        <span class="grabber" aria-hidden="true"></span>
        <div class="drawer-top">
          <span class="tag">{{ current.name }}</span>
          <span class="mono">{{ ago(current.since) }}<template v-if="current.why"> · {{ current.why }}</template></span>
          <button type="button" class="btn text sm see-ses" @click="showSession(current.sessionId)">Ver sessão</button>
          <button type="button" class="close reeval-top" aria-label="Reavaliar esta sessão" title="Reavaliar" :disabled="!me.canAnswer || reevalBusy[current.sessionId]" @click="reevaluate(current)"><span v-if="reevalBusy[current.sessionId]" class="rl-spin" aria-hidden="true"></span><svg v-else width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 11a8 8 0 1 0-2.3 5.7" /><path d="M20 4v7h-7" /></svg></button>
          <button ref="closeBtn" type="button" class="close" aria-label="Fechar" @click="closeExplain">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" style="stroke: var(--ink)" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18" /></svg>
          </button>
        </div>

        <div class="drawer-body">
          <p v-if="reevalMsg[current.sessionId]" class="mono note" role="status">{{ reevalMsg[current.sessionId] }}</p>
          <h2 id="ent-q">{{ current.question }}</h2>
          <p v-if="current.context" class="ctx">{{ current.context }}</p>
          <a v-if="current.preview" class="preview" :href="current.preview.url" target="_blank" rel="noopener">
            <img v-if="current.preview.img" :src="current.preview.img" alt="Prévia do protótipo que a sessão publicou" loading="lazy" />
            <span v-else class="preview-wait mono">Gerando a prévia…</span>
            <span class="preview-link"><span>{{ previewLabel(current.preview)[0] }}</span><span class="mono">{{ previewLabel(current.preview)[1] }}</span><span aria-hidden="true">↗</span></span>
          </a>

          <section v-if="current.proposal && (current.source === 'texto' || SEND_LABEL[current.source])" class="prop-box" aria-labelledby="ent-prop">
            <h3 id="ent-prop" class="mono prop-tag">{{ current.rule ? 'Instrução sua' : 'Jarbas propõe' }} <span>{{ current.rule ? `quando ${current.rule.quando}${current.rule.sombra ? ' · em sombra' : ''}` : 'pensando no objetivo, não só na pergunta' }}</span></h3>
            <p class="prop-full">“{{ current.proposal }}”</p>
            <div class="prop-actions">
              <button type="button" class="btn rec" :disabled="!!blocked(current) || busy(current)" :title="blocked(current)" @click="reply(current, { text: current.proposal })">Mandar essa resposta</button>
              <button type="button" class="btn text" :disabled="!!blocked(current) || busy(current)" @click="editProposal(current)">Editar antes</button>
            </div>
          </section>

          <section v-else-if="current.jarbas?.choice" class="rec-box" aria-labelledby="ent-rec">
            <div class="rec-head">
              <svg width="22" height="22" viewBox="0 0 32 32" aria-hidden="true"><circle cx="16" cy="16" r="16" style="fill: var(--paper)" /><path d="M16 7c3 4.5 5 7.6 5 10.2a5 5 0 0 1-10 0C11 14.6 13 11.5 16 7z" style="fill: var(--ink)" /></svg>
              <h3 id="ent-rec" class="eyebrow">Jarbas recomenda</h3>
              <span v-if="agreement(current)" class="mono agree">{{ agreement(current) }}</span>
            </div>
            <p class="rec-choice">{{ current.jarbas.choice }}</p>
            <p v-if="current.jarbas.why" class="rec-why">{{ current.jarbas.why }}</p>
          </section>

          <GoalPanel :item="current" :can-answer="me.canAnswer" />

          <section v-if="current.done || current.request" class="block" aria-labelledby="ent-feito">
            <h3 id="ent-feito" class="eyebrow">O que foi feito</h3>
            <p v-if="current.done" class="done">{{ current.done }}</p>
            <p v-if="current.request" class="mono">Seu pedido: “{{ current.request }}”</p>
          </section>

          <section v-if="current.options.length" class="block" aria-labelledby="ent-op">
            <h3 id="ent-op" class="eyebrow">O que cada resposta faz</h3>
            <div role="radiogroup" aria-labelledby="ent-op" class="opts">
              <button v-for="o in current.options" :key="o.label" type="button" role="radio" class="opt"
                      :class="{ pick: o.label === selected(current)?.label }" :aria-checked="o.label === selected(current)?.label"
                      @click="chosen = o.label">
                <span class="opt-head">
                  <span class="radio" aria-hidden="true"></span>
                  <strong>{{ o.label }}</strong>
                  <span v-if="o.label === current.jarbas?.choice" class="chip jarbas">Jarbas</span>
                  <span v-if="o.recommended" class="chip claude">Claude</span>
                </span>
                <span v-if="o.effect" class="opt-effect">{{ o.effect }}</span>
              </button>
            </div>
          </section>

          <section v-if="current.others?.length" class="block" aria-labelledby="ent-outras">
            <h3 id="ent-outras" class="eyebrow">Também depende de você</h3>
            <ul class="others"><li v-for="o in current.others" :key="o">{{ o }}</li></ul>
          </section>

          <p v-if="!current.done && !current.jarbas?.choice" class="mono">O Jarbas ainda está lendo esta sessão.</p>
        </div>

        <div class="drawer-foot">
          <p v-if="sending === qkey(current)" class="mono note">Enviando para a sessão…</p>
          <p v-else-if="feedback[qkey(current)]" class="mono note" :class="feedback[qkey(current)].ok ? 'ok' : 'err'" role="status">{{ feedback[qkey(current)].text }}</p>
          <p v-else-if="blocked(current)" class="mono note">Responda no terminal. {{ blocked(current) }}</p>
          <form v-if="other" class="other" @submit.prevent="sendOther(current)">
            <input v-model="otherText" type="text" maxlength="2000" placeholder="Sua resposta para a sessão" aria-label="Outra resposta" autofocus />
            <button type="submit" class="btn alt" :disabled="!otherText.trim() || busy(current)">Enviar</button>
            <button type="button" class="btn text" @click="other = false">Cancelar</button>
          </form>
          <template v-else>
            <button v-if="selected(current)" type="button" class="btn rec grow" :disabled="!!blocked(current) || busy(current)" :title="blocked(current)" @click="reply(current, { label: selected(current).label })">{{ selected(current).label }}</button>
            <button v-if="current.source === 'texto'" type="button" class="btn text" :disabled="!!blocked(current) || busy(current)" @click="other = true">Outra resposta…</button>
          </template>
        </div>
      </aside>
    </div>
  </Transition>

  <SessionPage v-if="openSession" :session="openSession" :pending="pending.find((p) => p.sessionId === openSession.sessionId) ?? null"
               :decided="decided.filter((d) => d.sessionId === openSession.sessionId)" :can-answer="me.canAnswer" :ago="ago"
               :regras="state?.regras ?? []" :sessions="sessions"
               @close="sessionOpen = null" @explain="(p) => { sessionOpen = null; explain(p) }" />

  <SettingsPage v-if="settingsOpen" :ajustes="state?.ajustes ?? null" :quota="state?.quota ?? null" :can-answer="me.canAnswer"
                :ignored="scopeInfo.ignored" :paused="paused" :set-paused="setPaused" :default-level="defaultLevel" :set-default="setDefault"
                :retry-on="retryOn" :set-retry="setRetry" :push-state="pushState" :enable-push="enablePush" :test-push="testPush"
                :regras="state?.regras ?? []" :sessions="sessions" :learn="state?.aprender ?? null"
                @close="settingsOpen = false" @scope="() => { settingsOpen = false; openScope() }" />

  <InteractiveMode v-if="interactive" :pending="pending" :can-answer="me.canAnswer" :ago="ago" :blocked="blocked" :reply="reply"
                   :auto-left="autoLeft" :cancel-auto="cancelAuto" :hide-close="hideClose" :send-label="SEND_LABEL"
                   @close="interactive = false" @open-session="(id) => { interactive = false; showSession(id) }" />

  <button v-if="tab !== 'decided' && tab !== 'servers'" type="button" class="dock" @click="go('decided')">
    <span class="dock-tx">
      <span class="dock-l1"><span class="sq-name" aria-hidden="true"></span>Jarbas {{ shadowOnly ? 'teria respondido' : 'decidiu' }} {{ decided.length }} hoje</span>
      <small v-if="decided[0]">{{ clock(decided[0].at) }} · <b>{{ decided[0].session }}</b> {{ decided[0].mode === 'sombra' ? `→ “${decided[0].answer}”` : decText(decided[0]) }}</small>
      <small v-else>{{ retryOn ? 'nada hoje' : 'por enquanto ele só observa' }}</small>
    </span>
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" style="stroke: var(--paper)" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 6l6 6-6 6" /></svg>
  </button>
</template>

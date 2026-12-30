<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import AskJarbas from './AskJarbas.vue'
import BotsPage from './BotsPage.vue'
import Feito from './Feito.vue'
import Fila from './Fila.vue'
import MissaoPage from './MissaoPage.vue'
import MissoesBotao from './MissoesBotao.vue'
import { abertas, cartoes } from './missoes.js'
import Visita from './Visita.vue'
import { olhou } from './visita.js'
import BotPronto from './BotPronto.vue'
import SessionPage from './SessionPage.vue'
import SettingsPage from './SettingsPage.vue'
import ServersPage from './ServersPage.vue'
import StateDot from './StateDot.vue'
import TemaBotao from './TemaBotao.vue'
import { avisa, envia, falhou, motivo, post, recemTrocado } from './api.js'
import { nowOf } from './status.js'
import { locale, setIdioma, t, tn } from './i18n.js'

const state = ref(null)
const botsMudaram = recemTrocado(() => [...(state.value?.voltaram ?? []), ...(state.value?.prontos ?? [])].map((b) => b.id).join('|')) // um cartão saiu: o de baixo sobe para onde estava o dedo
const live = ref(false)
const tab = ref('pending')
const now = ref(Date.now())
let source, ticker

const me = ref({ canAnswer: false })
const sending = ref(null) // pergunta enviando agora
const pushState = ref('unsupported') // on | off | denied | install | unsupported
const pushMsg = ref('')
const appHeaders = { 'Content-Type': 'application/json', 'X-Jarbas': '1' }
const b64ToBytes = (b64) => Uint8Array.from(atob((b64 + '='.repeat((4 - (b64.length % 4)) % 4)).replace(/-/g, '+').replace(/_/g, '/')), (c) => c.charCodeAt(0))
const device = () => (/iPhone|iPad/.test(navigator.userAgent) ? 'iPhone' : /Mac/.test(navigator.userAgent) ? 'Mac' : 'outro') + ' · ' + location.host

async function saveSubscription(sub) {
  const r = await fetch('/api/push/subscribe', { method: 'POST', headers: appHeaders, body: JSON.stringify({ subscription: sub.toJSON(), device: device() }) })
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || t('Could not register this device.'))
}
async function initPush() {
  if (!('serviceWorker' in navigator)) return
  const reg = await navigator.serviceWorker.register('/sw.js')
  navigator.serviceWorker.addEventListener('message', (e) => { if (e.data?.open) focusOn(e.data.open); else if (e.data?.hash) { location.hash = e.data.hash; fromHash() } })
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
    pushMsg.value = t('Notifications are on for this device.')
  } catch (err) {
    pushMsg.value = err.message || t('Could not turn on notifications.')
  }
}
async function testPush() {
  pushMsg.value = t('Sending a test notification…')
  try {
    const r = await (await fetch('/api/push/test', { method: 'POST', headers: appHeaders, body: '{}' })).json()
    pushMsg.value = r.ok ? t('Test notification sent.') : t('The push service refused: {status}', { status: (r.results || []).map((x) => x.status).join(', ') })
  } catch {
    pushMsg.value = t('No connection to Jarbas.')
  }
}

const qkey = (p) => p.sessionId + '|' + p.since // uma pergunta: a sessão e o marco dela

// por que não dá para responder pelo app; '' quando dá
function blocked(p) {
  if (!me.value.canAnswer) return t('Only the owner of this machine can answer from the app.')
  if (!p.answerable) return p.source === 'permissao' ? t('Permissions only in the terminal.') : t('This dialog can only be answered in the terminal.')
  if (!p.canSend) return t('Answering from the app is not allowed for this session.')
  return ''
}

async function reply(p, body) {
  const k = qkey(p)
  if (blocked(p) || sending.value === k) return
  sending.value = k
  let res
  try {
    await envia('/api/answer', { sessionId: p.sessionId, since: p.since, ...body }, { keepalive: true }) // a fila manda ao fechar a página, no meio dos 5 s do Desfazer
    res = { ok: true, text: t('Sent. The session moved on.') }
  } catch (e) {
    res = { ok: false, text: e.message }
  }
  sending.value = null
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
const openSession = computed(() => sessions.value.find((s) => s.sessionId === sessionOpen.value) ?? null)
const sessionTeclado = ref(false) // a sessão abre já no modo teclado (permissão sem leitura, ou que você quer responder lá)
function showSession(id, teclado = false) {
  scopeOpen.value = false
  sessionTeclado.value = teclado
  sessionOpen.value = id
}
watch(sessionOpen, (id) => { if (!id) sessionTeclado.value = false })
const showNow = (s) => where(s) === 'atua' && s.state === 'trabalhando' && !s.apiWait
function rowClick(e, s) {
  if (e.target.closest('button:not(.name-btn), a, input')) return
  if (missaoDe(s)) return openMissao(missaoDe(s).id)
  showSession(s.sessionId)
}
// os dois jogam o erro para a fila mostrar junto da pendência
// assumiu: você começou a responder (não quer dizer que o Jarbas errou)
async function cancelAuto(p, assumiu = false) {
  await post('/api/auto', { sessionId: p.sessionId, since: p.since, cancel: true, assumiu })
  p.autoAt = null
}
// cards que o Jarbas abre sozinho (sessão parada sem pergunta): o botão manda a proposta
const SEND_LABEL = computed(() => ({ regra: t('Send the rule'), proximo: t('Send the next step'), circulo: t('Ask for another approach'), contexto: t('Compact now'), fechamento: t('Check and close') }))
const hideClose = (p) => post('/api/goal', { sessionId: p.sessionId, hideClose: p.goal?.text || '' })

// quanto o Jarbas faz: nível por sessão (Observa, Age; fora = ignorada só esta sessão), nível de sessão nova e pastas ignoradas
const levelWant = ref({}) // sessionId -> nível enquanto o servidor não confirma
const defaultWant = ref(null)
const scopeMsg = ref('')
const ignorePath = ref('')
const scopeInfo = computed(() => state.value?.scope ?? { default: 'fora', ignored: [], home: '' })
const defaultLevel = computed(() => defaultWant.value ?? scopeInfo.value.default)
const lvl = (s) => (s.scope === 'ignorada' ? 'ignorada' : levelWant.value[s.sessionId] ?? s.level ?? (s.scope === 'atua' ? 'avisa' : 'fora'))
// o efeito vem do servidor (desligado = fora); só a escolha ainda não confirmada é deduzida aqui
const where = (s) => (s.scope !== 'ignorada' && levelWant.value[s.sessionId] ? (levelWant.value[s.sessionId] === 'fora' ? 'fora' : 'atua') : s.scope)
const LEVELS = computed(() => [['avisa', t('Watch')], ['age', t('Act')]])
// acerto da sombra: igual ao que você fez, nas últimas vezes
const TRUST_MIN = 5
const meter = (sh) => [...(sh?.last ?? []), ...Array(Math.max(0, TRUST_MIN - (sh?.last?.length ?? 0))).fill(null)]
const canPromote = (s) => lvl(s) === 'avisa' && s.shadow?.total >= TRUST_MIN && s.shadow.same / s.shadow.total >= 0.9
const actsBySession = computed(() => decided.value.reduce((m, d) => (d.mode === 'auto' ? m.set(d.session, (m.get(d.session) ?? 0) + 1) : m), new Map()))
const actsToday = (s) => actsBySession.value.get(s.name) ?? 0
function trustText(s) {
  const sh = s.shadow
  if (!sh?.total) return t('Shadow has no cases yet')
  if (sh.total < TRUST_MIN) return t('{same} of {total} · too few to measure yet', sh)
  if (canPromote(s)) return t('{same} of {total} match', sh) // ao lado do “Deixar agir”: cabe no celular
  return t('{same} of {total} match you', sh) + (sh.miss && sh.same < sh.total ? ' · ' + t('missed on “{miss}”', sh) : '')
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
    if (!r.ok) throw new Error(motivo(data) || t('Could not change that.'))
    if (state.value) state.value = { ...state.value, scope: data.scope }
    return true
  } catch (err) {
    scopeMsg.value = err.message || t('No connection to Jarbas.')
    avisa(scopeMsg.value)
    return false
  }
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
// Reavaliar direto da lista: relê a parada atual no modo de agora
const rereading = ref({})
const rowNote = ref({}) // o que o Jarbas disse ao reavaliar (por que retomou ou não)
async function reevalRow(s) {
  const id = s.sessionId
  rereading.value = { ...rereading.value, [id]: true }
  rowNote.value = { ...rowNote.value, [id]: null }
  try {
    const r = await post('/api/reevaluate', { sessionId: id }, { retry: true })
    rowNote.value = { ...rowNote.value, [id]: r.note ? { text: r.note } : null }
  } catch (e) { rowNote.value = { ...rowNote.value, [id]: { text: e.message, err: true } } }
  rereading.value = { ...rereading.value, [id]: false }
}
// Feito fala por sessionId
const levelOf = (sid) => { const s = sessions.value.find((x) => x.sessionId === sid); return s ? lvl(s) : '' }
const setLevelOf = (sid, l) => { const s = sessions.value.find((x) => x.sessionId === sid); if (s) setLevel(s, l) }
async function addIgnore() {
  const path = ignorePath.value.trim()
  if (path && (await postScope({ ignore: path, on: true })) && ignorePath.value.trim() === path) ignorePath.value = ''
}
const removeIgnore = (path) => postScope({ ignore: path, on: false })
const scopeOpen = ref(false)
const scopeClose = ref(null)
async function openScope() {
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
const limiteCota = computed(() => state.value?.ajustes?.cota ?? 80) // o de Ajustes: abaixo dele o Jarbas não segura nada
const decided = computed(() => state.value?.decided ?? [])
const sessions = computed(() => state.value?.sessions ?? [])
// Sessões em grupos pelo estado; as que estão fora do Jarbas vão para o fim, apagadas
const SES_GROUPS = computed(() => [['espera', t('Waiting for you')], ['trabalhando', t('Working')], ['parada', t('Stopped')], ['fora', t('Outside Jarbas')]])
const LEVEL_LABEL = computed(() => ({ age: t('Act'), avisa: t('Watch'), fora: t('Ignored'), ignorada: t('ignored folder') }))
const groupOf = (s) => (where(s) !== 'atua' && !missaoDe(s) ? 'fora' : ['espera', 'trabalhando'].includes(s.state) ? s.state : 'parada')
const sessionGroups = computed(() => SES_GROUPS.value.map(([key, label]) => ({ key, label, items: sessions.value.filter((s) => groupOf(s) === key) })).filter((g) => g.items.length))
// Onde a sessão está: só o ícone da pasta e a branch; a pasta abre com o mouse na linha (ou toque no ícone)
const dirName = (s) => (s.cwd || '').split('/').filter(Boolean).pop() || ''
const MAIN_BRANCHES = ['dev', 'main', 'master']
const dirOpen = ref({})

const sessionsSummary = computed(() => {
  const count = (w) => sessions.value.filter((s) => where(s) === w).length
  const parts = [t('{n} with Jarbas', { n: count('atua') }), tn(count('fora') + count('ignorada'), '{n} ignored', '{n} ignored sessions')]
  return parts.filter((_, i) => [count('atua'), count('fora') + count('ignorada')][i]).join(' · ')
})
const PUSH_PILL = computed(() => ({ off: t('turn on notifications'), install: t('notifications: open from the Home Screen') }))  // bloqueado: só em Ajustes, aqui não há o que fazer

const clock = (iso) => (iso ? new Date(iso) : new Date()).toLocaleTimeString(locale(), { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })

function ago(iso) {
  if (!iso) return ''
  const min = Math.max(0, Math.round((now.value - new Date(iso)) / 60000))
  if (min < 1) return t('now')
  if (min < 60) return t('{n} min ago', { n: min })
  if (min < 1440) return t('{n} h ago', { n: Math.round(min / 60) })
  return t('{n} d ago', { n: Math.round(min / 1440) })
}

// abre a pendência dessa sessão na fila (push, ?open=, tela da sessão)
const focus = ref(null)
function focusOn(id) {
  sessionOpen.value = null
  scopeOpen.value = false
  tab.value = 'pending'
  focus.value = { id, n: (focus.value?.n ?? 0) + 1 }
}
function onKey(e) {
  if (e.key !== 'Escape' || e.defaultPrevented || askOpen.value) return // já serviu para outra coisa (o terminal, um menu aberto), ou é do diálogo do Ask Jarbas
  if (moreOpen.value) moreOpen.value = false
  else if (e.target.matches?.('textarea, input:not([type=checkbox], [type=radio], [type=range])')) e.target.blur() // escrevendo: o primeiro Esc só sai do campo, o texto fica
  else if (settingsOpen.value) settingsOpen.value = false
  else if (scopeOpen.value) scopeOpen.value = false
  else if (sessionOpen.value) sessionOpen.value = null
}
// painel aberto por cima: a página de trás não rola
watch([scopeOpen, openSession], ([sc, so]) => { document.body.style.overflow = sc || so ? 'hidden' : '' })

// Para você · Feito · Sessões: cada aba é uma tela (no Mac e no celular); Servidores abre por Ajustes
function go(name) {
  moreOpen.value = false
  sessionOpen.value = null // a que fechou no terminal some da tela, mas seguia aberta aqui
  if (name === 'bots') botOpen.value = null
  if (name === 'missao') missaoOpen.value = null
  tab.value = name
  window.scrollTo({ top: 0 })
}

// a aba e a sessão aberta vão para o endereço (#/decidiu, #/sessoes, #/sessao/<id>): o refresh e o voltar respeitam
const HASH = { pending: '', decided: 'decidiu', sessions: 'sessoes', bots: 'bots', servers: 'servidores', missao: 'missao' }
// Modo Autônomo: a missão aberta (#/missao/<id>); fora da tela dela, a que está em curso vira o botão de carregamento
const missoes = computed(() => state.value?.missoes ?? [])
const missaoOpen = ref(null)
const missaoProjeto = ref('')
const missaoVista = ref(localStorage.getItem('jarbas.missaoVista') || '') // a pronta que você já abriu não chama mais
const missoesAbertas = computed(() => abertas(missoes.value)) // a primeira é a que precisa de você
const missaoAtiva = computed(() => missoesAbertas.value[0] ?? missoes.value.find((m) => m.estado === 'pronta' && !m.push && m.id !== missaoVista.value) ?? null)
const missaoStatus = computed(() => {
  const m = missaoAtiva.value
  return { pensando: t('thinking'), iniciando: t('starting'), trabalhando: m.fecho?.passo ? t('wrapping up') : t('step {n} of {total}', { n: Math.min(m.etapa || 1, m.plano?.etapas.length || 1), total: m.plano?.etapas.length || 1 }), pausada: t('paused'), aguarda: t('queued'), pronta: t('ready') }[m.estado] ?? t('needs you')
})
const missaoDe = (s) => missoes.value.find((m) => m.sessionId === s.sessionId && m.estado !== 'cancelada' && !(m.assumida && m.estado === 'pronta')) ?? null
// Para você: as pendências do servidor e os cartões de missão, montados aqui, na mesma fila
const permissoes = computed(() => state.value?.permissoes ?? {})
const paraVoce = computed(() => {
  const servidor = pending.value.map((p) => (p.source === 'permissao' && permissoes.value[p.sessionId] ? { ...p, permissao: permissoes.value[p.sessionId] } : p))
  const minhas = cartoes(missoes.value, permissoes.value, new Set(pending.value.map((p) => p.sessionId)))
  return [...servidor, ...minhas].sort((a, b) => (Date.parse(a.since) || 0) - (Date.parse(b.since) || 0))
})
const todasNaFila = computed(() => { // em Para você, missão que já tem cartão não precisa também do botão laranja
  const na = new Set(paraVoce.value.flatMap((p) => p.mission?.id ?? []))
  return na.has(missaoAtiva.value?.id) && missoesAbertas.value.every((m) => na.has(m.id))
})
watch(() => paraVoce.value.length, (n) => { document.title = n ? `(${n}) jarbas` : 'jarbas' }, { immediate: true })
const noTerminal = computed(() => new Set(sessions.value.filter((s) => s.state === 'espera').map((s) => s.sessionId)))
watch(() => missoes.value.find((m) => m.id === missaoOpen.value)?.estado, (e) => { if (e === 'pronta') localStorage.setItem('jarbas.missaoVista', missaoVista.value = missaoOpen.value) })
function leaveMissao() { missaoOpen.value = null; if (['pending', 'sessions'].includes(missaoOrigem)) go(missaoOrigem); missaoOrigem = '' }
const missaoAba = ref('') // "Ver as mudanças": a missão abre nessa aba
watch(missaoOpen, (id) => { if (!id) { missaoAba.value = ''; missaoOrigem = '' } })
let missaoOrigem = '' // Voltar leva para a tela de onde a missão foi aberta
function openMissao(id, aba = '') { if (tab.value !== 'missao') missaoOrigem = tab.value; missaoAba.value = typeof aba === 'string' ? aba : ''; assumir.value = null; sessionOpen.value = null; missaoOpen.value = id; tab.value = 'missao' }
// assumir esta sessão, em vez de abrir outra (#/assumir/<sessão>): o id fica no endereço, e recarregar não vira uma tarefa nova
const assumir = ref(null)
const missaoSessao = computed(() => assumir.value && { id: assumir.value, name: sessions.value.find((s) => s.sessionId === assumir.value)?.name || '' })
// também a que ainda está nas dúvidas ou no plano: a sessão segue sua, mas já tem uma missão a caminho
const missaoAberta = (s) => missaoDe(s) ?? missoes.value.find((m) => m.assumida && m.alvo === s.sessionId && !['pronta', 'cancelada'].includes(m.estado)) ?? null
const sessoesSoltas = computed(() => sessions.value.filter((s) => where(s) === 'atua' && !missaoDe(s)))
const nomeDe = (s) => (missaoDe(s) && !missaoDe(s).assumida ? missaoDe(s).nome : s.name) // a assumida segue com o nome que você deu
// voltou para "Assumir" de uma sessão que já tem missão: abre a missão, no lugar desta entrada do histórico
watch(() => (assumir.value && missaoAberta({ sessionId: assumir.value })?.id) || '', (id) => { if (id) { history.replaceState(null, '', `#/missao/${id}`); openMissao(id) } }, { immediate: true })
function tarefaNova() { missaoProjeto.value = sessions.value.find((s) => s.sessionId === assumir.value)?.cwd ?? ''; assumir.value = null }
function newMissao(s = null) { if (s && missaoAberta(s)) return openMissao(missaoAberta(s).id); sessionOpen.value = null; assumir.value = s && s.sessionId; missaoProjeto.value = ''; go('missao') }
const botOpen = ref(null) // #/bot/<id> ou #/bot/novo
const botCount = computed(() => (state.value?.bots ?? []).length)
const moreOpen = ref(false) // iPhone: "Mais" na barra de baixo
const closeMore = (e) => { if (!e.target.closest('.nav-more-w')) moreOpen.value = false }
watch(moreOpen, (o) => document[o ? 'addEventListener' : 'removeEventListener']('pointerdown', closeMore))
function openBot(id) { botOpen.value = id; window.scrollTo({ top: 0 }) }
const settingsOpen = ref(false)
const settingsAt = ref('') // a seção de Ajustes que o atalho pediu
// Ask Jarbas: aberto pelo botão do topo, pelo ⌘K ou pela tela da sessão (que passa a sessão em askInitial)
const askOpen = ref(false)
const askInitial = ref('')
const askPrefill = ref('')
function openAsk(sessionId = '', prefill = '') { askInitial.value = sessionId; askPrefill.value = prefill; askOpen.value = true; moreOpen.value = false }
function onAskKey(e) {
  if ((e.metaKey || e.ctrlKey) && !e.altKey && !e.shiftKey && e.key.toLowerCase() === 'k') { e.preventDefault(); if (!askOpen.value) openAsk(sessionOpen.value ?? '') }
}
const serverOpen = ref(null) // #/servidores/<nome>: a tela ao vivo desse servidor
const pedidoOpen = ref(null) // #/pedido/<id>: o antes e depois de um pedido de correção
function fromHash() {
  const h = location.hash.replace(/^#\/?/, '')
  settingsOpen.value = h === 'ajustes'
  const m = h.match(/^sessao\/(.+)$/)
  sessionOpen.value = m ? decodeURIComponent(m[1]) : null
  const sv = h.match(/^servidores(?:\/(.+))?$/)
  serverOpen.value = sv && sv[1] ? decodeURIComponent(sv[1]) : null
  const pd = h.match(/^pedido\/([\w-]+)$/)
  pedidoOpen.value = pd ? pd[1] : null
  const bt = h.match(/^bot\/(.+)$/)
  botOpen.value = bt ? decodeURIComponent(bt[1]) : null
  const ms = h.match(/^missao\/([a-f0-9]{8})$/)
  missaoOpen.value = ms ? ms[1] : null
  const as = h.match(/^assumir\/([\w-]+)$/)
  assumir.value = as ? as[1] : null
  tab.value = ms || as ? 'missao' : m ? 'sessions' : sv || pd ? 'servers' : bt ? 'bots' : (Object.keys(HASH).find((k) => HASH[k] === h) ?? 'pending')
}
function toHash() {
  const want = settingsOpen.value ? '#/ajustes' : tab.value === 'missao' && missaoOpen.value && !sessionOpen.value ? `#/missao/${missaoOpen.value}` : tab.value === 'missao' && assumir.value && !sessionOpen.value ? `#/assumir/${assumir.value}` : sessionOpen.value ? `#/sessao/${encodeURIComponent(sessionOpen.value)}` : tab.value === 'servers' && serverOpen.value ? `#/servidores/${encodeURIComponent(serverOpen.value)}` : tab.value === 'servers' && pedidoOpen.value ? `#/pedido/${pedidoOpen.value}` : tab.value === 'bots' && botOpen.value ? `#/bot/${encodeURIComponent(botOpen.value)}` : HASH[tab.value] ? `#/${HASH[tab.value]}` : ''
  if (location.hash !== want) history.pushState(null, '', want || location.pathname + location.search)
}
fromHash()
watch(settingsOpen, (on) => { if (!on) settingsAt.value = '' })
watch([tab, sessionOpen, settingsOpen, serverOpen, pedidoOpen, botOpen, missaoOpen, assumir], toHash)

onMounted(async () => {
  window.addEventListener('popstate', fromHash)
  try {
    state.value = await (await fetch('/api/state')).json()
    setIdioma(state.value?.ajustes?.idioma)
  } catch {}
  try {
    me.value = await (await fetch('/api/whoami')).json()
  } catch {}
  const wanted = new URLSearchParams(location.search).get('open')
  if (wanted) {
    history.replaceState(null, '', '/')
    focusOn(wanted)
  }
  initPush().catch(() => {})
  connect()
  olhou()
  ticker = setInterval(() => { now.value = Date.now(); olhou() }, 30000)
  window.addEventListener('keydown', onKey)
  window.addEventListener('keydown', onAskKey)
  document.addEventListener('visibilitychange', onVisible)
})

// O navegador desiste do EventSource quando o servidor responde com erro (ex.: 404 do proxy enquanto o Jarbas
// reinicia) e a tela congela no retrato velho. Então a gente reconecta sozinho, e de novo ao voltar para o app.
let retryTimer = null
// a missão e a sessão cobrem o "reconectando…" do topo: sem isto a tela fica parada no tempo sem dizer
const caiu = ref(false)
let caiuTimer
watch(live, (on) => {
  clearTimeout(caiuTimer)
  if (on) caiu.value = false
  else caiuTimer = setTimeout(() => { caiu.value = true }, 4000)
})
function connect() {
  clearTimeout(retryTimer)
  source?.close()
  if (document.visibilityState === 'hidden') return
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
// O Chrome só abre 6 conexões por site, somando todas as abas, e cada EventSource segura uma: com 6 abas do Jarbas
// nenhum outro pedido saía (o terminal ficava em "Lendo o terminal…"). Aba escondida solta a dela.
function onVisible() {
  if (document.visibilityState === 'hidden') { clearTimeout(retryTimer); source?.close(); return }
  olhou()
  if ((!source || source.readyState === EventSource.CLOSED)) connect()
}

onBeforeUnmount(() => {
  source?.close()
  clearTimeout(retryTimer)
  clearInterval(ticker)
  clearInterval(secTicker)
  window.removeEventListener('keydown', onKey)
  window.removeEventListener('keydown', onAskKey)
  document.removeEventListener('visibilitychange', onVisible)
})
</script>

<template>
  <header class="top" :inert="tab === 'missao' && missoes.some((m) => m.id === missaoOpen)">
    <a class="brand" href="/" @click.prevent="go('pending')">
      <svg width="32" height="32" viewBox="0 0 32 32" aria-hidden="true"><circle cx="16" cy="16" r="16" style="fill: var(--ink)" /><path d="M16 7c3 4.5 5 7.6 5 10.2a5 5 0 0 1-10 0C11 14.6 13 11.5 16 7z" style="fill: var(--paper)" /></svg>
      <span>jarbas</span>
    </a>
    <nav class="tabs" :aria-label="t('Lists')">
      <button type="button" class="ms-start" :aria-label="t('Start a task')" @click="newMissao()"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><path d="M12 5v14M5 12h14" /></svg><span>{{ t('Start a task') }}</span></button>
      <button type="button" class="tab" :class="{ on: tab === 'pending' }" @click="go('pending')">{{ t('For you') }} <span class="n">{{ paraVoce.length }}</span></button>
      <button type="button" class="tab" :class="{ on: tab === 'sessions' }" @click="go('sessions')">{{ t('Sessions') }} <span class="n">{{ sessions.length }}</span></button>
      <button type="button" class="tab" :class="{ on: tab === 'bots' }" @click="go('bots')">{{ t('Bots') }} <span class="n">{{ botCount }}</span></button>
      <button type="button" class="tab" :class="{ on: tab === 'decided' }" @click="go('decided')">{{ t('Handled') }} <span class="n">{{ decided.length }}</span></button>
      <span class="nav-sep" aria-hidden="true"></span>
      <button type="button" class="tab nav-x" :class="{ on: tab === 'servers' }" @click="go('servers')">{{ t('Servers') }}</button>
      <button type="button" class="tab nav-x" @click="settingsOpen = true">{{ t('Settings') }}</button>
      <button type="button" class="tab nav-x" aria-haspopup="dialog" @click="openAsk(sessionOpen ?? '')">{{ t('Ask Jarbas') }} <kbd class="ask-kbd mono">⌘K</kbd></button>
      <span class="nav-more-w">
        <button type="button" class="tab nav-more" :class="{ on: tab === 'servers' || moreOpen }" :aria-expanded="moreOpen" @click="moreOpen = !moreOpen">{{ t('More') }}</button>
        <span v-if="moreOpen" class="nav-menu" role="menu">
          <button type="button" role="menuitem" @click="go('servers')">{{ t('Servers') }}</button>
          <button type="button" role="menuitem" @click="moreOpen = false; settingsOpen = true">{{ t('Settings') }}</button>
          <button type="button" role="menuitem" @click="openAsk(sessionOpen ?? '')">{{ t('Ask Jarbas') }}</button>
        </span>
      </span>
    </nav>
    <TemaBotao />
    <button type="button" class="scope-btn set-btn" :aria-label="t('Settings')" @click="settingsOpen = true">
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M4 7h10M18 7h2M4 17h4M12 17h8" /><circle cx="16" cy="7" r="2" /><circle cx="10" cy="17" r="2" /></svg>
      <span class="scope-word">{{ t('Settings') }}</span>
    </button>
    <button type="button" class="scope-btn ask-btn" aria-haspopup="dialog" :aria-label="t('Ask Jarbas')" @click="openAsk(sessionOpen ?? '')">
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 5h14a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-7l-5 4v-4H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2z" /></svg>
      <span class="scope-word">{{ t('Ask Jarbas') }}</span><kbd class="ask-kbd mono">⌘K</kbd>
    </button>
    <span class="mono live" :class="{ off: !live }">
      <i></i><span class="live-host">{{ state?.host ?? '…' }} · </span>{{ live ? t('live') : t('reconnecting…') }}
    </span>
  </header>

  <ServersPage v-if="tab === 'servers'" :can-answer="me.canAnswer" :selected="serverOpen" :pedido="pedidoOpen"
                 @open="(n) => { serverOpen = n; pedidoOpen = null }" @pedido="(id) => { pedidoOpen = id; serverOpen = null }" />

  <MissaoPage v-else-if="tab === 'missao'" :missoes="missoes" :lendo="!state || !!state.warming" :selected="missaoOpen" :projeto="missaoProjeto" :sessao="missaoSessao" :can-answer="me.canAnswer" :permissoes="permissoes" :sessoes="sessions" :aba="missaoAba"
              @teclado="(id) => showSession(id, true)"
              @open="openMissao" @leave="leaveMissao" @solta="tarefaNova" @settings="settingsAt = 'auto'; settingsOpen = true" @projeto="(p) => { missaoProjeto = p }" />

  <main v-else class="main" :class="{ solo: tab !== 'pending' }">
    <section id="pending" class="pending view" :class="{ on: tab === 'pending' }" :aria-label="t('Needs you')">
      <p v-if="state?.quota?.weekly >= limiteCota" class="push-row quota-row" role="status">{{ t('Weekly quota at {pct}%: Jarbas held back what it does on its own. Answers and next steps are left to you', { pct: state.quota.weekly }) }}<template v-if="limiteCota < 95 && state.quota.weekly <= 95 && state.sessions?.some((x) => x.deperto)">{{ t(', except in sessions you watch closely (they stop above 95%)') }}</template>.</p>
      <p v-if="me.canAnswer && PUSH_PILL[pushState]" class="fq-notice"><span>{{ PUSH_PILL[pushState] }}</span><button v-if="pushState === 'off'" type="button" class="linkish" @click="enablePush">{{ t('Turn on') }}</button></p>
      <p v-if="pushMsg" class="mono note" role="status">{{ pushMsg }}</p>
      <p v-if="!state || state.warming" class="fq-empty-t">{{ t('Reading the sessions…') }}</p>
      <template v-else>
      <BotPronto :trocou="botsMudaram" v-for="b in state.voltaram ?? []" :key="'v' + b.id + b.at" :back="b" :session-name="(id) => sessions.find((x) => x.sessionId === id)?.name ?? id.slice(0, 8)" :can-answer="me.canAnswer" />
      <BotPronto :trocou="botsMudaram" v-for="b in state.prontos ?? []" :key="b.id + b.total" :bot="b" :alone="!paraVoce.length" :can-answer="me.canAnswer" />
      <Visita :missoes="missoes" :sessoes="sessoesSoltas" :falhas="state.falhas ?? []" @open-mission="openMissao" @open-session="(id) => showSession(id)" />
      <Fila :subiu="botsMudaram" v-if="paraVoce.length || !(state.prontos?.length || state.voltaram?.length)" :pending="paraVoce" :no-terminal="noTerminal" :can-answer="me.canAnswer" :active="tab === 'pending' && !sessionOpen && !scopeOpen && !settingsOpen && !askOpen"
            :ago="ago" :blocked="blocked" :reply="reply" :auto-left="autoLeft" :cancel-auto="cancelAuto" :hide-close="hideClose"
            :send-label="SEND_LABEL" :focus="focus"
            @open-session="(id) => showSession(id)" @open-mission="openMissao" @teclado="(id) => showSession(id, true)" @leva="(id) => newMissao({ sessionId: id })" />
      </template>
    </section>

    <BotsPage :key="botOpen || ''" v-if="tab === 'bots'" :regras="state?.regras ?? []" :bots="state?.bots ?? []" :sessions="sessions" :retry-on="retryOn" :set-retry="setRetry"
              :login-on="state?.ajustes?.login !== false" :can-answer="me.canAnswer" :selected="botOpen" :learn="state?.aprender?.bots ?? null" :uso="state?.uso ?? null" @open="openBot" @ask="(text) => openAsk('', text)" />

    <aside v-if="tab === 'decided' || tab === 'sessions'" class="side">
      <Feito v-if="tab === 'decided'" :decided="decided" :learn="state?.aprender ?? null" :can-answer="me.canAnswer"
             :level-of="levelOf" :set-level="setLevelOf" @rules="settingsOpen = true" />

      <section id="sessions" class="view" :class="{ on: tab === 'sessions' }" style="flex-direction: column" aria-labelledby="ses">
        <div class="list-head">
          <h2 id="ses">{{ t('Sessions') }}</h2>
          <span class="mono">{{ sessionsSummary }}</span>
        </div>
        <template v-for="g in sessionGroups" :key="g.key">
          <h3 class="sg-h" :class="g.key">{{ g.label }} <span class="mono">{{ g.items.length }}</span></h3>
          <div class="sg-list" :class="{ out: g.key === 'fora' }">
            <div v-for="s in g.items" :key="s.sessionId" class="sg-row" data-toque @click="rowClick($event, s)">
              <StateDot :state="s.state" :api-wait="s.apiWait" />
              <div class="sg-body">
                <div class="sg-top">
                  <button type="button" class="name-btn sg-name" :aria-label="t('Open session {name}', { name: nomeDe(s) })">{{ nomeDe(s) }}</button>
                  <span v-if="s.cwd" class="mono sg-where">
                    <button type="button" class="sg-dir" :class="{ open: dirOpen[s.sessionId] }" :title="tilde(s.cwd)" :aria-label="t('Folder {path}', { path: tilde(s.cwd) })" :aria-expanded="!!dirOpen[s.sessionId]" @click.stop="dirOpen = { ...dirOpen, [s.sessionId]: !dirOpen[s.sessionId] }"><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" aria-hidden="true"><path d="M3 7h6l2 2h10v10H3z" /></svg><span>/{{ dirName(s) }}</span></button>
                    <span v-if="s.branch" class="sg-br" :class="{ feat: !MAIN_BRANCHES.includes(s.branch) }" :title="s.branch"><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="6" cy="5" r="2" /><circle cx="6" cy="19" r="2" /><circle cx="18" cy="7" r="2" /><path d="M6 7v10M18 9c0 5-12 3-12 8" /></svg><span>{{ s.branch }}</span></span>
                  </span>
                  <span v-if="showNow(s)" class="mono sg-tag">{{ ago(s.startedAt || s.since) }}</span>
                  <span v-if="s.conflict" class="mono sg-tag warn" :title="t('Same folder and branch ({branch}) as {others}', { branch: s.conflict.branch, others: s.conflict.with.join(', ') })">{{ t('same branch') }}</span>
                  <span v-if="s.circles" class="mono sg-tag warn" :title="`${s.circles.what}: ${s.circles.error}`">{{ t('going in circles') }}</span>
                  <span v-if="s.ctx" class="mono sg-tag" :title="t('Session context')">ctx {{ s.ctx.pct }}%</span>
                  <span v-if="s.deperto" class="mono sg-tag perto" :title="t('Watching closely: {n} min left', { n: s.deperto.restanteMin })">{{ t('close watch') }}</span>
                </div>
                <p v-if="s.apiWait" class="sg-line warn">{{ t('Waiting for the API · retrying in {time}', { time: s.apiWait }) }}</p>
                <p v-else-if="s.line" class="sg-line">{{ s.line }}</p>
                <p v-if="rowNote[s.sessionId]" class="sg-line" :class="{ warn: rowNote[s.sessionId].err }" role="status">{{ rowNote[s.sessionId].text }}</p>
                <button v-if="g.key === 'parada' && !missaoDe(s)" type="button" class="leva" :disabled="!me.canAnswer" @click.stop="newMissao(s)">{{ t('Carry it to the end') }}</button>
                <p v-if="showNow(s)" class="mono sg-meta"><template v-if="nowOf(s, ago).act">{{ nowOf(s, ago).act }}<br></template>{{ [nowOf(s, ago).left, nowOf(s, ago).you].filter(Boolean).join(' · ') }}</p>
              </div>
              <span class="sg-acts">
                <span v-if="!missaoDe(s) && (lvl(s) === 'avisa' || lvl(s) === 'age')" class="seg sg-seg" role="group" :aria-label="t('Jarbas mode in this session')">
                  <button v-for="[k, lb] in LEVELS" :key="k" type="button" class="mono" :class="[k, { on: lvl(s) === k }]" :aria-pressed="lvl(s) === k" :disabled="!me.canAnswer" @click.stop="setLevel(s, k)">{{ lb }}</button>
                </span>
                <span v-else class="mono sg-lvl" :class="missaoDe(s) ? 'auto' : lvl(s)">{{ missaoDe(s) ? t('Autonomous') : LEVEL_LABEL[lvl(s)] }}</span>
                <button v-if="where(s) === 'atua'" type="button" class="sg-reeval" :class="{ busy: rereading[s.sessionId] }" :disabled="!me.canAnswer || rereading[s.sessionId]" :aria-label="t('Reevaluate {name}', { name: s.name })" :title="t('Reevaluate')" @click.stop="reevalRow(s)">
                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12a9 9 0 1 1-3-6.7" /><path d="M21 3v6h-6" /></svg>
                </button>
              </span>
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
          <h2 id="sc-t" class="scope-title">{{ t('How much Jarbas does') }}</h2>
          <button ref="scopeClose" type="button" class="close" :aria-label="t('Close')" @click="scopeOpen = false">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" style="stroke: var(--ink)" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18" /></svg>
          </button>
        </div>
        <div class="drawer-body scope-body">
          <dl class="legend">
            <dt>{{ t('Watch') }}</dt><dd>{{ t('Cards and notifications; notes what it would do (shadow). You decide.') }}</dd>
            <dt class="age">{{ t('Act') }}</dt><dd>{{ t('Answers and moves on by itself for simple things. Commit, push, deploy and delete stay with you.') }}</dd>
            <dt>{{ t('Ignored') }}</dt><dd>{{ t('Does not read or notify.') }}</dd>
          </dl>
          <p v-if="!me.canAnswer" class="mono note">{{ t('Only the owner of this machine can change these choices.') }}</p>

          <label class="pick-row master" :class="{ off: paused }">
            <span class="ses-text">
              <span class="auto-title">{{ paused ? t('Jarbas off') : t('Jarbas on') }}</span>
              <span class="mono path wrap">{{ paused ? t('Does not read, notify or type in any session. The choices below are kept.') : t('Turn off to stop everything right away: reading, notifications, shadow and what it types.') }}</span>
            </span>
            <input type="checkbox" role="switch" :checked="!paused" :disabled="!me.canAnswer" @change="setPaused" />
            <span class="tgl" aria-hidden="true"></span>
          </label>

          <section class="block" :class="{ dim: paused }" aria-labelledby="sc-s">
            <div class="ign-head"><h3 id="sc-s" class="eyebrow">{{ t('Open sessions now') }}</h3><span class="mono">{{ sessionsSummary }}</span></div>
            <div>
              <div v-for="s in sessions" :key="s.sessionId" class="lvl-row" :class="{ ignored: lvl(s) === 'ignorada' }">
                <div class="lvl-head">
                  <StateDot :state="s.state" :api-wait="s.apiWait" />
                  <span class="name" :title="tilde(s.cwd)">{{ nomeDe(s) }}</span>
                  <span v-if="missaoDe(s)" class="mono sg-lvl auto">{{ t('Autonomous') }}</span>
                  <span v-else-if="lvl(s) === 'ignorada'" class="mono ign">{{ t('ignored folder') }}</span>
                  <span v-else class="seg" role="group" :aria-label="t('Level in {name}', { name: s.name })">
                    <button v-for="[k, label] in LEVELS" :key="k" type="button" :class="{ on: lvl(s) === k, age: k === 'age' }" :aria-pressed="lvl(s) === k" :disabled="!me.canAnswer || paused" @click="setLevel(s, k)">{{ label }}</button>
                  </span>
                </div>
                <div v-if="!missaoDe(s) && lvl(s) !== 'ignorada'" class="lvl-meta mono">
                  <template v-if="lvl(s) === 'fora'">{{ t('Does not read or notify') }}</template>
                  <template v-else-if="lvl(s) === 'age'"><span>{{ s.levelAt ? t('Act since {time}', { time: clock(s.levelAt) }) : t('Act (new session)') }} · {{ tn(actsToday(s), '{n} action today', '{n} actions today') }} · <button type="button" class="linkish" @click="seeActs">{{ t('see') }}</button></span></template>
                  <template v-else>
                    <span v-if="s.shadow?.total" class="meter" aria-hidden="true"><i v-for="(v, i) in meter(s.shadow)" :key="i" :class="{ ok: v === true, no: v === false }"></i></span>
                    <span class="trust" :title="s.shadow?.miss ? t('Last different one: {miss}', { miss: s.shadow.miss }) : null">{{ trustText(s) }}</span>
                    <button v-if="canPromote(s)" type="button" class="more up" :disabled="!me.canAnswer || paused" @click="setLevel(s, 'age')">{{ t('Let it act') }}</button>
                  </template>
                </div>
              </div>
            </div>
          </section>

          <section class="block" :class="{ dim: paused }" aria-labelledby="sc-new">
            <div class="new-head">
              <h3 id="sc-new" class="eyebrow">{{ t('New sessions join at') }}</h3>
              <span class="seg" role="group" :aria-label="t('Level for new sessions')">
                <button v-for="[k, label] in LEVELS" :key="k" type="button" :class="{ on: defaultLevel === k, age: k === 'age' }" :aria-pressed="defaultLevel === k" :disabled="!me.canAnswer || paused" @click="setDefault(k)">{{ label }}</button>
              </span>
            </div>
            <label class="pick-row">
              <span class="ses-text">
                <span class="auto-title">{{ t('Resume after a connection error') }}</span>
                <span class="mono path wrap">{{ t('Applies to Watch and Act. When Claude’s reply drops midway, types “continua” in the session. Up to 3 times in 30 min; then it notifies you. Usage limit and login stay with you.') }}</span>
              </span>
              <input type="checkbox" role="switch" :checked="retryOn" :disabled="!me.canAnswer" @change="setRetry" />
              <span class="tgl" aria-hidden="true"></span>
            </label>
          </section>

          <section class="block" :class="{ dim: paused }" aria-labelledby="ign">
            <div class="ign-head"><h3 id="ign" class="eyebrow">{{ t('Ignored folders') }}</h3><span class="mono">{{ t('override any level') }}</span></div>
            <div v-for="g in scopeInfo.ignored" :key="g.path" class="ign-row">
              <span class="mono">{{ g.label }}</span>
              <button type="button" class="x" :aria-label="t('Stop ignoring {label}', { label: g.label })" :disabled="!me.canAnswer" @click="removeIgnore(g.path)">×</button>
            </div>
            <p v-if="!scopeInfo.ignored.length" class="mono">{{ t('None.') }}</p>
            <form class="ign-add" @submit.prevent="addIgnore">
              <input v-model="ignorePath" type="text" list="cwds" :placeholder="t('~/path/to/folder')" :aria-label="t('Folder to ignore')" autocapitalize="off" autocorrect="off" spellcheck="false" :disabled="!me.canAnswer" />
              <datalist id="cwds"><option v-for="c in cwds" :key="c" :value="c" /></datalist>
              <button type="submit" class="btn alt" :disabled="!me.canAnswer || !ignorePath.trim()">{{ t('Ignore') }}</button>
            </form>
          </section>
          <p v-if="scopeMsg" class="mono note err" role="status">{{ scopeMsg }}</p>
        </div>
      </aside>
    </div>
  </Transition>

  <MissoesBotao v-if="missaoAtiva && !(tab === 'pending' && todasNaFila) && tab !== 'missao' && !sessionOpen && !settingsOpen" :missoes="missoesAbertas" :alvo="missaoAtiva"
                :resumo="missaoStatus + (missoesAbertas.length > 1 ? ` · +${missoesAbertas.length - 1}` : '')" @open="openMissao" />

  <SessionPage v-if="openSession" :key="openSession.sessionId" :teclado="sessionTeclado" :session="openSession" :missao="missaoAberta(openSession)" :pending="pending.find((p) => p.sessionId === openSession.sessionId) ?? null"
               :decided="decided.filter((d) => d.sessionId === openSession.sessionId)" :can-answer="me.canAnswer" :ago="ago"
               :regras="state?.regras ?? []" :sessions="sessions"
               @close="sessionOpen = null" @mission="newMissao" @ask="openAsk" @explain="(p) => focusOn(p.sessionId)" />

  <AskJarbas v-if="askOpen" :sessions="sessions" :initial="askInitial" :prefill="askPrefill" :bots="(state?.bots ?? []).filter((b) => b.nome && b.ligada)" @close="askOpen = false" />

  <button v-if="falhou" type="button" class="falhou" role="alert" @click="falhou = ''">{{ falhou }}</button>
  <p v-else-if="caiu && (missaoOpen || openSession)" class="falhou caiu" role="status">{{ t('No connection to Jarbas. Reconnecting…') }}</p>

  <SettingsPage v-if="settingsOpen" :inicio="settingsAt" :ajustes="state?.ajustes ?? null" :quota="state?.quota ?? null" :can-answer="me.canAnswer"
                :ignored="scopeInfo.ignored" :paused="paused" :set-paused="setPaused" :default-level="defaultLevel" :set-default="setDefault"
                :retry-on="retryOn" :set-retry="setRetry" :push-state="pushState" :enable-push="enablePush" :test-push="testPush"
                :regras="state?.regras ?? []" :sessions="sessions" :learn="state?.aprender ?? null"
                @close="settingsOpen = false" @scope="() => { settingsOpen = false; openScope() }" @servers="() => { settingsOpen = false; go('servers') }" />

</template>

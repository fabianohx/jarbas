<script>
import { tema } from './temas.js'
import { reactive as reativo, ref as refDe } from 'vue'
const chegou = refDe(null) // o último envio que entrou: { id da sessão, texto do campo }
const mandando = reativo(new Map()) // sessão → texto a caminho: sair e voltar não reabre o botão
const rascunhos = new Map() // sessão → texto que você mexeu e ainda não mandou: sobrevive a sair desta tela
</script>

<script setup>
// Tela da sessão: o terminal agora, as últimas ações, o objetivo e botões para a sessão andar.
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import GoalPanel from './GoalPanel.vue'
import RulesPanel from './RulesPanel.vue'
import DePertoDialog from './DePertoDialog.vue'
import { clock, post, recemTrocado } from './api.js'
import { t, tn } from './i18n.js'

const props = defineProps({
  session: { type: Object, required: true },
  pending: { type: Object, default: null },
  decided: { type: Array, default: () => [] },
  missao: { type: Object, default: null }, // a missão que assumiu (ou vai assumir) esta sessão
  canAnswer: Boolean,
  ago: { type: Function, required: true },
  regras: { type: Array, default: () => [] },
  sessions: { type: Array, default: () => [] },
  teclado: Boolean, // veio de "Usar o teclado": já abre escrevendo no terminal
})
const emit = defineEmits(['close', 'explain', 'ask', 'mission'])
const STATE_LABEL = computed(() => ({ espera: t('waiting for you'), trabalhando: t('working'), parada: t('stopped'), concluida: t('done') }))
const ICON = { você: '❯', comando: '›_', edição: '✎', leitura: '≡', navegador: '◐', agente: '◇', web: '⌁', skill: '✦', pergunta: '?', plano: '☰', artifact: '▣', ferramenta: '·' }

const view = ref(null)
const loadErr = ref('')
const pane = ref('agora') // no celular: agora | acoes | objetivo
const allActions = ref(false)
const note = ref('')
const draft = ref(rascunhos.get(props.session.sessionId) ?? null) // texto que vai para a sessão, visto antes de mandar
const draftEl = ref(null)
let pronto = '' // o texto como ele chegou: sem mudança sua, não há o que guardar
watch(draft, (v) => {
  if (v?.trim() && v !== pronto) rascunhos.set(props.session.sessionId, v)
  else rascunhos.delete(props.session.sessionId)
}, { flush: 'sync' })
function escrever(text) {
  const seu = rascunhos.has(props.session.sessionId) // juntou com o que você já tinha escrito
  pronto = seu ? '' : text
  draft.value = text
  return mostrar()
}
async function mostrar() {
  pane.value = 'agora' // no celular a caixa mora nesta parte, abaixo do terminal
  await nextTick()
  draftEl.value?.focus({ preventScroll: true })
  draftEl.value?.scrollIntoView({ block: 'center' })
}
const sending = computed(() => mandando.has(props.session.sessionId))
const trocou = recemTrocado(() => [props.session.sessionId, props.pending?.since, props.pending?.question, props.pending?.proposal].join('|'))
const armado = ref('') // proposta de risco: o 1º clique arma, e só para este texto
function sendProposta(p) {
  if (trocou.value) return
  if (p.risk && armado.value !== p.proposal) return (armado.value = p.proposal)
  armado.value = ''
  send(p.proposal)
}
const sentOk = ref('')
const termEl = ref(null)

async function load() {
  try {
    view.value = await post('/api/session', { sessionId: props.session.sessionId })
    loadErr.value = ''
  } catch (e) {
    loadErr.value = e.message
  }
}
let timer = null
function poll() {
  clearTimeout(timer)
  if (document.visibilityState === 'visible') load()
  timer = setTimeout(poll, 3000)
}
onMounted(poll)
onBeforeUnmount(() => { clearTimeout(timer); stopTyping() })
watch(() => props.session.sessionId, () => { stopTyping(); view.value = null; pronto = ''; draft.value = rascunhos.get(props.session.sessionId) ?? null; note.value = ''; sentOk.value = ''; poll() })

// Modo teclado: só existe nesta tela e só enquanto ligado. Cada tecla vai para o terminal da sessão; nada é guardado.
const typing = ref(false)
const keyIn = ref(null)
let fast = null
const outbox = []
let flushing = false
function startTyping() {
  if (!props.canAnswer) return
  typing.value = true
  keyIn.value?.focus() // síncrono no toque: o iPhone só abre o teclado assim
  window.visualViewport?.addEventListener('resize', placeBar)
  placeBar()
  fastPoll()
}
const aoFim = () => requestAnimationFrame(() => { if (termEl.value) termEl.value.scrollTop = termEl.value.scrollHeight })
function placeBar() { // no iPhone a barra de teclas fica logo acima do teclado
  const vv = window.visualViewport
  if (vv) document.documentElement.style.setProperty('--kb', `${Math.max(0, window.innerHeight - vv.height - vv.offsetTop)}px`)
}
onMounted(() => { if (props.teclado) startTyping() }) // no iPhone o teclado só sobe com um toque no terminal
function stopTyping() {
  window.visualViewport?.removeEventListener('resize', placeBar)
  typing.value = false
  clearTimeout(fast)
  outbox.length = 0
}
async function fastPoll() { // tela a cada 0,3 s só com o modo ligado e a aba visível
  clearTimeout(fast)
  if (!typing.value) return
  if (document.visibilityState === 'visible') {
    try {
      const r = await post('/api/session/screen', { sessionId: props.session.sessionId })
      if (view.value && typing.value) view.value.screen = r.screen
    } catch (e) { /* a volta de 3 s mostra o erro */ }
  }
  fast = setTimeout(fastPoll, 300)
}
function queue(op) {
  aoFim() // digitou: volta para a linha em que está escrevendo
  const last = outbox[outbox.length - 1]
  if (op.text && last?.text !== undefined && (last.text + op.text).length <= 500) last.text += op.text
  else outbox.push(op)
  flush()
}
async function flush() { // uma de cada vez, na ordem em que você digitou
  if (flushing) return
  flushing = true
  try {
    while (outbox.length) await post('/api/session/keys', { sessionId: props.session.sessionId, ...outbox.shift() })
  } catch (e) {
    note.value = e.message
    outbox.length = 0
  } finally {
    flushing = false
  }
}
const SPECIAL = { Enter: 'enter', Escape: 'esc', Backspace: 'backspace', ArrowUp: 'up', ArrowDown: 'down', ArrowLeft: 'left', ArrowRight: 'right' }
function onKey(e) {
  if (e.isComposing) return
  let key = SPECIAL[e.key]
  if (e.key === 'Tab') key = e.shiftKey ? 'btab' : 'tab'
  if (e.ctrlKey && e.key.toLowerCase() === 'c') key = 'ctrl-c'
  if (!key) return // texto comum vem pelo evento input
  e.preventDefault()
  queue({ key })
}
function onInput(e) {
  const t = e.target.value
  e.target.value = ''
  for (let i = 0; i < t.length; i += 500) queue({ text: t.slice(i, i + 500) })
}
watch(typing, aoFim)
const KEYBAR = [['esc', 'Esc'], ['tab', 'Tab'], ['btab', '⇧Tab'], ['up', '↑'], ['down', '↓'], ['ctrl-c', '⌃C'], ['enter', 'Enter ⏎']]
const caretAt = computed(() => { // a linha da caixa de digitação do Claude, para o cursor laranja
  const s = view.value?.screen || []
  for (let i = s.length - 1; i >= 0; i--) if (/^\s*❯/.test(s[i].t)) return i
  return -1
})
// abre no fim e segue nele; quem rolou para cima para ler fica onde está
watch([termEl, () => view.value?.screen], ([el], [antes]) => {
  if (el && (el !== antes || el.scrollHeight - el.scrollTop - el.clientHeight < 80)) requestAnimationFrame(() => { el.scrollTop = el.scrollHeight })
})

const actions = computed(() => (view.value?.actions || []).slice(0, allActions.value ? 40 : 10))
const busy = computed(() => props.session.state === 'trabalhando')
const askOpen = computed(() => props.pending?.source === 'ask')
const why = computed(() => {
  if (!props.canAnswer) return t('Only the owner of this machine can send from the app.')
  if (props.session.scope !== 'atua') return t('Jarbas ignores this session. Pick Watch or Act at the top to bring it back.')
  if (busy.value) return t('The shortcuts come back when the session stops.')
  if (askOpen.value) return t('An options dialog is open. Answer it first.')
  return ''
})

const goal = computed(() => props.session.goal)
const nudges = computed(() => {
  const g = goal.value
  const next = g?.next
  const target = g?.left?.find((l) => l.who === 'sessao')?.item || props.pending?.question || next || t('the point where you left off')
  // commit, push, deploy e apagar dependem de você: o botão vira autorização explícita
  const yours = next && /commit|push|deploy|merge|apag|delet|produ[cç]/i.test(next)
  return [
    { key: 'next', title: yours ? t('Authorize the next one') : t('Next step'), hint: next || t('The next step toward the goal'),
      text: yours ? t('Go ahead: {next}. Just that; then tell me what is left for the goal.', { next }) : next ? t('Continue with the next step: {next}. If you run into a commit, a push or anything that depends on me, stop and ask me.', { next })
        : t('Continue with the next step of the goal. If you run into a commit, a push or anything that depends on me, stop and ask me.') },
    { key: 'gaps', title: t('What is left'), hint: t('The session checks item by item and lists what is left, without touching anything'),
      text: g ? t('Check the goal “{goal}” item by item against what is already done and list what is left, in order. Do not touch anything yet.', { goal: g.text })
        : t('Tell me what this session’s goal is, what is already done and what is left, in order. Do not touch anything yet.') },
    { key: 'deep', title: t('Investigate'), hint: target,
      text: t('Dig deeper: {target}. Bring me the cause, the evidence and the options with your recommendation, without changing code yet.', { target }) },
  ]
})

async function send(text) {
  if (!text?.trim() || sending.value) return
  const id = props.session.sessionId, antes = draft.value
  mandando.set(id, text)
  note.value = ''
  try {
    if (['texto', 'proximo', 'circulo', 'contexto', 'fechamento'].includes(props.pending?.source)) await post('/api/answer', { sessionId: props.session.sessionId, since: props.pending.since, text })
    else await post('/api/nudge', { sessionId: props.session.sessionId, text })
    if (rascunhos.get(id) === antes) rascunhos.delete(id) // o que você escreveu depois de mandar fica
    chegou.value = { id, texto: antes }
  } catch (e) {
    if (props.session.sessionId === id) note.value = e.message
  } finally {
    mandando.delete(id)
  }
}
watch(chegou, (c) => { // nesta tela ou na que você reabriu enquanto ia
  if (props.session.sessionId !== c.id) return // você já abriu outra: o que está na tela é dela
  if (draft.value === c.texto) draft.value = null
  sentOk.value = t('Sent to the session.')
  setTimeout(() => (sentOk.value = ''), 8000)
  load()
})
async function act(url, body, opts) {
  note.value = ''
  try {
    const r = await post(url, body, opts)
    note.value = r.note || ''
  } catch (e) {
    note.value = e.message
  }
}
// Valida no navegador: uma sessão de QA abre o app da sessão no Chrome (abas do grupo "Jarbas") e devolve veredito e print
const VERDICT = computed(() => ({ rodando: t('Validating…'), ok: t('Everything looks right on screen'), problemas: t('Found problems'), nao_deu: t('Could not validate'), falhou: t('Validation failed') }))
const validation = computed(() => view.value?.validation)
const shotImg = ref('')
let shotFor = ''
watch(() => validation.value?.doneAt, async (d) => {
  if (!d || !validation.value?.shot || d === shotFor) return
  shotFor = d
  try { shotImg.value = (await post('/api/validation/shot', { sessionId: props.session.sessionId })).image || '' } catch (e) { shotImg.value = '' }
})
watch(() => props.session.sessionId, () => { shotImg.value = ''; shotFor = '' })
async function validateNow() {
  note.value = ''
  try { await post('/api/validate', { sessionId: props.session.sessionId }); load() } catch (e) { note.value = e.message }
}
const problemsText = (v) => t('I validated in the browser ({url}): {summary} Problems: {problems}. Fix this and tell me when it is ready to validate again.', { url: v.url, summary: v.resumo || '', problems: (v.problemas || []).map((p) => `${p.o_que} (${p.onde})`).join('; ') }).slice(0, 1900)
// Reavaliar espera a leitura nova (alguns segundos): o botão gira até o Jarbas dizer o que fez
const reevalBusy = ref(false)
async function reevaluate() {
  reevalBusy.value = true
  await act('/api/reevaluate', { sessionId: props.session.sessionId }, { retry: true })
  reevalBusy.value = false
  changed.value = false
}
const focusTerm = () => act('/api/session/focus', { sessionId: props.session.sessionId })
// Nível do Jarbas nesta sessão: Observa ou Age; "Ignorar" (fora) é a saída à parte
const LEVELS = computed(() => [['avisa', t('Watch'), t('Only shows what it would do')], ['age', t('Act'), t('Answers what is safe')]])
const levelWant = ref(null)
const level = computed(() => levelWant.value ?? props.session.level ?? (props.session.scope === 'atua' ? 'avisa' : 'fora'))
watch(() => props.session.level, () => (levelWant.value = null))
async function setLevel(l) {
  modeOpen.value = false
  if (!props.canAnswer || props.session.scope === 'ignorada' || l === level.value) return
  levelWant.value = l
  try { await post('/api/scope', { sessionId: props.session.sessionId, level: l }) } catch (e) { levelWant.value = null; note.value = e.message }
}
// Modo (mockup B, docs/mockups/modo-sessao): botão ao lado do nome com Observa, Age e De perto num menu.
// Trocar o modo acende o Reavaliar: a parada atual foi lida no modo de antes.
const modeOpen = ref(false)
const helpOpen = ref(false)
const changed = ref(false)
watch(() => props.session.since, () => (changed.value = false))
const dona = computed(() => !!props.missao?.sessionId) // a missão já assumiu: quem responde aqui é ela, e os outros modos não valem
const mode = computed(() => (dona.value ? 'auto' : perto.value ? 'perto' : props.session.scope === 'ignorada' ? 'ignorada' : level.value))
const modeLabel = computed(() => ({ auto: t('Autonomous'), avisa: t('Watch'), age: t('Act'), perto: t('Close watch') + ' · ' + left(perto.value?.restanteMin ?? 0), fora: t('Ignored'), ignorada: t('Ignored folder') })[mode.value])
function pickPerto() { modeOpen.value = false; pertoOpen.value = true }
const modeWrap = ref(null)
const menuTop = ref(0) // no celular o menu é fixo na largura da tela, logo abaixo do botão (o topo quebra em linhas)
const closeMode = (e) => { if (!modeWrap.value?.contains(e.target)) modeOpen.value = false }
const escMode = (e) => { if (e.key === 'Escape') { modeOpen.value = false; e.preventDefault() } } // preventDefault: o Esc não fecha também a sessão
function toggleMode() {
  menuTop.value = modeWrap.value.getBoundingClientRect().bottom + 8
  modeOpen.value = !modeOpen.value
  helpOpen.value = false
}
watch(modeOpen, (o) => {
  const f = o ? 'addEventListener' : 'removeEventListener'
  document[f]('pointerdown', closeMode)
  document[f]('keydown', escMode)
})
onBeforeUnmount(() => { document.removeEventListener('pointerdown', closeMode); document.removeEventListener('keydown', escMode) })
// "Qual a diferença?": [linha, Observa, Age, De perto]
const MODE_HELP = computed(() => [
  [t('Answers'), t('Nothing, only shows what it would do'), t('What is safe'), t('Everything toward the goal')],
  [t('What is yours'), t('Card for you'), t('Card for you'), t('Goes on without asking')],
  [t('When'), '—', t('After a short wait'), t('Right away, and insists more')],
  [t('Until'), t('You change it'), t('You change it'), t('A set time (30 min to 8 h), then back to the previous mode')],
])
const actsOpen = ref(false)
// Aparência do terminal: tema, fonte e tamanho, guardados neste aparelho (o iPhone pode querer outro tamanho)
// [chave, nome, fundo, texto, destaque]: o destaque pinta o prompt, as linhas de marcação e o cursor
const TERM_THEMES = [
  ['app', 'Same as the app', 'var(--term-bg)', 'var(--term-fg)', 'var(--orange)'],
  ['escuro', 'Graphite', '#141314', '#d9d7d9', '#ff5900'],
  ['claro', 'Paper', '#f6f5f2', '#232223', '#c94a00'],
  ['ambar', 'Amber', '#0d0a07', '#ffb070', '#ffe2bd'],
  ['fosforo', 'Phosphor', '#06110b', '#7ee2a8', '#d4ffe4'],
  ['oceano', 'Ocean', '#0b1620', '#cfe3f2', '#4fc3f7'],
  ['ameixa', 'Plum', '#1a1022', '#e6d7f2', '#c792ea'],
  ['neon', 'Neon', '#0a0a14', '#e8e8ff', '#ff3ea5'],
  ['areia', 'Sand', '#f7eedc', '#4a3b2a', '#a8551b'],
  ['gelo', 'Ice', '#eef4f8', '#1d2b36', '#1f6fb0'],
  ['contraste', 'High contrast', '#000000', '#ffffff', '#ffd400'],
]
const TERM_LIGHT = ['claro', 'areia', 'gelo'] // fundo claro pede cores de texto de tema claro
const temaApp = computed(() => tema.value && document.documentElement.dataset.tema)
const TERM_FONTS = [['IBM Plex Mono', "'IBM Plex Mono', monospace"], ['SF Mono', 'ui-monospace, monospace'], ['Menlo', 'Menlo, monospace'], ['Courier', "'Courier New', Courier, monospace"]]
const guardado = JSON.parse(localStorage.getItem('jarbas.terminal') || '{}')
if (!guardado.v && guardado.tema === 'escuro') guardado.tema = 'app' // era o padrão antes dos temas do app, não uma escolha
const termLook = ref({ tema: 'app', fonte: 'IBM Plex Mono', tam: 0, ...guardado, v: 2 })
watch(termLook, (v) => localStorage.setItem('jarbas.terminal', JSON.stringify(v)), { deep: true })
const lookOpen = ref(false)
// iPhone: tocar no terminal abre em tela cheia (como no Rex); lá dentro o toque volta a ser "digitar"
const narrow = window.matchMedia('(max-width: 720px)')
const full = ref(false)
function tapTerm() {
  if (narrow.matches && !full.value) {
    full.value = true
    aoFim()
    return
  }
  typing.value ? keyIn.value?.focus() : startTyping()
}
function closeFull() { stopTyping(); full.value = false }
watch(full, (on) => document.documentElement.classList.toggle('term-full-on', on))
onBeforeUnmount(() => document.documentElement.classList.remove('term-full-on'))
// Tamanho automático: o app espelha o terminal de verdade, que tem a largura do painel no Rex (108 colunas dividido, 220 inteiro);
// a letra cresce ou encolhe para essas colunas ocuparem o quadro. O traço da caixa de digitação dá a largura exata.
const RULE = /^\s*─{8,}/
const termW = ref(0)
const cols = ref(0)
watch(() => view.value?.screen, (s) => {
  if (!s?.length) { cols.value = 0; return }
  const widest = Math.max(...s.map((l) => l.t.length))
  cols.value = s.some((l) => RULE.test(l.t)) ? widest : Math.max(cols.value, widest)
})
const pen = document.createElement('canvas').getContext('2d')
const charW = computed(() => { // largura de uma letra, em relação ao tamanho da fonte escolhida
  pen.font = '100px ' + (TERM_FONTS.find(([k]) => k === termLook.value.fonte) || TERM_FONTS[0])[1]
  return pen.measureText('0').width / 100
})
const autoSize = computed(() => {
  const min = narrow.matches ? 10 : 9
  if (!termW.value || cols.value < 40) return narrow.matches ? 10 : 12
  const fit = termW.value / (cols.value * charW.value)
  return Math.min(20, Math.max(min, Math.floor(fit * 10) / 10))
})
let termRo = null
onMounted(() => {
  termRo = new ResizeObserver(([e]) => { if (e.contentRect.width) termW.value = e.contentRect.width })
  termRo.observe(termEl.value)
})
onBeforeUnmount(() => termRo?.disconnect())
watch(() => termLook.value.tam || autoSize.value, aoFim)
// Com outro tamanho cabem mais ou menos colunas do que o terminal tem: o traço e o vão das linhas alinhadas à direita
// esticam ou encolhem até a borda, e o texto que não cabe quebra embaixo do próprio texto, não na margem.
const lines = computed(() => {
  const room = Math.floor(termW.value / ((termLook.value.tam || autoSize.value) * charW.value)) || cols.value
  const diff = room - cols.value
  return (view.value?.screen || []).map((l) => {
    const rule = RULE.test(l.t), box = BOX.test(l.t)
    let text = l.t
    if (!box && diff && (rule || text.length >= cols.value - 4)) {
      const run = (text.match(rule ? /─+/g : /(?<=\S) {3,}(?=\S)|^ {30,}(?=\S)/g) || []).sort((a, b) => b.length - a.length)[0]
      if (run) text = text.replace(run, (rule ? '─' : ' ').repeat(Math.max(2, run.length + diff)))
    }
    const pad = !box && !rule && text.length > room ? text.match(/^\s*(?:[-•*⏺●○❯✻※]\s+|\d+\.\s+)?/)[0].length : 0
    return { t: text, dim: l.dim, rule, box, style: pad && pad < room / 2 ? { paddingLeft: pad + 'ch', textIndent: -pad + 'ch' } : null }
  })
})
const termVars = computed(() => {
  const size = termLook.value.tam || autoSize.value
  const th = TERM_THEMES.find(([k]) => k === termLook.value.tema) || TERM_THEMES[0]
  const f = TERM_FONTS.find(([k]) => k === termLook.value.fonte) || TERM_FONTS[0]
  return { '--tb': th[2], '--tf': th[3], '--ta': th[4], '--tff': f[1], '--tfs': size + 'px', '--tlh': Math.round(size * 1.5) + 'px' }
})
// tabela ou caixa desenhada: quebrar a linha desmonta o desenho; essas linhas rolam para o lado
const BOX = /^\s*[│┃┌┐└┘├┤┬┴┼]/ // só quem começa com a borda: a barra de status usa │ como separador
const closeLook = (e) => { if (!e.target.closest('.term-look, .term-aa')) lookOpen.value = false }
const escLook = (e) => { if (e.key === 'Escape') { lookOpen.value = false; e.preventDefault() } }
watch(lookOpen, (o) => {
  const f = o ? 'addEventListener' : 'removeEventListener'
  document[f]('pointerdown', closeLook)
  document[f]('keydown', escLook)
})
onBeforeUnmount(() => { document.removeEventListener('pointerdown', closeLook); document.removeEventListener('keydown', escLook) })
const bump = (d) => { const cur = termLook.value.tam || Math.round(autoSize.value); termLook.value.tam = Math.min(20, Math.max(8, cur + d)) }
const PROPOSAL = ['texto', 'proximo', 'circulo', 'contexto', 'fechamento']
// Acompanhar de perto: o diálogo liga/ajusta; a faixa mostra o que falta e para na hora
const perto = computed(() => props.session.deperto)
const pertoOpen = ref(false)
const stopping = ref(false)
const left = (m) => (m >= 60 ? `${Math.floor(m / 60)} h${m % 60 ? ` ${m % 60} min` : ''}` : `${m} min`)
// qualquer troca para um modo que age acende (menu, De perto ligando ou acabando); Ignorar não
watch([() => props.session.sessionId, mode], ([id, m], [was, old]) => { changed.value = id === was && !['fora', 'ignorada', 'auto'].includes(m) }) // outra sessão: apaga
const pertoDone = (msg) => { pertoOpen.value = false; note.value = msg }
async function stopPerto() {
  stopping.value = true
  try { await post('/api/deperto', { sessionId: props.session.sessionId, parar: true }); note.value = t('Stopped watching closely. Back to the previous level.') } catch (e) { note.value = e.message } finally { stopping.value = false }
}
const FIM_ITEMS = (f) => [f.testes && t('Tests'), f.loop && t('Validation loop · {clean}, max {max}', { clean: tn(f.loop.limpos, '{n} clean run', '{n} clean runs'), max: f.loop.max }), f.design && t('Design · frontend-design'), f.clareza && t('Clarity · product-designer')].filter(Boolean)
const home = (cwd) => (cwd || '').replace(/^\/Users\/[^/]+/, '~')
</script>

<template>
  <div class="spage" role="dialog" aria-modal="true" :aria-label="t('Session {name}', { name: session.name })">
    <header class="sp-head">
      <button type="button" class="close back" :aria-label="t('Back')" @click="emit('close')">
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" style="stroke: var(--ink)" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 6l-6 6 6 6" /></svg>
      </button>
      <h1 class="sp-name">{{ session.name }}</h1>
      <span ref="modeWrap" class="mode-wrap">
        <button type="button" class="mode-pill" :class="mode" :aria-expanded="modeOpen" aria-haspopup="true" :aria-label="t('Jarbas mode in this session: {mode}', { mode: modeLabel })" @click="toggleMode">
          <i v-if="mode === 'perto'" class="mode-dot" aria-hidden="true"></i>{{ modeLabel }}
          <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M6 9l6 6 6-6" /></svg>
        </button>
        <div v-if="modeOpen" class="mode-menu" :class="{ wide: helpOpen }" :style="{ '--mt': menuTop + 'px' }" role="group" :aria-label="t('Jarbas mode in this session')">
          <p v-if="session.scope === 'ignorada'" class="mono mode-note">{{ t('Ignored folder: Jarbas does not touch it.') }}</p>
          <template v-else>
            <p v-if="level === 'fora' && !dona" class="mono mode-note">{{ t('Ignored: Jarbas does not read or notify. Pick a level to bring it back.') }}</p>
            <button v-for="[k, lb, hint] in LEVELS" :key="k" type="button" class="mode-opt" :aria-pressed="mode === k" :disabled="!canAnswer || !!perto || dona" @click="setLevel(k)"><span class="rd" aria-hidden="true"></span><b>{{ lb }}</b><small>{{ hint }}</small></button>
            <button type="button" class="mode-opt" :aria-pressed="mode === 'perto'" :disabled="!canAnswer || dona" @click="pickPerto"><span class="rd" aria-hidden="true"></span><b>{{ t('Close watch') }}</b><small>{{ perto ? t('{time} left · adjust or stop', { time: left(perto.restanteMin) }) : t('Answers every stop right away, for a while') }}</small></button>
            <button type="button" class="mode-opt" :aria-pressed="mode === 'auto'" :disabled="!canAnswer" @click="emit('mission', session)"><span class="rd" aria-hidden="true"></span><b>{{ t('Autonomous') }}</b><small>{{ missao ? t('This session already has a mission: open it') : t('Takes over this session and carries it to the end') }}</small></button>
          </template>
          <hr />
          <p class="mono mode-note">{{ t('Commit, push, deploy and delete stay with you.') }}</p>
          <div class="mode-foot">
            <button type="button" class="linkish" :aria-expanded="helpOpen" @click="helpOpen = !helpOpen">{{ t('What is the difference?') }}</button>
            <button v-if="mode === 'avisa' || mode === 'age'" type="button" class="linkish" :disabled="!canAnswer" @click="setLevel('fora')">{{ t('Ignore this session') }}</button>
          </div>
          <table v-if="helpOpen" class="mode-help">
            <thead><tr><th></th><th>{{ t('Watch') }}</th><th>{{ t('Act') }}</th><th>{{ t('Close watch') }}</th></tr></thead>
            <tbody><tr v-for="[row, ...cols] in MODE_HELP" :key="row"><th>{{ row }}</th><td v-for="(c, i) in cols" :key="i">{{ c }}</td></tr></tbody>
          </table>
        </div>
      </span>
      <button type="button" class="btn sm reeval-btn" :class="changed ? 'rec pulse' : 'text'" :disabled="!canAnswer || reevalBusy" :aria-busy="reevalBusy" :title="changed ? t('This stop was read in the previous mode. Reevaluate so it acts on it.') : ''" @click="reevaluate"><span v-if="reevalBusy" class="rl-spin" aria-hidden="true"></span>{{ reevalBusy ? t('Rereading…') : t('Reevaluate') }}</button>
      <span class="tag" :class="{ quiet: session.state !== 'espera' }">{{ session.apiWait ? t('waiting for the API') : STATE_LABEL[session.state] }}</span>
      <span class="mono sp-where">{{ home(session.cwd) }}<template v-if="view?.branch"> · {{ view.branch }}</template><template v-if="session.since"> · {{ ago(session.since) }}</template></span>
      <span class="sp-tools">
        <button type="button" class="btn text sm" :disabled="!canAnswer" @click="focusTerm">{{ t('Open in terminal') }}</button>
        <button type="button" class="btn text sm" @click="emit('ask', session.sessionId)">{{ t('Ask Jarbas') }}</button>
      </span>
    </header>
    <section v-if="perto" class="perto-band" :aria-label="t('Watching closely')">
      <span class="mono perto-on"><i aria-hidden="true"></i>{{ t('CLOSELY') }}</span>
      <span class="perto-txt">{{ perto.concluir ? t('until done') + ' · ' : '' }}{{ t('{time} left', { time: left(perto.restanteMin) }) }}<span class="mono"> · {{ t('until {time}', { time: clock(perto.ate) }) }} · {{ tn(perto.respostas, '{n} answer', '{n} answers') }} · {{ tn(perto.retomadas, '{n} resume', '{n} resumes') }}{{ perto.enviado ? ' · ' + t('end requests sent') : '' }}</span></span>
      <span class="perto-acts">
        <button type="button" class="btn text sm" :disabled="!canAnswer" @click="pertoOpen = true">{{ t('Adjust') }}</button>
        <button type="button" class="btn text sm" :disabled="!canAnswer || stopping" @click="stopPerto">{{ stopping ? t('Stopping…') : t('Stop') }}</button>
      </span>
    </section>
    <p v-if="pending?.login?.doing" class="mono note sp-note" role="status">{{ pending.login.doing }}…</p>
    <p v-if="note" class="mono note sp-note" role="status">{{ note }}</p>

    <div class="sp-seg" role="tablist" :aria-label="t('Session parts')">
      <button v-for="[k, lb] in [['agora', t('Now')], ['acoes', t('Actions')], ['objetivo', t('Goal')]]" :key="k" type="button" role="tab" :aria-selected="pane === k" :class="{ on: pane === k }" @click="pane = k">{{ lb }}</button>
    </div>

    <main class="sp-main">
      <section class="sp-left">
        <section v-if="pending" class="you-bar" :class="{ hide: pane !== 'agora' }" :aria-label="t('Waiting for you')">
          <span class="mono you-tag">{{ t('WITH YOU') }}</span>
          <p class="you-q">{{ pending.question }}<small v-if="PROPOSAL.includes(pending.source) && pending.proposal" class="mono">{{ t('Jarbas proposes: “{text}”', { text: pending.proposal }) }}</small><small v-else-if="pending.context" class="mono">{{ pending.context }}</small></p>
          <span class="you-acts">
            <template v-if="pending.proposal && PROPOSAL.includes(pending.source)">
              <button v-if="draft === null" type="button" class="btn rec" :class="{ armed: armado === pending.proposal }" :disabled="!!why || sending || trocou" :title="why" @click="sendProposta(pending)">{{ sending ? t('Sending…') : armado === pending.proposal ? t('Click again to confirm') : t('Send') }}</button>
              <button type="button" class="btn ghost" :disabled="!!why || sending" @click="draft === null ? escrever(pending.proposal) : mostrar()">{{ t('Edit') }}</button>
            </template>
            <button v-else type="button" class="btn rec" @click="emit('explain', pending)">{{ t('Answer') }}</button>
          </span>
        </section>
        <div class="term" :data-tema="termLook.tema === 'app' ? null : 'jarbas'" :class="['t-' + termLook.tema, { hide: pane !== 'agora', typing, full }]" :style="termVars" @focusout="(e) => { if (!e.currentTarget.contains(e.relatedTarget)) stopTyping() }">
          <div v-if="full" class="term-top">
            <button type="button" class="term-back" :aria-label="t('Close full screen')" @pointerdown.prevent @click="closeFull">
              <svg width="10" height="16" viewBox="0 0 10 16" aria-hidden="true"><path d="M8 1.5 1.8 8 8 14.5" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" /></svg>
            </button>
            <span class="term-name">{{ session.name }}</span>
          </div>
          <div class="term-head">
            <span class="term-dot" :style="{ background: session.state === 'espera' ? 'var(--orange)' : session.state === 'trabalhando' ? 'var(--tm-green)' : 'var(--term-dim)' }"></span>
            <span class="mono">{{ t('terminal · live') }} · {{ session.apiWait ? t('waiting for the API') : STATE_LABEL[session.state] }}</span>
            <template v-if="typing">
              <span class="mono term-on">{{ t('● typing') }}<span class="term-on-long"> · {{ t('every key goes to the session') }}</span></span>
              <button type="button" class="term-btn on" @pointerdown.prevent @click="stopTyping">{{ t('Stop') }}<span class="term-on-long"> {{ t('typing') }}</span></button>
            </template>
            <button v-else type="button" class="term-btn" :disabled="!canAnswer" :title="canAnswer ? t('Type straight into the session terminal') : t('Only the owner of this machine types from the app.')" @click="startTyping">
              <svg width="14" height="10" viewBox="0 0 14 10" aria-hidden="true"><rect x="0.6" y="0.6" width="12.8" height="8.8" rx="1.6" fill="none" stroke="currentColor" stroke-width="1.1" /><path d="M3 3.5h1M6 3.5h1M9 3.5h1M4 6.5h6" stroke="currentColor" stroke-width="1.1" /></svg>
              {{ t('Type') }}
            </button>
            <button type="button" class="term-btn term-aa" :aria-expanded="lookOpen" :aria-label="t('Terminal appearance')" :title="t('Terminal appearance')" @click="lookOpen = !lookOpen">
              <svg width="15" height="15" viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="6.4" fill="none" stroke="currentColor" stroke-width="1.3" /><path d="M8 1.6a6.4 6.4 0 0 1 0 12.8z" fill="currentColor" /></svg>
            </button>
            <div v-if="lookOpen" class="term-look" role="dialog" :aria-label="t('Terminal appearance')">
              <span class="tl-lab">{{ t('Theme') }}</span>
              <div class="tl-themes">
                <button v-for="[k, lb, bg, fg, ac] in TERM_THEMES" :key="k" type="button" :data-tema="k === 'app' ? temaApp : null" :aria-pressed="termLook.tema === k" :style="{ background: bg, color: fg }" @click="termLook.tema = k">
                  <span class="tl-sample" aria-hidden="true"><i :style="{ color: ac }">❯</i> git status</span>
                  <span class="tl-name">{{ t(lb) }}</span>
                </button>
              </div>
              <label class="tl-lab" for="tl-font">{{ t('Font') }}</label>
              <select id="tl-font" v-model="termLook.fonte">
                <option v-for="[k, css] in TERM_FONTS" :key="k" :value="k" :style="{ fontFamily: css }">{{ k }}</option>
              </select>
              <span class="tl-lab">{{ t('Size') }}</span>
              <div class="tl-size">
                <button type="button" :aria-label="t('Smaller')" @click="bump(-1)">A−</button>
                <span class="mono">{{ termLook.tam ? termLook.tam + ' px' : t('auto') }}</span>
                <button type="button" :aria-label="t('Bigger')" @click="bump(1)">A+</button>
                <button v-if="termLook.tam" type="button" class="linkish" @click="termLook.tam = 0">{{ t('auto') }}</button>
              </div>
            </div>
          </div>
          <input v-if="canAnswer" ref="keyIn" class="term-in" :aria-label="t('Keys for the session terminal')" autocomplete="off" autocorrect="off" autocapitalize="off" spellcheck="false" enterkeyhint="send" @keydown="onKey" @input="onInput" />
          <div ref="termEl" class="term-body mono" :data-tema="TERM_LIGHT.includes(termLook.tema) ? 'github' : null" :title="full ? '' : t('Tap to open full screen')" @click="tapTerm">
            <template v-if="view?.screen?.length">
              <div v-for="(l, i) in lines" :key="i" class="tl" :style="l.style" :class="{ dim: l.dim, rule: l.rule, box: l.box, mark: /^\s*[❯⏺●✻※*]\s/.test(l.t) }">{{ l.t || ' ' }}<span v-if="typing && i === caretAt" class="caret"></span></div>
            </template>
            <p v-else-if="view" class="tl dim">{{ t('Could not find this session’s terminal (it must be in Rex or tmux).') }}</p>
            <p v-else class="tl dim">{{ loadErr || t('Reading the terminal…') }}</p>
          </div>
          <div v-if="typing" class="keybar" data-livre>
            <button v-for="[k, lb] in KEYBAR" :key="k" type="button" class="mono" :class="{ go: k === 'enter' }" @pointerdown.prevent @click="queue({ key: k })">{{ lb }}</button>
          </div>
        </div>
        <p v-if="typing" class="mono term-hint" :class="{ hide: pane !== 'agora' }">
          <span>{{ t('Enter sends · Esc interrupts Claude · ⇧Tab changes the mode · ⌃C cancels · Jarbas does not type here meanwhile') }}</span>
          <span>{{ t('to leave: click outside or “Stop typing”') }}</span>
        </p>

        <div class="sp-acts" :class="{ hide: pane !== 'acoes', shut: !actsOpen }">
          <button type="button" class="fold mono" :aria-expanded="actsOpen" @click="actsOpen = !actsOpen">
            <span>{{ t('LATEST ACTIONS') }}<template v-if="!actsOpen && actions[0]"> · {{ clock(actions[0].at) }} {{ actions[0].text }}</template></span>
            <span>{{ actsOpen ? t('close ▾') : t('see {n} ▸', { n: view?.actions?.length || 0 }) }}</span>
          </button>
          <div v-for="(a, i) in actions" :key="i + a.at" class="act" :class="{ you: a.kind === 'você', idle: a.idle }">
            <span class="mono act-at">{{ clock(a.at) }}</span>
            <span v-if="a.from" class="mono act-kind act-from" :class="'tm-' + a.color" :title="a.from">@{{ a.from }}</span>
            <span v-else class="mono act-kind">{{ ICON[a.kind] || '·' }} {{ a.kind }}</span>
            <span class="act-text">{{ a.text }}</span>
          </div>
          <p v-if="view && !actions.length" class="mono">{{ t('Nothing in the transcript yet.') }}</p>
          <button v-if="(view?.actions?.length || 0) > 10" type="button" class="link left" @click="allActions = !allActions">{{ allActions ? t('Show less') : t('Show more') }}</button>
        </div>
      </section>

      <aside class="sp-right">
        <div :class="{ hide: pane !== 'objetivo' }" class="sp-stack">
          <GoalPanel :item="session" :can-answer="canAnswer" :show-auto="false" compact />
          <section v-if="perto" class="block perto-fim" aria-labelledby="sp-fim">
            <h3 id="sp-fim" class="eyebrow">{{ t('At the end, Jarbas asks for') }}</h3>
            <ol v-if="FIM_ITEMS(perto.fim).length" class="perto-list">
              <li v-for="(it, i) in FIM_ITEMS(perto.fim)" :key="it"><span class="mono">{{ i + 1 }}</span>{{ it }}<span class="mono perto-st">{{ perto.enviado ? t('requested') : t('when only your part is left') }}</span></li>
            </ol>
            <p v-else class="mono note">{{ t('Nothing. When only your part is left, Jarbas stops pushing.') }}</p>
            <h3 class="eyebrow">{{ t('What Jarbas did up close') }}</h3>
            <div v-for="(l, i) in perto.log" :key="i + l.at" class="act">
              <span class="mono act-at">{{ clock(l.at) }}</span>
              <span class="act-text">{{ l.txt }}</span>
            </div>
          </section>
        </div>
        <div :class="{ hide: pane !== 'agora' }" class="sp-stack">
          <section class="block nudges" aria-labelledby="sp-move">
            <h3 id="sp-move" class="eyebrow">{{ t('Get it moving') }}</h3>
            <form v-if="draft !== null" class="goal-edit" @submit.prevent="send(draft)">
              <textarea ref="draftEl" v-model="draft" :readonly="sending" rows="4" maxlength="2000" :aria-label="t('Text for the session')"></textarea>
              <div class="goal-edit-actions">
                <button type="submit" class="btn rec" :disabled="!draft.trim() || !!why || sending">{{ sending ? t('Sending…') : t('Send') }}</button>
                <button type="button" class="btn text" :disabled="sending" @click="draft = null">{{ t('Cancel') }}</button>
              </div>
            </form>
            <template v-else>
              <div class="chips">
                <button v-for="n in nudges" :key="n.key" type="button" class="chip-btn" :disabled="!!why" :title="n.hint" @click="escrever(n.text)">{{ n.title }}</button>
                <button type="button" class="chip-btn" :disabled="!canAnswer || validation?.status === 'rodando'" :title="view?.browserOn === false ? t('Turn on the Jarbas extension in Chrome to use this') : t('Opens the session’s app in Chrome, checks the goal and brings back a screenshot')" @click="validateNow">{{ t('Validate in the browser') }}</button>
              </div>
            </template>
            <p v-if="sentOk" class="mono note ok" role="status">{{ sentOk }}</p>
            <p v-else-if="why" class="mono note">{{ why }}</p>
          </section>

          <section v-if="validation" class="block valid" aria-labelledby="sp-valid">
            <h3 id="sp-valid" class="eyebrow">{{ t('Validation in the browser') }}</h3>
            <p class="mono note">{{ clock(validation.at) }} · {{ validation.url }}</p>
            <p class="valid-verdict" :class="validation.status" role="status">{{ VERDICT[validation.status] || validation.status }}</p>
            <p v-if="validation.status === 'rodando'" class="mono note">{{ t('A QA session is browsing the app in tabs of the “Jarbas” group, in the background. It takes 1 to 3 min.') }}</p>
            <p v-if="validation.resumo" class="valid-sum">{{ validation.resumo }}</p>
            <ul v-if="validation.problemas?.length" class="valid-list">
              <li v-for="(p, i) in validation.problemas" :key="i">{{ p.o_que }} <span class="mono">· {{ p.onde }}</span></li>
            </ul>
            <p v-if="validation.error" class="mono note err">{{ validation.error }}</p>
            <img v-if="shotImg && validation.shot" :src="'data:image/jpeg;base64,' + shotImg" :alt="t('Screenshot of the validated screen')" class="valid-shot" />
            <button v-if="validation.problemas?.length" type="button" class="btn text" :disabled="!!why" :title="why" @click="escrever(draft?.trim() ? `${draft}\n\n${problemsText(validation)}` : problemsText(validation))">{{ t('Send the problems to the session') }}</button>
          </section>
        </div>

        <div :class="{ hide: pane !== 'objetivo' }" class="sp-stack">
          <section class="block" aria-labelledby="sp-rules">
            <h3 id="sp-rules" class="eyebrow rl-eyebrow"><span>{{ t('Rules that apply here') }}</span><span class="mono">{{ (session.rules ?? []).length || '' }}</span></h3>
            <RulesPanel :rules="regras" :sessions="sessions" :can-answer="canAnswer" :session="session" />
            <p class="mono note">{{ t('All of them live in Settings → Rules.') }}</p>
          </section>
          <section v-if="decided.length" class="block">
            <h3 class="eyebrow">{{ t('Jarbas in this session today') }}</h3>
            <div v-for="d in decided" :key="d.at" class="act">
              <span class="mono act-at">{{ clock(d.at) }}</span>
              <span class="act-text">{{ d.mode === 'sombra' ? t('Would have answered “{answer}”', { answer: d.answer }) : d.gaveUp ? t('Gave up resuming') : d.what === 'login' ? (d.ok ? t('Logged in to {host} and told the session', { host: d.host }) : t('Could not log in to {host}: {error}', { host: d.host, error: d.error })) : d.ok ? t(d.what === 'answer' ? 'Answered on its own “{answer}”' : d.what === 'devolutiva' ? 'Told the session the goal stopped moving' : d.what === 'nudge' ? 'Sent the next step “{answer}”' : 'Resumed with “{answer}”', { answer: d.answer }) : t('Could not type: {error}', { error: d.error }) }}</span>
            </div>
          </section>
        </div>
      </aside>
    </main>
    <DePertoDialog v-if="pertoOpen" :session="session" :can-answer="canAnswer" @close="pertoOpen = false" @done="pertoDone" />
  </div>
</template>

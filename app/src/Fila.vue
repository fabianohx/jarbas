<script>
import { reactive } from 'vue'

// pergunta → o que você está respondendo nela: { texto, original } ou { respostas }. Existir quer dizer que você assumiu.
// É o único lugar: vive aqui trocando de pergunta, saindo da tela e nos 5 s do Desfazer; some quando a resposta entra ou no Cancelar.
const rascunhos = reactive(new Map())
</script>

<script setup>
// "Precisa de você": uma decisão por vez. A barra de cima é a fila (clique num traço para pular para ela);
// responder ou pular avança. Opção arriscada pede segundo clique, e o envio espera 5 s para dar tempo de desfazer.
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import CartaoMissao from './CartaoMissao.vue'
import GoalPanel from './GoalPanel.vue'
import Permissao from './Permissao.vue'
import { tituloPermissao } from './missoes.js'
import { avisa, post, previewLabel } from './api.js'
import { locale, t, tn } from './i18n.js'

const hm = (iso) => new Date(iso).toLocaleTimeString(locale(), { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })

const props = defineProps({
  subiu: Boolean, // um cartão de bot saiu de cima e a fila mudou de lugar
  pending: { type: Array, required: true },
  canAnswer: Boolean,
  active: Boolean, // a tela está à vista: o teclado vale
  ago: { type: Function, required: true },
  blocked: { type: Function, required: true },
  reply: { type: Function, required: true }, // (p, body) → { ok, text }
  autoLeft: { type: Function, required: true },
  cancelAuto: { type: Function, required: true },
  hideClose: { type: Function, required: true },
  sendLabel: { type: Object, required: true },
  focus: { type: Object, default: null }, // { id, n }: abrir a pendência dessa sessão
  noTerminal: { type: Set, default: () => new Set() }, // sessões esperando no terminal
})
const emit = defineEmits(['open-session', 'open-mission', 'teclado', 'leva'])

const UNDO_S = 5
const qkey = (p) => p.key ?? p.sessionId + '|' + p.since // cartão de missão traz a sua chave (cartoes())
const byKey = computed(() => new Map(props.pending.map((p) => [qkey(p), p])))

// a ordem é uma foto: pergunta nova entra no fim, nunca na frente da que está na tela
const order = ref([])
const sent = ref(new Set()) // mandadas nesta visita: ficam apagadas na barra
const queued = ref(null) // { key, p, body, said, left }: espera os 5 s do Desfazer
const curKey = ref(null)
const isOpen = (k) => byKey.value.has(k) && !sent.value.has(k) && queued.value?.key !== k
const openKeys = computed(() => order.value.filter(isOpen))

let cardName = '' // de quem é o cartão na tela
let dispensada = '' // esta sai porque você dispensou
let mudoDe = '' // a pergunta que saiu: se for ela que voltou, as teclas são dela mesmo
let mudo = '' // teclas sem efeito até um clique, uma seta ou Esc
const noCartao = () => document.activeElement?.closest?.('.fq-item') && document.activeElement
const mexendo = () => !!(noCartao() || armed.value || temAlgo(rascunhos.get(curKey.value))) // você já está nesta pergunta
function sync() {
  const m = byKey.value
  let o = order.value.filter((k) => m.has(k) || sent.value.has(k))
  for (const k of m.keys()) if (!o.includes(k)) o.push(k)
  if (!m.size && !queued.value) { o = []; sent.value = new Set() } // fila zerou: recomeça limpa
  order.value = o
  if (!curKey.value || !isOpen(curKey.value)) {
    // a pergunta saiu sozinha com você nela (resposta começada ou foco no cartão): o que ainda vem do teclado era para ela
    if (cardName && !m.has(curKey.value) && !sent.value.has(curKey.value)) {
      if (curKey.value !== dispensada && mexendo()) [mudo, mudoDe] = [cardName, curKey.value]
    }
    const was = order.value.indexOf(curKey.value)
    curKey.value = order.value.slice(Math.max(0, was)).find(isOpen) ?? openKeys.value[0] ?? null
  }
}
watch(byKey, sync, { immediate: true })

const cartao = ref(null)
function respondido(k) { sent.value = new Set([...sent.value, k]); sync() }
const cur = computed(() => (curKey.value ? byKey.value.get(curKey.value) ?? null : null))
watch(cur, (p) => { if (p) cardName = p.name }, { immediate: true, flush: 'post' })
const pos = computed(() => order.value.indexOf(curKey.value) + 1)
const left = computed(() => Math.max(0, openKeys.value.length - (cur.value ? 1 : 0)))
const all = computed(() => order.value.filter((k) => byKey.value.has(k)).map((k) => ({ k, p: byKey.value.get(k) })))

// por item: opção armada (arriscada, espera o 2º clique), escrever, detalhes, retorno
const armed = ref('')
const meu = computed(() => rascunhos.get(curKey.value))
const writing = computed(() => meu.value?.texto !== undefined)
const draft = computed({ get: () => meu.value?.texto ?? '', set: (v) => { if (meu.value) meu.value.texto = v } })
const draftEl = ref(null)
const more = ref(false)
const listOpen = ref(false)
const note = ref(null) // { ok, text }
const busy = ref('')
function reset() {
  armed.value = ''
  more.value = false
  note.value = null
}
// depois de trocar de pergunta, um toque duplo não pode responder a próxima sem ler
let lockedUntil = 0
const locked = () => props.subiu || Date.now() < lockedUntil

function go(k) {
  if (!isOpen(k)) return
  curKey.value = k
  listOpen.value = false
}
function step(dir) {
  const ks = openKeys.value
  if (ks.length < 2) return
  const i = order.value.indexOf(curKey.value)
  const ring = dir > 0 ? [...order.value.slice(i + 1), ...order.value.slice(0, i)] : [...order.value.slice(0, i)].reverse().concat([...order.value.slice(i + 1)].reverse())
  curKey.value = ring.find(isOpen) ?? curKey.value
}
watch(() => props.focus, (f) => {
  const k = f && order.value.find((x) => isOpen(x) && byKey.value.get(x)?.sessionId === f.id)
  if (k) curKey.value = k
})

// quem o Jarbas escolheria; o Claude aparece só quando pensa diferente
const primary = (p) => p.options.find((o) => p.rule?.label && o.label === p.rule.answer) ?? p.options.find((o) => o.label === p.jarbas?.choice) ?? p.options.find((o) => o.recommended) ?? p.options[0]
const isJarbas = (p, o) => o === primary(p)
const isClaude = (p, o) => o.recommended && o !== primary(p)

// diálogo com várias perguntas ou várias respostas: já vem marcado o que o Jarbas escolheria; você confere e manda uma vez
const suggest = (p) => (p.questions || []).map((q) => {
  const mine = q.options.filter((o) => o.label === p.jarbas?.choice)
  const recs = q.options.filter((o) => o.recommended)
  const pick = q.multi ? [...new Set([...recs, ...mine])] : (mine.length ? mine : recs).slice(0, 1)
  return pick.map((o) => o.label)
})
const picks = computed(() => meu.value?.respostas ?? suggest(cur.value || {}).map((labels) => ({ labels, text: '' }))) // [{ labels: [], text: '' }] por pergunta
const inicial = (p) => (p.options?.length ? '' : p.proposal || '')
const temAlgo = (r) => !!r && (!!r.respostas || !!r.texto.trim())
function larga(k) { // saiu da pergunta sem mudar nada: não há o que guardar
  const r = rascunhos.get(k)
  if (r && (!temAlgo(r) || r.texto === r.original && !r.respostas)) rascunhos.delete(k)
}
const desiste = () => rascunhos.delete(curKey.value)
watch(curKey, (k, antes) => { larga(antes); reset(); lockedUntil = Date.now() + 600; if (k === mudoDe) mudo = ''; if (mudo) note.value = { ok: false, text: t(props.pending.some((p) => p.sessionId === mudoDe.split('|')[0]) ? '{name} changed the question. Click, or press an arrow or Esc, to use the keys again.' : 'The question from {name} left the queue. Click, or press an arrow or Esc, to use the keys again.', { name: mudo }) } })
const fala = () => { mudo = '' }
const has = (qi, label) => picks.value[qi]?.labels.includes(label)
function resposta(qi) { // a primeira mudança sua transforma a sugestão em rascunho
  if (!meu.value) rascunhos.set(curKey.value, { respostas: picks.value.map((a) => ({ labels: [...a.labels], text: a.text })) })
  return meu.value.respostas[qi]
}
function pick(qi, label, multi) {
  const a = resposta(qi)
  if (multi) a.labels = a.labels.includes(label) ? a.labels.filter((x) => x !== label) : [...a.labels, label]
  else { a.labels = [label]; a.text = '' }
}
function typed(qi, multi, text) {
  const a = resposta(qi)
  a.text = text
  if (!multi && text.trim()) a.labels = []
}
const said = (p) => picks.value.map((a, i) => [...p.questions[i].options.filter((o) => a.labels.includes(o.label)).map((o) => o.label), ...(a.text.trim() ? [a.text.trim()] : [])].join(', '))
const dialogReady = (p) => picks.value.length === p.questions.length && said(p).every(Boolean)
function sendDialog(p) {
  if (props.blocked(p) || locked() || !dialogReady(p)) return
  queue(p, { answers: picks.value.map((a) => ({ labels: [...a.labels], text: a.text.trim() })) }, said(p).join(' · '))
}
const RISK = computed(() => ({ apaga: t('deletes for good'), producao: t('goes to production'), remoto: t('leaves this machine') }))
const riskOf = (p) => (p.options?.length ? primary(p)?.risk : p.risk) || ''
const sendText = (p) => (p.yours || !props.sendLabel[p.source] ? t('Send this answer') : props.sendLabel[p.source])
const cols = (p) => Math.min(p.options.length, p.options.length === 4 ? 2 : 3)

function choose(p, o) {
  if (props.blocked(p) || locked()) return
  if (o.risk && armed.value !== o.label) return (armed.value = o.label)
  queue(p, { label: o.label }, o.label)
}
const PROPOSAL = 'proposta' // armed guarda o label da opção ou isto
// a mesma pergunta foi relida (Reavaliar) e o texto mudou: a confirmação era do outro, e um clique a caminho também
watch(() => cur.value && JSON.stringify([qkey(cur.value), cur.value.question, cur.value.proposal, cur.value.risk, (cur.value.options || []).map((o) => [o.label, o.effect, o.risk])]), () => {
  armed.value = ''
  lockedUntil = Math.max(lockedUntil, Date.now() + 600)
})
function sendProposal(p) {
  if (props.blocked(p) || !p.proposal || locked()) return
  if (p.risk && armed.value !== PROPOSAL) return (armed.value = PROPOSAL)
  queue(p, { text: p.proposal }, p.proposal)
}
function sendDraft(p) {
  if (locked()) return // a pergunta seguinte já abre com o texto guardado: o 2º clique não o manda
  const text = draft.value.trim()
  if (text) queue(p, { text }, text)
}
async function write(p) {
  if (props.blocked(p)) return
  rascunhos.set(qkey(p), { texto: inicial(p), original: inicial(p) })
  await nextTick()
  draftEl.value?.focus()
}

// mandar: espera 5 s (Desfazer), depois envia; outra resposta nesse meio manda a anterior na hora
let tick
function queue(p, body, said) {
  if (queued.value) flush()
  queued.value = { key: qkey(p), p, body, said, left: UNDO_S }
  clearInterval(tick)
  tick = setInterval(() => { if (queued.value && --queued.value.left <= 0) flush() }, 1000)
  sync()
}
async function flush() {
  const q = queued.value
  if (!q) return
  clearInterval(tick)
  queued.value = null
  sent.value = new Set([...sent.value, q.key])
  const res = await props.reply(q.p, q.body)
  if (res?.ok) { rascunhos.delete(q.key); return }
  const text = res?.text || t("Couldn't send.")
  sent.value = new Set([...sent.value].filter((k) => k !== q.key))
  sync()
  const nesta = curKey.value !== q.key && mexendo()
  const deQuem = t('The answer to {name} was not sent: {error}', { name: q.p.name, error: text })
  if (saiu || nesta || !isOpen(q.key)) return avisa(deQuem) // não troca a pergunta em que você está, nem volta para uma que já saiu
  curKey.value = q.key
  await nextTick()
  note.value = { ok: false, text }
  avisa(text, deQuem) // outra tela por cima (Ajustes, a sessão): o motivo aparece nela
  await nextTick()
  noteEl.value?.scrollIntoView({ block: 'center' }) // no celular ele nasce abaixo da dobra, e o cartão volta sem explicar
}
// começou a editar ou mandou a sua (que ainda espera o Desfazer): a automática não pode sair antes
const minha = computed(() => props.pending.filter((p) => p.autoAt && (queued.value?.key === qkey(p) || rascunhos.has(qkey(p)))))
watch(() => minha.value.map((p) => qkey(p) + p.autoAt).join(), () => minha.value.forEach((p) => guard(() => props.cancelAuto(p, true))), { immediate: true })
const noteEl = ref(null)
let saiu = false
function undo() {
  const q = queued.value
  if (!q) return
  clearInterval(tick)
  queued.value = null
  sync()
  if (isOpen(q.key)) curKey.value = q.key // pode ter saído da fila nesses 5 s
}
const short = (s, n) => (s.length > n ? s.slice(0, n - 1) + '…' : s)
// nome da sessão: cor fixa por nome (a mesma sessão tem sempre a mesma cor) e, no hover, a pasta principal
const hue = (name) => [...(name || '')].reduce((h, c) => (h * 31 + c.charCodeAt(0)) % 360, 7)
const home = (p) => (p || '').replace(/^\/Users\/[^/]+/, '~')
const mainPath = (p) => home(p.project?.root || p.cwd)

async function guard(fn) {
  try {
    await fn()
  } catch (e) {
    note.value = { ok: false, text: e.message }
  }
}
async function run(b, fn) {
  busy.value = b
  try {
    await guard(fn)
  } finally {
    busy.value = ''
  }
}
function reeval(p) {
  if (busy.value === 'r') return
  note.value = null
  return run('r', async () => {
    const r = await post('/api/reevaluate', { sessionId: p.sessionId }, { retry: true })
    if (cur.value && qkey(cur.value) === qkey(p)) note.value = { ok: true, text: r?.note || t('Rereading the session…') } // você já passou para outra: o recado não é dela
  })
}
function dismiss(p) {
  if (locked() || busy.value === 'd') return // o 2º toque dispensaria a seguinte sem ler
  dispensada = qkey(p)
  return run('d', async () => {
    try {
      await (p.source === 'fechamento' ? props.hideClose(p) : post('/api/goal', { sessionId: p.sessionId, hideCard: p.since }))
    } catch (e) {
      dispensada = ''
      throw e
    }
  })
}

function onKey(e) {
  if (!props.active || e.metaKey || e.ctrlKey || e.altKey) return
  if (e.target.closest?.('input, textarea, select, [contenteditable="true"], [role="dialog"]')) return
  const p = cur.value
  const k = e.key.toLowerCase()
  if (mudo) {
    if (!/^(arrow|escape$|tab$)/.test(k)) return
    fala()
  }
  if (p && meu.value && /^([1-9a-z]|enter)$/.test(k)) { // há resposta sua aberta: nenhuma letra age no cartão
    if (k === 'enter' && e.target !== document.body) return
    if (!p.questions) draftEl.value?.focus()
    else if (k === 'enter') sendDialog(p)
    else return
  } else if (k === 'arrowright' || k === 'j') step(1)
  else if (k === 'arrowleft' || k === 'k') step(-1)
  else if (!p || !props.canAnswer) return
  else if (p.mission) { // cartão de missão: só os números das respostas escritas; o resto pede toque
    if (!/^[1-9]$/.test(k) || e.repeat || locked() || !cartao.value?.tecla(+k)) return
  }
  else if (p.questions && k === 'enter' && e.target === document.body) sendDialog(p)
  else if (p.questions && /^[1-9]$/.test(k)) return
  else if (/^[1-9]$/.test(k) && p.options[+k - 1]) choose(p, p.options[+k - 1])
  else if (k === 'enter' && !p.options.length && p.proposal && e.target === document.body) sendProposal(p)
  else if (/^[erd]$/.test(k) && locked()) return
  else if (k === 'e' && !p.questions) write(p)
  else if (k === 'r') reeval(p)
  else if (k === 'd') dismiss(p)
  else if (k === 'o') more.value = !more.value
  else if (k === 'escape' && armed.value) armed.value = ''
  else return
  e.preventDefault()
}
const onHide = () => flush() // fechar ou trocar de app no meio dos 5 s: manda (o fetch leva keepalive)
onMounted(() => { window.addEventListener('keydown', onKey); window.addEventListener('pointerdown', fala); window.addEventListener('pagehide', onHide) })
onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKey)
  window.removeEventListener('pointerdown', fala)
  window.removeEventListener('pagehide', onHide)
  saiu = true
  larga(curKey.value)
  flush()
})
</script>

<template>
  <div class="fq">
    <template v-if="order.length">
      <div class="fq-bar" role="list" :aria-label="t('Queue')">
        <button v-for="(k, i) in order" :key="k" type="button" role="listitem" class="fq-seg"
                :class="{ cur: k === curKey, ok: !isOpen(k), risk: byKey.get(k) && riskOf(byKey.get(k)) }"
                :disabled="!isOpen(k)" :aria-current="k === curKey ? 'step' : null"
                :aria-label="byKey.get(k) ? `${i + 1}. ${byKey.get(k).name}: ${byKey.get(k).question}` : `${i + 1}`"
                :title="byKey.get(k) ? `${byKey.get(k).name}: ${byKey.get(k).question}` : ''" @click="go(k)"><i></i></button>
      </div>
      <div class="fq-meta mono">
        <span v-if="cur">{{ t('{n} of {total}', { n: pos, total: order.length }) }}</span>
        <span v-if="cur && left" class="fq-left">{{ tn(left, '{n} left', '{n} more left') }}</span>
        <span class="fq-sp"></span>
        <button v-if="all.length > 1" type="button" class="fq-pill" :aria-expanded="listOpen" @click="listOpen = !listOpen">{{ listOpen ? t('Hide list') : t('See all') }}</button>
      </div>
      <ul v-if="listOpen" class="fq-all">
        <li v-for="x in all" :key="x.k">
          <button type="button" :class="{ on: x.k === curKey }" :disabled="!isOpen(x.k)" @click="go(x.k)">
            <span class="mono fq-nm">{{ x.p.name }}</span><span class="fq-q">{{ x.p.question }}</span><span class="mono fq-age">{{ ago(x.p.since) }}</span>
          </button>
        </li>
      </ul>
    </template>

    <div v-if="!cur" class="fq-empty">
      <p class="fq-empty-t">{{ t('Nothing needs you.') }}</p>
    </div>

    <CartaoMissao v-else-if="cur.mission" ref="cartao" :key="curKey" :item="cur" :can-answer="canAnswer" :travado="subiu" :pular="openKeys.length > 1"
                  :no-terminal="noTerminal.has(cur.mission.sessionId)" :ago="ago" :hue="hue(cur.name)" :feito="respondido" @skip="step(1)"
                  @open="(id, aba) => emit('open-mission', id, aba)" @teclado="(id) => emit('teclado', id)" />

    <!-- key: cartão novo a cada pergunta, senão o foco do botão clicado passaria para o da seguinte -->
    <article v-else :key="curKey" class="fq-item" :aria-labelledby="`fq-q-${cur.sessionId}`">
      <div class="fq-who">
        <button type="button" class="mono fq-name" :style="{ '--h': hue(cur.name) }" :title="mainPath(cur)" :aria-label="t('Open the session') + ' ' + cur.name" @click="emit('open-session', cur.sessionId)">{{ cur.name }}</button>
        <span class="mono">{{ ago(cur.since) }}</span>
        <span v-if="riskOf(cur)" class="fq-tag risk">{{ RISK[riskOf(cur)] }}</span>
        <span v-else-if="cur.source === 'permissao'" class="fq-tag">{{ t('asks permission') }}</span>
        <span v-else-if="cur.why" class="fq-tag">{{ cur.why }}</span>
      </div>
      <h2 v-if="!cur.questions" :id="`fq-q-${cur.sessionId}`" class="fq-q-big">{{ cur.permissao ? tituloPermissao(cur.permissao) : cur.question }}</h2>
      <p v-if="cur.context && !cur.permissao" class="fq-ctx">{{ cur.context }}</p>
      <Permissao v-if="cur.permissao" :key="cur.permissao.id" :session-id="cur.sessionId" :perm="cur.permissao" :can-answer="canAnswer" :travado="subiu" />
      <p v-else-if="blocked(cur)" class="fq-note">{{ t('Answer in the terminal.') }} {{ blocked(cur) }}</p>

      <!-- bot da instrução: trabalhando, esperando, deixou com você ou a resposta dele -->
      <div v-if="cur.rule?.bot || (cur.rule && cur.source === 'proximo')" class="fq-bot" role="status">
        <p class="fq-bot-h">
          <span class="fq-chip jarbas">{{ cur.rule.bot ? '@' + cur.rule.bot : t('Your rule') }}</span>
          <span v-if="cur.rule.rodando" class="mono"><span class="fq-bot-spin" aria-hidden="true"></span>{{ t('working on it…') }}</span>
          <span v-else-if="cur.rule.espera" class="mono">{{ t('waiting: {why}', { why: cur.rule.espera }) }}</span>
          <span v-else-if="cur.rule.erro" class="mono">{{ t('could not finish: {error}', { error: cur.rule.erro }) }}</span>
          <span v-else-if="cur.rule.fica" class="mono">{{ t('left it with you: {why}', { why: cur.rule.fica }) }}</span>
          <span v-else class="mono">{{ cur.rule.sombra ? t('in shadow · would answer') : t('answers') }}</span>
        </p>
        <p v-if="cur.rule.nota" class="fq-bot-n">{{ cur.rule.nota }}</p>
        <p v-else-if="cur.source === 'proximo' && cur.rule.answer" class="fq-bot-n">{{ cur.rule.answer }}</p>
        <p v-if="cur.rule.motivo" class="mono fq-bot-why">{{ cur.rule.motivo }}</p>
      </div>

      <!-- escrever (outra resposta ou editar a proposta) -->
      <form v-if="writing" class="fq-write" @submit.prevent="sendDraft(cur)">
        <textarea ref="draftEl" v-model="draft" rows="4" maxlength="2000" :aria-label="t('Answer for {name}', { name: cur.name })" @keydown.meta.enter.prevent="sendDraft(cur)" @keydown.esc="desiste()"></textarea>
        <div class="fq-write-a">
          <button type="submit" class="btn rec" :disabled="!draft.trim()">{{ t('Send') }} <kbd class="mono">⌘↵</kbd></button>
          <button type="button" class="btn text" @click="desiste">{{ t('Cancel') }}</button>
        </div>
      </form>

      <!-- várias perguntas ou várias respostas: tudo num cartão, já marcado, e um envio -->
      <template v-else-if="cur.questions">
        <div class="fq-dlg">
          <fieldset v-for="(q, qi) in cur.questions" :key="qi" class="fq-dq">
            <legend :id="qi === 0 ? `fq-q-${cur.sessionId}` : null">{{ q.question }} <span class="mono">{{ q.multi ? t('several') : t('one') }}</span></legend>
            <div class="fq-drs">
              <label v-for="o in q.options" :key="o.label" class="fq-dr" :class="{ on: has(qi, o.label) }">
                <input :type="q.multi ? 'checkbox' : 'radio'" :name="`fq-d${qi}`" :checked="has(qi, o.label)" :disabled="!!blocked(cur)" @change="pick(qi, o.label, q.multi)" />
                <span class="fq-drt"><b>{{ o.label }}</b><small v-if="o.effect">{{ o.effect }}</small></span>
                <span v-if="suggest(cur)[qi]?.includes(o.label)" class="fq-chip jarbas">Jarbas</span>
                <span v-else-if="o.recommended" class="fq-chip">Claude</span>
              </label>
              <label v-if="q.options.length < 9" class="fq-dr" :class="{ on: picks[qi]?.text.trim() }">
                <input :type="q.multi ? 'checkbox' : 'radio'" :name="`fq-d${qi}`" :checked="!!picks[qi]?.text.trim()" tabindex="-1" disabled />
                <input v-if="picks[qi]" :value="picks[qi].text" class="fq-dt" maxlength="500" :placeholder="t('Other answer')" :aria-label="t('Other answer') + ': ' + q.question" :disabled="!!blocked(cur)" @input="typed(qi, q.multi, $event.target.value)" />
              </label>
            </div>
          </fieldset>
        </div>
        <div class="fq-send">
          <button type="button" class="btn rec" :disabled="!!blocked(cur) || !dialogReady(cur)" @click="sendDialog(cur)">{{ t('Send answers') }} <kbd class="mono">↵</kbd></button>
          <span class="mono fq-sum">{{ said(cur).filter(Boolean).join(' · ') }}</span>
        </div>
      </template>

      <!-- as respostas, lado a lado: um clique manda -->
      <div v-else-if="cur.options.length" class="fq-opts" :style="{ '--cols': cols(cur) }" role="group" :aria-label="t('Answers for {name}', { name: cur.name })">
        <button v-for="(o, i) in cur.options" :key="o.label" type="button" class="fq-opt"
                :class="{ jarbas: isJarbas(cur, o), armed: armed === o.label }" :disabled="!!blocked(cur)" @click="choose(cur, o)">
          <span class="fq-opt-h">
            <kbd class="mono fq-key">{{ i + 1 }}</kbd>
            <span v-if="isJarbas(cur, o)" class="fq-chip jarbas">Jarbas</span>
            <span v-if="isClaude(cur, o)" class="fq-chip">Claude</span>
          </span>
          <strong>{{ o.label }}</strong>
          <span v-if="o.effect" class="fq-eff">{{ o.effect }}</span>
          <span v-if="armed === o.label" class="fq-risk on">{{ t('Click again to confirm') }}</span>
          <span v-else-if="o.risk" class="fq-risk">{{ RISK[o.risk] }}</span>
        </button>
      </div>

      <!-- proposta do Jarbas, instrução sua ou próximo passo -->
      <template v-else-if="cur.proposal">
        <p v-if="!cur.rule?.bot || cur.source === 'proximo'" class="mono fq-k">{{ cur.rule && cur.source !== 'proximo' ? t('Your rule') + (cur.rule.sombra ? ' · ' + t('in shadow') : '') : t('Jarbas proposes sending') }}</p>
        <blockquote class="fq-prop">{{ cur.proposal }}</blockquote>
        <div class="fq-send">
          <button type="button" class="btn rec" :class="{ armed: armed === PROPOSAL }" :disabled="!!blocked(cur)" @click="sendProposal(cur)">
            {{ armed === PROPOSAL ? t('Click again to confirm') : sendText(cur) }} <kbd v-if="armed !== PROPOSAL" class="mono">↵</kbd>
          </button>
          <span v-if="cur.risk && armed !== PROPOSAL" class="fq-risk">{{ RISK[cur.risk] }}</span>
        </div>
      </template>
      <div v-else-if="!blocked(cur)" class="fq-send"><button type="button" class="btn rec" @click="write(cur)">{{ t('Write an answer') }}</button></div>

      <div v-if="cur.jarbas?.why && cur.options.length && !writing" class="fq-why">
        <svg width="20" height="20" viewBox="0 0 32 32" aria-hidden="true"><circle cx="16" cy="16" r="16" style="fill: var(--ink)" /><path d="M16 7c3 4.5 5 7.6 5 10.2a5 5 0 0 1-10 0C11 14.6 13 11.5 16 7z" style="fill: var(--paper)" /></svg>
        <p><b>{{ t('Why “{choice}”.', { choice: cur.jarbas.choice }) }}</b> {{ cur.jarbas.why }}</p>
      </div>

      <a v-if="cur.preview" class="preview" :href="cur.preview.url" target="_blank" rel="noopener">
        <img v-if="cur.preview.img" :src="cur.preview.img" :alt="t('Preview of the prototype the session published')" loading="lazy" />
        <span v-else class="preview-wait mono">{{ t('Generating the preview…') }}</span>
        <span class="preview-link"><span>{{ previewLabel(cur.preview)[0] }}</span><span class="mono">{{ previewLabel(cur.preview)[1] }}</span><span aria-hidden="true">↗</span></span>
      </a>
      <div v-if="autoLeft(cur) !== null" class="auto-bar" role="status">
        <span class="mono auto-sec">{{ autoLeft(cur) }}s</span>
        <span v-if="cur.rule && !cur.rule.sombra">{{ cur.rule.bot ? t('@{name} will send:', { name: cur.rule.bot }) : t('I will send your rule:') }} <b>“{{ cur.autoAnswer }}”</b>.</span>
        <span v-else>{{ t('I will answer') }} <b>“{{ cur.autoAnswer }}”</b>: {{ t('a simple, reversible decision.') }}</span>
        <button type="button" class="auto-cancel" :disabled="!canAnswer" @click="guard(() => cancelAuto(cur))">{{ t('Cancel') }}</button>
      </div>
      <div v-if="cur.login" class="login-box" role="status">
        <span v-if="cur.login.doing">{{ cur.login.doing }}…</span>
        <span v-else-if="!cur.login.ready">{{ t('For me to log in on my own to') }} <b>{{ cur.login.host }}</b>, {{ t('turn on the Jarbas extension in Chrome (folder') }} <code class="mono">jarbas/extension</code>).</span>
        <span v-else-if="cur.login.via === 'env'">{{ t('I will log in to') }} <b>{{ cur.login.host }}</b> {{ t('with the login from') }} <code class="mono">~/.jarbas/.env</code>, {{ t('through the Jarbas extension, in a background tab, and tell the session.') }}</span>
        <span v-else>{{ t('I will log in to') }} <b>{{ cur.login.host }}</b> {{ t('with the password saved in Chrome, through the Jarbas extension, in a background tab, and tell the session.') }}</span>
      </div>
      <p v-if="cur.conflict" class="mono note warn">{{ t('On the same folder and branch ({branch}) as {others}.', { branch: cur.conflict.branch, others: cur.conflict.with.join(', ') }) }}</p>
      <p v-if="cur.stuck" class="mono note err">{{ t('Stuck: {reason}. Check the session.', { reason: cur.autoHeld }) }}</p>
      <p v-else-if="cur.autoHeld && cur.auto" class="mono note">{{ t('I will not send it on my own: {reason}.', { reason: cur.autoHeld }) }}</p>
      <p v-if="cur.redoAt" class="mono note">{{ t('It did not go through; I will try again at {time} ({n} of {max}).', { time: hm(cur.redoAt), n: cur.redoN + 1, max: cur.redoMax }) }}</p>
      <p v-if="note" ref="noteEl" class="mono note" :class="note.ok ? 'ok' : 'err'" role="status">{{ note.text }}</p>

      <div class="fq-acts">
        <button v-if="openKeys.length > 1" type="button" @click="step(1)">{{ t('Skip') }} <kbd class="mono">→</kbd></button>
        <button v-if="!writing && !blocked(cur) && !cur.questions && (cur.options.length || cur.proposal)" type="button" @click="write(cur)">{{ cur.options.length ? t('Other answer') : t('Edit first') }} <kbd class="mono">E</kbd></button>
        <button v-if="cur.source === 'proximo'" type="button" class="leva" :disabled="!canAnswer" @click="emit('leva', cur.sessionId)">{{ t('Carry it to the end') }}</button>
        <button v-if="cur.source === 'permissao'" type="button" :disabled="!canAnswer" @click="emit('teclado', cur.sessionId)">{{ t('Use the keyboard') }}</button>
        <button v-if="cur.source === 'permissao'" type="button" @click="emit('open-session', cur.sessionId)">{{ t('Open the session') }}</button>
        <button type="button" :disabled="!canAnswer || busy === 'r'" @click="reeval(cur)">{{ busy === 'r' ? t('Rereading…') : t('Reevaluate') }} <kbd class="mono">R</kbd></button>
        <button type="button" :disabled="!canAnswer || busy === 'd'" :title="t('Hides this card until the session stops again')" @click="dismiss(cur)">{{ t('Dismiss') }} <kbd class="mono">D</kbd></button>
        <button type="button" :aria-expanded="more" @click="more = !more">{{ t('What the session did') }} <kbd class="mono">O</kbd></button>
      </div>

      <div v-if="more" class="fq-more">
        <p v-if="cur.done" class="fq-done">{{ cur.done }}</p>
        <p v-if="cur.request" class="mono">{{ t('Your request: “{request}”', { request: cur.request }) }}</p>
        <template v-if="cur.others?.length">
          <p class="mono fq-k">{{ t('Also depends on you') }}</p>
          <ul class="fq-others"><li v-for="o in cur.others" :key="o">{{ o }}</li></ul>
        </template>
        <GoalPanel :item="cur" :can-answer="canAnswer" />
        <p v-if="!cur.done && !cur.jarbas?.choice" class="mono">{{ t('Jarbas is still reading this session.') }}</p>
        <button type="button" class="btn text" @click="emit('open-session', cur.sessionId)">{{ t('Open the session') }}</button>
      </div>
    </article>

    <div v-if="queued" class="fq-toast" role="status">
      <span>{{ t('Sending “{said}” to {name}', { said: short(queued.said, 60), name: queued.p.name }) }}</span>
      <span class="mono fq-count">{{ queued.left }}</span>
      <button type="button" @click="undo">{{ t('Undo') }}</button>
    </div>
  </div>
</template>

<style>
.fq-notice { margin: 0; display: flex; gap: 12px; align-items: center; font-size: 14px; color: var(--warn); background: var(--warn-bg); border: 1px solid var(--warn-line); border-radius: 12px; padding: 10px 14px; max-width: 880px; width: 100%; box-sizing: border-box; margin-inline: auto; }
.fq-notice .linkish { margin-left: auto; }
.fq { width: 100%; max-width: 880px; margin: 0 auto; display: flex; flex-direction: column; gap: 16px; }
.fq-bar { display: flex; gap: 6px; }
.fq-seg { flex: 1; min-width: 0; height: 20px; padding: 8px 0; background: none; border: 0; cursor: pointer; }
.fq-seg i { display: block; height: 4px; border-radius: 2px; background: var(--line); }
.fq-seg.risk i { background: var(--warn-line); }
.fq-seg.ok i { background: var(--rule); }
.fq-seg.cur i { background: var(--accent); }
.fq-seg:disabled { cursor: default; }
.fq-seg:focus-visible { outline: 2px solid var(--accent-ink); outline-offset: 2px; border-radius: 4px; }
.fq-meta { display: flex; align-items: center; gap: 12px; font-size: 12px; color: var(--muted); min-height: 36px; flex-wrap: wrap; }
.fq-sp { flex: 1; }
.fq-pill { height: 36px; padding: 0 14px; border-radius: 18px; border: 1px solid var(--ctl); background: var(--paper); color: var(--ink); font: inherit; cursor: pointer; }
.fq-all { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; }
.fq-all { border: 1px solid var(--rule); border-radius: 14px; padding: 6px; }
.fq-all button { width: 100%; display: grid; grid-template-columns: minmax(0, 200px) minmax(0, 1fr) auto; gap: 16px; align-items: baseline; text-align: left; background: none; border: 0; border-radius: 10px; padding: 12px; font: inherit; color: var(--ink); cursor: pointer; min-height: 44px; }
.fq-all button:hover { background: var(--card); }
.fq-all button.on { background: var(--tint); }
.fq-all button:disabled { opacity: 0.45; cursor: default; }
.fq-nm { font-size: 12px; color: var(--muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.fq-q { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.fq-age { font-size: 12px; color: var(--muted); }
.fq-empty { padding: 64px 0; display: flex; flex-direction: column; gap: 8px; }
.fq-empty-t { margin: 0; font-size: 34px; line-height: 40px; letter-spacing: -0.8px; }
.fq-item { display: flex; flex-direction: column; gap: 18px; padding-top: 12px; }
.fq-item { overflow-wrap: break-word; } /* nome sem espaço quebra em vez de sair do cartão */
.fq-dq legend, .fq-drt, .fq-opt strong, .fq-eff, .fq-sum, .fq-why p, .fq-more p, .fq-others { min-width: 0; overflow-wrap: anywhere; }
.fq-who { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; font-size: 13px; color: var(--muted); }
.fq-name { background: hsl(var(--h) 70% 50% / 0.16); border: 1px solid hsl(var(--h) 70% 55% / 0.55); border-radius: 8px; padding: 3px 10px; font: inherit; font-weight: 500; color: var(--ink); cursor: pointer; }
.fq-name:hover { background: hsl(var(--h) 70% 50% / 0.28); }
.fq-name:focus-visible { outline: 2px solid var(--accent-ink); outline-offset: 2px; }
.fq-tag { font-size: 12px; padding: 3px 10px; border: 1px solid var(--line); border-radius: 12px; color: var(--body); }
.fq-tag.risk { color: var(--warn); border-color: var(--warn-line); background: var(--warn-bg); }
.fq-q-big { margin: 0; font-size: 34px; line-height: 40px; font-weight: 400; letter-spacing: -0.9px; overflow-wrap: anywhere; }
.fq-ctx { margin: -6px 0 0; max-width: 620px; color: var(--body); line-height: 24px; }
.fq-resto p { margin: 0 0 8px; }
.pm-d { margin: -6px 0 0; color: var(--body); line-height: 24px; white-space: pre-line; overflow-wrap: anywhere; }
.fq-opt.curta { min-height: 0; }
.fq-note { margin: 0; color: var(--muted); }
.fq-dlg { display: flex; flex-direction: column; gap: 22px; margin-top: 14px; }
.fq-dq { border: 0; margin: 0; padding: 0; min-width: 0; }
.fq-dq legend { padding: 0; font-weight: 500; font-size: 17px; line-height: 23px; margin-bottom: 8px; }
.fq-dq legend .mono { font-size: 11px; font-weight: 400; color: var(--muted); margin-left: 6px; }
.fq-drs { border: 1.5px solid var(--line); border-radius: 16px; overflow: hidden; }
.fq-dr { display: grid; grid-template-columns: 18px minmax(0, 1fr) auto; gap: 12px; align-items: start; padding: 12px 16px; border-top: 1px solid var(--rule); cursor: pointer; }
.fq-dr:first-child { border-top: 0; }
.fq-dr.on { background: var(--tint); }
.fq-dr input[type='checkbox'], .fq-dr input[type='radio'] { margin: 3px 0 0; width: 16px; height: 16px; accent-color: var(--accent); }
.fq-drt { display: flex; flex-direction: column; gap: 2px; }
.fq-drt b { font-weight: 500; }
.fq-drt small { color: var(--text-2); font-size: 14px; line-height: 19px; }
.fq-dt { grid-column: 2 / 4; width: 100%; background: transparent; border: 0; border-bottom: 1px dashed var(--line); color: var(--ink); font: inherit; padding: 2px 0; }
.fq-dt:focus { outline: none; border-bottom-color: var(--accent-ink); }
.fq-sum { font-size: 12px; color: var(--muted); }
.fq-opts { display: grid; grid-template-columns: repeat(var(--cols), minmax(0, 1fr)); gap: 12px; }
.fq-opt { display: flex; flex-direction: column; gap: 8px; align-items: flex-start; text-align: left; background: var(--paper); border: 1.5px solid var(--ctl); border-radius: 16px; padding: 16px; font: inherit; color: var(--ink); cursor: pointer; min-height: 132px; }
.fq-opt:hover:not(:disabled) { border-color: var(--accent-ink); background: var(--card-hi); }
.fq-opt.jarbas { border-color: var(--orange); }
.fq-opt.armed { border-color: var(--warn); background: var(--warn-bg); }
.fq-opt:disabled { cursor: not-allowed; opacity: 0.55; }
.fq-opt:focus-visible { outline: 3px solid var(--accent-ink); outline-offset: 2px; }
.fq-opt strong { font-weight: 500; font-size: 17px; line-height: 23px; }
.fq-opt-h { width: 100%; display: flex; align-items: center; gap: 8px; }
.fq-opt-h:empty { height: 26px; } /* sem número nem etiqueta: o título fica na linha do vizinho */
.fq-key { font-size: 11px; min-width: 20px; height: 20px; border: 1px solid var(--line); border-radius: 5px; display: inline-grid; place-items: center; color: var(--muted); margin-right: auto; }
.fq-chip { font-size: 11.5px; padding: 2px 9px; border-radius: 10px; border: 1px solid var(--line); color: var(--body); }
.fq-chip.jarbas { background: var(--orange); border-color: var(--orange); color: var(--on-orange); }
.fq-eff { font-size: 14px; line-height: 20px; color: var(--muted); }
.fq-risk { font-size: 12.5px; color: var(--warn); font-weight: 500; }
.fq-risk.on { font-weight: 600; }
.fq-k { margin: 0; font-size: 12px; color: var(--muted); }
.fq-prop { margin: -8px 0 0; padding: 16px 20px; border-left: 3px solid var(--orange); background: var(--card); border-radius: 0 14px 14px 0; line-height: 24px; }
.fq-send { display: flex; align-items: center; gap: 14px; flex-wrap: wrap; }
.fq-send .btn.armed { background: var(--warn); }
.btn kbd, .fq-acts kbd { font-size: 11px; padding: 1px 5px; border: 1px solid currentColor; border-radius: 4px; opacity: 0.6; margin-left: 4px; }
.fq-why { display: flex; gap: 12px; align-items: flex-start; background: var(--card); border-radius: 14px; padding: 14px 16px; }
.fq-why svg { flex: none; margin-top: 2px; }
.fq-why p { margin: 0; line-height: 22px; color: var(--body); }
.fq-why b { color: var(--ink); font-weight: 500; }
.fq-write { display: flex; flex-direction: column; gap: 10px; }
.fq-write textarea { width: 100%; box-sizing: border-box; border: 1.5px solid var(--ctl); border-radius: 14px; padding: 14px; font: inherit; line-height: 24px; color: var(--ink); background: var(--paper); resize: vertical; }
.fq-write textarea:focus-visible { outline: 2px solid var(--accent-ink); outline-offset: 1px; }
.fq-write-a { display: flex; gap: 8px; }
.fq-bot { display: flex; flex-direction: column; gap: 6px; }
.fq-bot p { margin: 0; }
.fq-bot-h { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.fq-bot-h .mono { display: inline-flex; align-items: center; gap: 8px; }
.fq-bot-n { border-left: 2px solid var(--orange); padding: 2px 0 2px 12px; color: var(--ink); }
.fq-bot-why { line-height: 18px; }
.fq-bot-spin { width: 10px; height: 10px; border-radius: 50%; border: 2px solid var(--line); border-top-color: var(--orange); animation: fq-bot-spin 0.9s linear infinite; }
@keyframes fq-bot-spin { to { transform: rotate(360deg); } }
@media (prefers-reduced-motion: reduce) { .fq-bot-spin { animation: none; } }
.fq-acts { display: flex; flex-wrap: wrap; gap: 4px; border-top: 1px solid var(--rule); padding-top: 10px; }
.fq-acts button { height: 40px; padding: 0 10px; border: 0; border-radius: 10px; background: none; color: var(--body); font: inherit; font-size: 14px; cursor: pointer; }
.fq-acts .leva { color: var(--ink); }
.fq-acts button:hover:not(:disabled) { background: var(--card); color: var(--ink); }
.fq-acts button:disabled { opacity: 0.45; cursor: default; }
.fq-acts button:focus-visible { outline: 2px solid var(--accent-ink); }
.fq-more { display: flex; flex-direction: column; gap: 14px; align-items: flex-start; background: var(--card); border-radius: 16px; padding: 18px 20px; }
.fq-more p { margin: 0; }
.fq-done { line-height: 24px; color: var(--body); white-space: pre-line; }
.fq-others { margin: 0; padding-left: 18px; color: var(--body); }
.fq-toast { position: fixed; left: 50%; bottom: calc(env(safe-area-inset-bottom) + 24px); transform: translateX(-50%); z-index: 30; display: flex; align-items: center; gap: 14px; max-width: calc(100vw - 32px); box-sizing: border-box; background: var(--ink); color: var(--paper); border-radius: 16px; padding: 10px 10px 10px 18px; box-shadow: 0 8px 28px var(--shade); }
.fq-toast > span:first-child { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.fq-count { min-width: 24px; text-align: center; opacity: 0.7; }
.fq-toast button { height: 40px; padding: 0 16px; border-radius: 12px; border: 1px solid var(--on-ink-line); background: none; color: var(--paper); font: inherit; font-weight: 500; cursor: pointer; }
@media (pointer: coarse) { .fq-key, .fq-acts kbd, .btn kbd { display: none; } }
@media (max-width: 720px) {
  .fq-q-big { font-size: 25px; line-height: 31px; letter-spacing: -0.5px; }
  .fq-opts { grid-template-columns: minmax(0, 1fr); }
  .fq-opt { min-height: 0; } .fq-opt-h:empty { display: none; }
  .fq-send .btn { flex: 1; }
  .fq-all button { grid-template-columns: minmax(0, 1fr); gap: 2px; }
  .fq-age { display: none; }
}
</style>

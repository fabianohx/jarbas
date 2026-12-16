<script setup>
// Tela da sessão: o terminal agora, as últimas ações, o objetivo e botões para a sessão andar.
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import GoalPanel from './GoalPanel.vue'
import RulesPanel from './RulesPanel.vue'
import DePertoDialog from './DePertoDialog.vue'
import { clock, post } from './api.js'

const props = defineProps({
  session: { type: Object, required: true },
  pending: { type: Object, default: null },
  decided: { type: Array, default: () => [] },
  canAnswer: Boolean,
  ago: { type: Function, required: true },
  regras: { type: Array, default: () => [] },
  sessions: { type: Array, default: () => [] },
})
const emit = defineEmits(['close', 'explain'])
const STATE_LABEL = { espera: 'espera você', trabalhando: 'trabalhando', parada: 'parada', concluida: 'concluída' }
const ICON = { você: '❯', comando: '›_', edição: '✎', leitura: '≡', navegador: '◐', agente: '◇', web: '⌁', skill: '✦', pergunta: '?', plano: '☰', artifact: '▣', ferramenta: '·' }

const view = ref(null)
const loadErr = ref('')
const pane = ref('agora') // no celular: agora | acoes | objetivo
const allActions = ref(false)
const note = ref('')
const draft = ref(null) // texto que vai para a sessão, visto antes de mandar
const sending = ref(false)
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
watch(() => props.session.sessionId, () => { stopTyping(); view.value = null; draft.value = null; note.value = ''; sentOk.value = ''; poll() })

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
function placeBar() { // no iPhone a barra de teclas fica logo acima do teclado
  const vv = window.visualViewport
  if (vv) document.documentElement.style.setProperty('--kb', `${Math.max(0, window.innerHeight - vv.height - vv.offsetTop)}px`)
}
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
watch(typing, () => requestAnimationFrame(() => { if (termEl.value) termEl.value.scrollTop = termEl.value.scrollHeight }))
const KEYBAR = [['esc', 'Esc'], ['tab', 'Tab'], ['btab', '⇧Tab'], ['up', '↑'], ['down', '↓'], ['ctrl-c', '⌃C'], ['enter', 'Enter ⏎']]
const caretAt = computed(() => { // a linha da caixa de digitação do Claude, para o cursor laranja
  const s = view.value?.screen || []
  for (let i = s.length - 1; i >= 0; i--) if (/^\s*❯/.test(s[i].t)) return i
  return -1
})
watch(() => view.value?.screen?.length, () => requestAnimationFrame(() => { if (termEl.value) termEl.value.scrollTop = termEl.value.scrollHeight }))

const actions = computed(() => (view.value?.actions || []).slice(0, allActions.value ? 40 : 10))
const busy = computed(() => props.session.state === 'trabalhando')
const askOpen = computed(() => props.pending?.source === 'ask')
const why = computed(() => {
  if (!props.canAnswer) return 'Só o dono desta máquina manda pelo app.'
  if (props.session.scope !== 'atua') return 'O Jarbas não atua nesta sessão. Ligue em “Atua em”.'
  if (busy.value) return 'Os atalhos voltam quando a sessão parar.'
  if (askOpen.value) return 'Tem um diálogo de opções aberto. Responda nele primeiro.'
  return ''
})

const goal = computed(() => props.session.goal)
const nudges = computed(() => {
  const g = goal.value
  const next = g?.next
  const target = g?.left?.find((l) => l.who === 'sessao')?.item || props.pending?.question || next || 'o ponto em que você parou'
  // commit, push, deploy e apagar dependem de você: o botão vira autorização explícita
  const yours = next && /commit|push|deploy|merge|apag|delet|produ[cç]/i.test(next)
  return [
    { key: 'next', title: yours ? 'Autorizar o próximo' : 'Próximo passo', hint: next || 'O próximo passo em direção ao objetivo',
      text: yours ? `Pode: ${next}. Só isso; depois me diz o que falta para o objetivo.` : next ?`Segue com o próximo passo: ${next}. Se esbarrar em commit, push ou algo que dependa de mim, para e me pergunta.`
        : 'Segue com o próximo passo do objetivo. Se esbarrar em commit, push ou algo que dependa de mim, para e me pergunta.' },
    { key: 'gaps', title: 'O que falta', hint: 'A sessão confere item a item e lista o que falta, sem mexer em nada',
      text: g ? `Confere o objetivo “${g.text}” item a item contra o que já está feito e me lista o que falta, em ordem. Não mexe em nada ainda.`
        : 'Me diz qual é o objetivo desta sessão, o que já está feito e o que falta, em ordem. Não mexe em nada ainda.' },
    { key: 'deep', title: 'Investigar', hint: target,
      text: `Investiga mais a fundo: ${target}. Me traz a causa, as evidências e as opções com a sua recomendação, sem mudar código ainda.` },
  ]
})

async function send(text) {
  if (!text?.trim() || sending.value) return
  sending.value = true
  note.value = ''
  try {
    if (['texto', 'proximo', 'circulo', 'contexto', 'fechamento'].includes(props.pending?.source)) await post('/api/answer', { sessionId: props.session.sessionId, since: props.pending.since, text })
    else await post('/api/nudge', { sessionId: props.session.sessionId, text })
    draft.value = null
    sentOk.value = 'Mandei para a sessão.'
    setTimeout(() => (sentOk.value = ''), 8000)
    load()
  } catch (e) {
    note.value = e.message
  } finally {
    sending.value = false
  }
}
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
const VERDICT = { rodando: 'Validando…', ok: 'Tudo certo na tela', problemas: 'Achei problemas', nao_deu: 'Não deu para validar', falhou: 'A validação falhou' }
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
const problemsText = (v) => `Validei no navegador (${v.url}): ${v.resumo || ''} Problemas: ${(v.problemas || []).map((p) => `${p.o_que} (${p.onde})`).join('; ')}. Corrige isso e me diz quando estiver pronto para validar de novo.`.slice(0, 1900)
// Reavaliar espera a leitura nova (alguns segundos): o botão gira até o Jarbas dizer o que fez
const reevalBusy = ref(false)
async function reevaluate() {
  reevalBusy.value = true
  await act('/api/reevaluate', { sessionId: props.session.sessionId }, { retry: true })
  reevalBusy.value = false
}
const focusTerm = () => act('/api/session/focus', { sessionId: props.session.sessionId })
// Nível do Jarbas nesta sessão (Fora · Avisa · Age), o mesmo de "Atua em"
const LEVELS = [['fora', 'Fora', 'o Jarbas não mexe nesta sessão'], ['avisa', 'Avisa', 'sugere e avisa; quem responde é você'], ['age', 'Age', 'responde o que é seguro; nunca commit, push ou apagar']]
const levelWant = ref(null)
const level = computed(() => levelWant.value ?? props.session.level ?? (props.session.scope === 'atua' ? 'avisa' : 'fora'))
const levelHint = computed(() => LEVELS.find(([k]) => k === level.value)?.[2] || '')
watch(() => props.session.level, () => (levelWant.value = null))
async function setLevel(l) {
  if (!props.canAnswer || props.session.scope === 'ignorada' || l === level.value) return
  levelWant.value = l
  try { await post('/api/scope', { sessionId: props.session.sessionId, level: l }) } catch (e) { levelWant.value = null; note.value = e.message }
}
const actsOpen = ref(false)
const PROPOSAL = ['texto', 'proximo', 'circulo', 'contexto', 'fechamento']
// Acompanhar de perto: o diálogo liga/ajusta; a faixa mostra o que falta e para na hora
const perto = computed(() => props.session.deperto)
const pertoOpen = ref(false)
const stopping = ref(false)
const left = (m) => (m >= 60 ? `${Math.floor(m / 60)} h${m % 60 ? ` ${m % 60} min` : ''}` : `${m} min`)
const pertoDone = (msg) => { pertoOpen.value = false; note.value = msg }
async function stopPerto() {
  stopping.value = true
  try { await post('/api/deperto', { sessionId: props.session.sessionId, parar: true }); note.value = 'Parei de acompanhar de perto. Voltou ao nível de antes.' } catch (e) { note.value = e.message } finally { stopping.value = false }
}
const FIM_ITEMS = (f) => [f.testes && 'Testes', f.loop && `Loop de validação · ${f.loop.limpos} limpo${f.loop.limpos > 1 ? 's' : ''}, máx. ${f.loop.max}`, f.design && 'Design · frontend-design', f.clareza && 'Clareza · product-designer'].filter(Boolean)
const home = (cwd) => (cwd || '').replace(/^\/Users\/[^/]+/, '~')
</script>

<template>
  <div class="spage" role="dialog" aria-modal="true" :aria-label="`Sessão ${session.name}`">
    <header class="sp-head">
      <button type="button" class="close back" aria-label="Voltar" @click="emit('close')">
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" style="stroke: var(--ink)" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 6l-6 6 6 6" /></svg>
      </button>
      <h1 class="sp-name">{{ session.name }}</h1>
      <span class="tag" :class="{ quiet: session.state !== 'espera' }">{{ session.apiWait ? 'esperando a API' : STATE_LABEL[session.state] }}</span>
      <span class="mono sp-where">{{ home(session.cwd) }}<template v-if="view?.branch"> · {{ view.branch }}</template><template v-if="session.since"> · {{ ago(session.since) }}</template></span>
      <span class="sp-tools">
        <button type="button" class="btn text sm reeval-btn" :disabled="!canAnswer || reevalBusy" :aria-busy="reevalBusy" @click="reevaluate"><span v-if="reevalBusy" class="rl-spin" aria-hidden="true"></span>{{ reevalBusy ? 'Relendo…' : 'Reavaliar' }}</button>
        <button type="button" class="btn text sm" :disabled="!canAnswer" @click="focusTerm">Abrir no terminal</button>
        <button v-if="!perto" type="button" class="btn rec sm" :disabled="!canAnswer || session.scope === 'ignorada'" :title="session.scope === 'ignorada' ? 'Pasta ignorada: o Jarbas não mexe aqui.' : 'O Jarbas responde cada parada na hora, rumo ao objetivo, por um tempo'" @click="pertoOpen = true">Acompanhar de perto</button>
      </span>
    </header>
    <section v-if="perto" class="perto-band" aria-label="Acompanhando de perto">
      <span class="mono perto-on"><i aria-hidden="true"></i>DE PERTO</span>
      <span class="perto-txt">{{ perto.concluir ? 'até concluir · ' : '' }}faltam {{ left(perto.restanteMin) }}<span class="mono"> · até {{ clock(perto.ate) }} · {{ perto.respostas }} resposta{{ perto.respostas === 1 ? '' : 's' }} · {{ perto.retomadas }} retomada{{ perto.retomadas === 1 ? '' : 's' }}{{ perto.enviado ? ' · pedidos do fim enviados' : '' }}</span></span>
      <span class="perto-acts">
        <button type="button" class="btn text sm" :disabled="!canAnswer" @click="pertoOpen = true">Ajustar</button>
        <button type="button" class="btn text sm" :disabled="!canAnswer || stopping" @click="stopPerto">{{ stopping ? 'Parando…' : 'Parar' }}</button>
      </span>
    </section>
    <p v-if="note" class="mono note sp-note" role="status">{{ note }}</p>

    <div class="sp-seg" role="tablist" aria-label="Partes da sessão">
      <button v-for="[k, t] in [['agora', 'Agora'], ['acoes', 'Ações'], ['objetivo', 'Objetivo']]" :key="k" type="button" role="tab" :aria-selected="pane === k" :class="{ on: pane === k }" @click="pane = k">{{ t }}</button>
    </div>

    <main class="sp-main">
      <section class="sp-left">
        <section v-if="pending" class="you-bar" :class="{ hide: pane !== 'agora' }" aria-label="Espera você">
          <span class="mono you-tag">COM VOCÊ</span>
          <p class="you-q">{{ pending.question }}<small v-if="PROPOSAL.includes(pending.source) && pending.proposal" class="mono">Jarbas propõe: “{{ pending.proposal }}”</small><small v-else-if="pending.context" class="mono">{{ pending.context }}</small></p>
          <span class="you-acts">
            <template v-if="pending.proposal && PROPOSAL.includes(pending.source)">
              <button type="button" class="btn rec" :disabled="!!why || sending" :title="why" @click="send(pending.proposal)">Mandar</button>
              <button type="button" class="btn ghost" :disabled="!!why || sending" @click="draft = pending.proposal">Editar</button>
            </template>
            <button v-else type="button" class="btn rec" @click="emit('explain', pending)">Responder</button>
          </span>
        </section>
        <div class="term" :class="{ hide: pane !== 'agora', typing }" @focusout="(e) => { if (!e.currentTarget.contains(e.relatedTarget)) stopTyping() }">
          <div class="term-head">
            <span class="term-dot" :style="{ background: session.state === 'espera' ? '#ff5900' : session.state === 'trabalhando' ? '#7fd18b' : '#8b8b8b' }"></span>
            <span class="mono">terminal · ao vivo · {{ session.apiWait ? 'esperando a API' : STATE_LABEL[session.state] }}</span>
            <template v-if="typing">
              <span class="mono term-on">● digitando<span class="term-on-long"> · cada tecla vai para a sessão</span></span>
              <button type="button" class="term-btn on" @pointerdown.prevent @click="stopTyping">Parar<span class="term-on-long"> de digitar</span></button>
            </template>
            <button v-else type="button" class="term-btn" :disabled="!canAnswer" :title="canAnswer ? 'Digitar direto no terminal da sessão' : 'Só o dono desta máquina digita pelo app.'" @click="startTyping">
              <svg width="14" height="10" viewBox="0 0 14 10" aria-hidden="true"><rect x="0.6" y="0.6" width="12.8" height="8.8" rx="1.6" fill="none" stroke="currentColor" stroke-width="1.1" /><path d="M3 3.5h1M6 3.5h1M9 3.5h1M4 6.5h6" stroke="currentColor" stroke-width="1.1" /></svg>
              Digitar
            </button>
          </div>
          <input v-if="canAnswer" ref="keyIn" class="term-in" aria-label="Teclas para o terminal da sessão" autocomplete="off" autocorrect="off" autocapitalize="off" spellcheck="false" enterkeyhint="send" @keydown="onKey" @input="onInput" />
          <div ref="termEl" class="term-body mono" @click="typing ? keyIn?.focus() : startTyping()">
            <template v-if="view?.screen?.length">
              <div v-for="(l, i) in view.screen" :key="i" class="tl" :class="{ dim: l.dim, rule: /^\s*─{8,}/.test(l.t) }">{{ l.t || ' ' }}<span v-if="typing && i === caretAt" class="caret"></span></div>
            </template>
            <p v-else-if="view" class="tl dim">Não achei o terminal desta sessão (precisa estar no Rex ou no tmux).</p>
            <p v-else class="tl dim">{{ loadErr || 'Lendo o terminal…' }}</p>
          </div>
          <div v-if="typing" class="keybar">
            <button v-for="[k, t] in KEYBAR" :key="k" type="button" class="mono" :class="{ go: k === 'enter' }" @pointerdown.prevent @click="queue({ key: k })">{{ t }}</button>
          </div>
        </div>
        <p v-if="typing" class="mono term-hint" :class="{ hide: pane !== 'agora' }">
          <span>Enter envia · Esc interrompe o Claude · ⇧Tab muda o modo · ⌃C cancela · o Jarbas não digita aqui enquanto isso</span>
          <span>sair: clicar fora ou “Parar de digitar”</span>
        </p>

        <div class="sp-acts" :class="{ hide: pane !== 'acoes', shut: !actsOpen }">
          <button type="button" class="fold mono" :aria-expanded="actsOpen" @click="actsOpen = !actsOpen">
            <span>ÚLTIMAS AÇÕES<template v-if="!actsOpen && actions[0]"> · {{ clock(actions[0].at) }} {{ actions[0].text }}</template></span>
            <span>{{ actsOpen ? 'fechar ▾' : `ver ${view?.actions?.length || 0} ▸` }}</span>
          </button>
          <div v-for="(a, i) in actions" :key="i + a.at" class="act" :class="{ you: a.kind === 'você', idle: a.idle }">
            <span class="mono act-at">{{ clock(a.at) }}</span>
            <span v-if="a.from" class="mono act-kind act-from" :class="'tm-' + a.color" :title="a.from">@{{ a.from }}</span>
            <span v-else class="mono act-kind">{{ ICON[a.kind] || '·' }} {{ a.kind }}</span>
            <span class="act-text">{{ a.text }}</span>
          </div>
          <p v-if="view && !actions.length" class="mono">Nada no transcript ainda.</p>
          <button v-if="(view?.actions?.length || 0) > 10" type="button" class="link left" @click="allActions = !allActions">{{ allActions ? 'Mostrar menos' : 'Mostrar mais' }}</button>
        </div>
      </section>

      <aside class="sp-right">
        <div :class="{ hide: pane !== 'objetivo' }" class="sp-stack">
          <GoalPanel :item="session" :can-answer="canAnswer" :show-auto="false" compact />
          <section v-if="perto" class="block perto-fim" aria-labelledby="sp-fim">
            <h3 id="sp-fim" class="eyebrow">No fim, o Jarbas pede</h3>
            <ol v-if="FIM_ITEMS(perto.fim).length" class="perto-list">
              <li v-for="(t, i) in FIM_ITEMS(perto.fim)" :key="t"><span class="mono">{{ i + 1 }}</span>{{ t }}<span class="mono perto-st">{{ perto.enviado ? 'pedido' : 'quando só faltar o seu' }}</span></li>
            </ol>
            <p v-else class="mono note">Nada. Quando só faltar o que é seu, o Jarbas para de insistir.</p>
            <h3 class="eyebrow">O que o Jarbas fez de perto</h3>
            <div v-for="(l, i) in perto.log" :key="i + l.at" class="act">
              <span class="mono act-at">{{ clock(l.at) }}</span>
              <span class="act-text">{{ l.txt }}</span>
            </div>
          </section>
        </div>
        <div :class="{ hide: pane !== 'agora' }" class="sp-stack">
          <section class="block nudges" aria-labelledby="sp-move">
            <h3 id="sp-move" class="eyebrow">Fazer andar</h3>
            <form v-if="draft !== null" class="goal-edit" @submit.prevent="send(draft)">
              <textarea v-model="draft" rows="4" maxlength="2000" aria-label="Texto para a sessão"></textarea>
              <div class="goal-edit-actions">
                <button type="submit" class="btn rec" :disabled="!draft.trim() || !!why || sending">{{ sending ? 'Mandando…' : 'Mandar' }}</button>
                <button type="button" class="btn text" @click="draft = null">Cancelar</button>
              </div>
            </form>
            <template v-else>
              <div class="chips">
                <button v-for="n in nudges" :key="n.key" type="button" class="chip-btn" :disabled="!!why" :title="n.hint" @click="draft = n.text">{{ n.title }}</button>
                <button type="button" class="chip-btn" :disabled="!canAnswer || validation?.status === 'rodando'" :title="view?.browserOn === false ? 'Ligue a extensão do Jarbas no Chrome para usar' : 'Abre o app da sessão no Chrome, confere o objetivo e traz um print'" @click="validateNow">Validar no navegador</button>
              </div>
            </template>
            <p v-if="sentOk" class="mono note ok" role="status">{{ sentOk }}</p>
            <p v-else-if="why" class="mono note">{{ why }}</p>
          </section>

          <section v-if="validation" class="block valid" aria-labelledby="sp-valid">
            <h3 id="sp-valid" class="eyebrow">Validação no navegador</h3>
            <p class="mono note">{{ clock(validation.at) }} · {{ validation.url }}</p>
            <p class="valid-verdict" :class="validation.status" role="status">{{ VERDICT[validation.status] || validation.status }}</p>
            <p v-if="validation.status === 'rodando'" class="mono note">Uma sessão de QA está navegando no app em abas do grupo “Jarbas”, em segundo plano. Leva de 1 a 3 min.</p>
            <p v-if="validation.resumo" class="valid-sum">{{ validation.resumo }}</p>
            <ul v-if="validation.problemas?.length" class="valid-list">
              <li v-for="(p, i) in validation.problemas" :key="i">{{ p.o_que }} <span class="mono">· {{ p.onde }}</span></li>
            </ul>
            <p v-if="validation.error" class="mono note err">{{ validation.error }}</p>
            <img v-if="shotImg && validation.shot" :src="'data:image/jpeg;base64,' + shotImg" alt="Print da tela validada" class="valid-shot" />
            <button v-if="validation.problemas?.length" type="button" class="btn text" :disabled="!!why" :title="why" @click="draft = problemsText(validation)">Mandar os problemas para a sessão</button>
          </section>
        </div>

        <div :class="{ hide: pane !== 'objetivo' }" class="sp-stack">
          <section class="block level-row" aria-labelledby="sp-lvl">
            <span><h3 id="sp-lvl" class="lvl-t">Jarbas nesta sessão</h3><span class="mono lvl-h">{{ levelHint }}</span></span>
            <span class="seg" role="group" aria-label="Nível do Jarbas nesta sessão">
              <button v-for="[k, t] in LEVELS" :key="k" type="button" :class="{ on: level === k, age: k === 'age' }" :aria-pressed="level === k" :disabled="!canAnswer || session.scope === 'ignorada'" @click="setLevel(k)">{{ t }}</button>
            </span>
          </section>
          <section class="block" aria-labelledby="sp-rules">
            <h3 id="sp-rules" class="eyebrow rl-eyebrow"><span>Instruções que valem aqui</span><span class="mono">{{ (session.rules ?? []).length || '' }}</span></h3>
            <RulesPanel :rules="regras" :sessions="sessions" :can-answer="canAnswer" :session="session" />
            <p class="mono note">Todas ficam em Ajustes → Instruções.</p>
          </section>
          <section v-if="decided.length" class="block">
            <h3 class="eyebrow">O Jarbas nesta sessão hoje</h3>
            <div v-for="d in decided" :key="d.at" class="act">
              <span class="mono act-at">{{ clock(d.at) }}</span>
              <span class="act-text">{{ d.mode === 'sombra' ? `Teria respondido “${d.answer}”` : d.gaveUp ? 'Desistiu de retomar' : d.what === 'login' ? (d.ok ? `Entrou em ${d.host} e avisou a sessão` : `Não conseguiu entrar em ${d.host}: ${d.error}`) : d.ok ? `${d.what === 'answer' ? 'Respondeu sozinho' : d.what === 'nudge' ? 'Mandou o próximo passo' : 'Retomou com'} “${d.answer}”` : `Não conseguiu digitar: ${d.error}` }}</span>
            </div>
          </section>
        </div>
      </aside>
    </main>
    <DePertoDialog v-if="pertoOpen" :session="session" :can-answer="canAnswer" @close="pertoOpen = false" @done="pertoDone" />
  </div>
</template>

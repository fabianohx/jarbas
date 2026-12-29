<script setup>
// Bots (mockup aprovado em 21/12, Fase 5 de tasks/plano-bots.md): um bot é uma persona com propósito, modelo, ferramentas e
// skills próprios, e vários casos (Quando/Faça, cada um com a sua prova em sombra). A lista separa Agindo, Em sombra e
// Desligados; #/bot/<id> edita o bot e os casos; #/bot/novo monta um com IA a partir de um parágrafo (novo:<id> parte de uma
// instrução sua). @Teimoso e @Porteiro são os de fábrica, sem Claude.
import { computed, onMounted, ref, watch } from 'vue'
import { clock, post } from './api.js'
import { locale, t, tn } from './i18n.js'

const props = defineProps({
  regras: { type: Array, default: () => [] }, // instruções e casos (o caso já vem com o modelo e o modo do bot)
  bots: { type: Array, default: () => [] }, // { id, nome, titulo, proposito, agente, skills, onde, ligada, sombra, licoes, casos: [ids] }
  sessions: { type: Array, default: () => [] },
  retryOn: Boolean,
  setRetry: { type: Function, required: true },
  loginOn: Boolean,
  canAnswer: Boolean,
  selected: { type: String, default: null }, // id do bot aberto, 'novo' ou 'novo:<id da instrução>'
  learn: { type: Object, default: null }, // "Sugerir bot": { sugestoes, lendo, at, dias, lidas, erro }
  uso: { type: Object, default: null }, // { semana, renova (min), sessoes, fator, bots: { id: { pct, rodadas } } }: estimativa (uso.py)
})
const emit = defineEmits(['open', 'ask'])

const MODELS = [['', 'No Claude'], ['haiku', 'Haiku'], ['sonnet', 'Sonnet'], ['opus', 'Opus']]
const CAN = [['arquivos', 'Read project files'], ['comandos', 'Run commands (git, tests, srv)'], ['navegador', 'Use the Jarbas browser'], ['editar', 'Edit files']]
const SHORT = { arquivos: 'files', comandos: 'commands', navegador: 'browser', editar: 'edit' }
const NEVER = ['commit', 'push', 'deploy', 'merge', 'rebase', 'delete', 'production', 'publish']
const MAX_SKILLS = 5
const want = ref({}) // id → modo escolhido, até o retrato novo confirmar
const msg = ref('')
const busy = ref('')

const modeOf = (b) => want.value[b.id] ?? (!b.ligada ? 'off' : b.sombra ? 'sombra' : 'age')
const byId = computed(() => new Map(props.regras.map((r) => [r.id, r])))
const casesOf = (b) => (b.casos ?? []).map((id) => byId.value.get(id)).filter(Boolean)
const sum = (b, k) => casesOf(b).reduce((n, r) => n + (r[k] ?? 0), 0)
const at = (b) => (b.nome ? '@' + b.nome : t('Unnamed bot'))
const tag = (b) => (b.agente ? [MODELS.find(([k]) => k === b.agente.modelo)?.[1], (b.agente.pode ?? []).map((k) => t(SHORT[k])).join(', ')].filter(Boolean).join(' · ') : t('No Claude'))
function shadowText(iguais, total) {
  return total ? t('{n} in shadow · matched you in {same}', { n: total, same: iguais }) : t('in shadow · no cases yet')
}
function stat(b) {
  const m = modeOf(b)
  if (m === 'sombra') return shadowText(sum(b, 'iguais'), sum(b, 'iguais') + sum(b, 'diferentes'))
  if (m === 'age') {
    const n = sum(b, 'usos')
    const last = casesOf(b).map((r) => r.ultimo).filter(Boolean).sort().pop()
    return n ? tn(n, 'acted once · {time}', 'acted {n} times · {time}', { time: clock(last) }) : t('has not acted yet')
  }
  return t('off')
}

// quanto da semana: a % da barra do Claude Code repartida pelo peso de cada bot
const pct = (n) => '≈' + n.toLocaleString(locale(), n < 0.1 ? { maximumSignificantDigits: 2 } : { maximumFractionDigits: 1 }) + '%' // uma rodada é ~0,004%
const usoOf = (b) => { const u = props.uso?.bots[b.id]; return u?.pct ? u : null }
const parts = computed(() => props.bots.filter(usoOf).map((b) => ({ id: b.id, nome: at(b), pct: usoOf(b).pct })).sort((a, b) => b.pct - a.pct)
  .map((x, i) => ({ ...x, cor: `color-mix(in srgb, var(--orange) ${Math.max(25, 100 - 30 * i)}%, var(--ink))` })))
const left = (m) => (m >= 1440 ? `${Math.floor(m / 1440)} d ${Math.floor((m % 1440) / 60)} h` : m >= 60 ? `${Math.floor(m / 60)} h` : `${m} min`)
const took = (s) => (s >= 60 ? `${Math.floor(s / 60)} min ${s % 60} s` : `${s} s`)
const runCost = (x) => [x.custo && props.uso ? pct(x.custo * props.uso.fator) : '', x.segundos != null ? took(x.segundos) : ''].filter(Boolean).join(' · ')

// a lista
const groups = computed(() => [
  ['age', t('Acting'), props.bots.filter((b) => modeOf(b) === 'age')],
  ['sombra', t('In shadow'), props.bots.filter((b) => modeOf(b) === 'sombra')],
  ['off', t('Off'), props.bots.filter((b) => modeOf(b) === 'off')],
])
const factory = computed(() => [
  { key: 'retry', nome: 'Teimoso', titulo: t('Resumes the connection'), on: props.retryOn,
    text: t('Claude’s reply dropped with a connection error: types “continue” in the session, up to 3 times in 30 min.') },
  { key: 'login', nome: 'Porteiro', titulo: t('Local login'), on: props.loginOn,
    text: t('The session stopped on a login screen at a local address: logs in through the Jarbas extension and tells the session.') },
])
// Sugerir bot: o Sonnet lê suas paradas dos últimos dias e as instruções soltas, e agrupa em bots com vários casos
const DAYS = 14
const asked = ref(false)
const gone = ref(new Set())
const learnBusy = computed(() => asked.value || !!props.learn?.lendo)
watch(() => props.learn?.lendo, (v) => { if (v) asked.value = false })
const botSugs = computed(() => (props.learn?.sugestoes ?? []).filter((x) => !gone.value.has(x.id) && x.casos))
async function learnBots() {
  if (learnBusy.value || !props.canAnswer) return
  asked.value = true
  if (!(await call({ aprender: DAYS, bots: true }))) asked.value = false
}
async function takeSug(x, body) {
  gone.value = new Set(gone.value).add(x.id)
  if (!(await call(body))) {
    const rest = new Set(gone.value)
    rest.delete(x.id)
    gone.value = rest
  }
}
const createSug = (x) => takeSug(x, { bot: { nome: x.nome, titulo: x.titulo, proposito: x.proposito, agente: x.agente, onde: x.onde, sombra: true },
                                      casos: x.casos.map((c) => ({ quando: c.quando, faca: c.faca })), assumir: x.assumir.map((a) => a.id), sugestao: x.id })
const dropSug = (x) => takeSug(x, { sugestao: x.id, descartar: true })
// suas instruções soltas que mais trabalham: viram bot pelo "Novo bot", já assumidas
const score = (r) => (r.usos ?? 0) + (r.iguais ?? 0)
const loose = computed(() => props.regras.filter((r) => !r.bot && !r.arquivada))
const suggest = computed(() => loose.value.filter((r) => r.ligada && score(r) > 0).sort((a, b) => score(b) - score(a)).slice(0, 3))

async function call(body) {
  msg.value = ''
  try {
    await post('/api/regras', body)
    return true
  } catch (e) {
    msg.value = e.message
    return false
  }
}
async function setMode(b, m) {
  if (!props.canAnswer || modeOf(b) === m) return
  want.value = { ...want.value, [b.id]: m }
  const ok = await call(m === 'off' ? { id: b.id, ligada: false } : { id: b.id, ligada: true, sombra: m === 'sombra' })
  if (!ok && want.value[b.id] === m) { // outra mudança já pode estar indo
    const rest = { ...want.value }
    delete rest[b.id]
    want.value = rest
  }
}
watch(() => props.bots, () => { want.value = {} })
async function toggleFactory(f) {
  if (!props.canAnswer) return
  if (f.key === 'retry') return props.setRetry()
  await post('/api/ajustes', { login: !f.on }).catch((e) => (msg.value = e.message))
}

// skills instaladas (o texto entra no prompt do bot; a tela mostra o custo)
const allSkills = ref([])
onMounted(async () => {
  try {
    allSkills.value = (await (await fetch('/api/skills')).json()).skills ?? []
  } catch {}
})
const skillOf = (n) => allSkills.value.find((s) => s.nome === n)
const kTokens = (n) => (n >= 1000 ? `${(n / 1000).toLocaleString(undefined, { maximumFractionDigits: 1 })}k` : String(n))
const costOf = (names) => names.reduce((n, x) => n + (skillOf(x)?.tokens ?? 0), 0)

// a tela do bot
const isNew = computed(() => !!props.selected?.startsWith('novo'))
const bot = computed(() => (props.selected && !isNew.value ? props.bots.find((b) => b.id === props.selected) ?? null : null))
const cases = computed(() => (bot.value ? casesOf(bot.value) : []))
const form = ref(null)
const projects = computed(() => {
  const seen = new Map()
  for (const s of props.sessions) if (s.project?.root && !seen.has(s.project.root)) seen.set(s.project.root, s.project.name)
  if (bot.value?.onde?.raiz && !seen.has(bot.value.onde.raiz)) seen.set(bot.value.onde.raiz, bot.value.onde.nome)
  return [...seen].map(([root, name]) => ({ root, name })).sort((a, b) => a.name.localeCompare(b.name))
})
const named = computed(() => props.sessions.filter((s) => s.name).slice().sort((a, b) => a.name.localeCompare(b.name)))
const formDe = (b) => (b ? { nome: b.nome ?? '', titulo: b.titulo ?? '', proposito: b.proposito ?? '', modelo: b.agente?.modelo ?? '',
                             pode: [...(b.agente?.pode ?? [])], skills: [...(b.skills ?? [])], tipo: b.onde?.tipo ?? 'todas',
                             raiz: b.onde?.raiz ?? projects.value[0]?.root ?? '', sessionId: b.onde?.sessionId ?? named.value[0]?.sessionId ?? '' } : null)
function fill() {
  msg.value = ''
  editing.value = null
  skillSug.value = null
  adding.value = false
  delAsk.value = false // a confirmação era do bot de antes
  form.value = formDe(bot.value)
}
const changed = computed(() => {
  const f = form.value
  const b = bot.value
  if (!f || !b) return false
  return f.nome !== (b.nome ?? '') || f.titulo !== (b.titulo ?? '') || f.proposito !== (b.proposito ?? '') || f.modelo !== (b.agente?.modelo ?? '') ||
    f.pode.join() !== (b.agente?.pode ?? []).join() || f.skills.join() !== (b.skills ?? []).join() || f.tipo !== (b.onde?.tipo ?? 'todas') ||
    (f.tipo === 'projeto' && f.raiz !== b.onde?.raiz) || (f.tipo === 'sessao' && f.sessionId !== b.onde?.sessionId)
})
const canSave = computed(() => form.value?.nome.trim() && changed.value && !busy.value)
const backToShadow = computed(() => bot.value && modeOf(bot.value) === 'age' && form.value &&
  (form.value.modelo !== (bot.value.agente?.modelo ?? '') || form.value.pode.join() !== (bot.value.agente?.pode ?? []).join()))
function togglePode(k) {
  const f = form.value
  f.pode = f.pode.includes(k) ? f.pode.filter((x) => x !== k) : CAN.map(([x]) => x).filter((x) => x === k || f.pode.includes(x))
}
async function save() {
  if (!canSave.value) return
  const f = form.value
  const onde = f.tipo === 'todas' ? { tipo: 'todas' } : f.tipo === 'projeto' ? { tipo: 'projeto', raiz: f.raiz } : { tipo: 'sessao', sessionId: f.sessionId }
  busy.value = 'save'
  const enviado = JSON.stringify(f)
  const ok = await call({ id: bot.value.id, nome: f.nome, titulo: f.titulo, proposito: f.proposito, onde, skills: f.skills,
               agente: f.modelo ? { modelo: f.modelo, pode: f.pode } : null })
  busy.value = ''
  if (!ok) return
  const stop = watch(bot, () => { // o servidor pode ter aparado o texto: o formulário fica como ele gravou, se você não mexeu de novo
    stop()
    if (JSON.stringify(form.value) === enviado) form.value = formDe(bot.value)
  })
}
const delAsk = ref(false)
async function remove() {
  if (!delAsk.value) return (delAsk.value = true)
  delAsk.value = false
  if (await call({ id: bot.value.id, apagar: true })) emit('open', null)
}

// os casos: cada um salva sozinho; editar o texto põe só ele de volta na sombra
const editing = ref(null) // id do caso, ou 'novo'
const cform = ref({ quando: '', faca: '' })
const delCase = ref('')
function editCase(r) {
  editing.value = r ? r.id : 'novo'
  cform.value = { quando: r?.quando ?? '', faca: r?.faca ?? '' }
  delCase.value = ''
}
async function saveCase() {
  const c = cform.value
  if (!c.quando.trim() || !c.faca.trim() || busy.value) return
  busy.value = 'case'
  const ok = await call(editing.value === 'novo' ? { bot: bot.value.id, quando: c.quando, faca: c.faca } : { id: editing.value, quando: c.quando, faca: c.faca })
  busy.value = ''
  if (ok && cform.value === c) editing.value = null // você já abriu outro caso: o texto dele fica
}
async function removeCase(r) {
  if (delCase.value !== r.id) return (delCase.value = r.id)
  delCase.value = ''
  if ((await call({ id: r.id, apagar: true })) && editing.value === r.id) editing.value = null
}
const ownShadow = (r) => bot.value && modeOf(bot.value) === 'age' && r.sombra
function caseStat(r) {
  if (modeOf(bot.value) === 'sombra' || ownShadow(r)) return { text: shadowText(r.iguais ?? 0, (r.iguais ?? 0) + (r.diferentes ?? 0)), shadow: true }
  return { text: r.usos ? tn(r.usos, 'acted once', 'acted {n} times', {}) : t('has not acted yet') }
}

// skills do bot
const adding = ref(false)
const skillSug = ref(null) // { instaladas, online }
const copied = ref('')
const notChosen = computed(() => allSkills.value.filter((s) => !form.value?.skills.includes(s.nome)))
function addSkill(n) {
  if (n && !form.value.skills.includes(n) && form.value.skills.length < MAX_SKILLS) form.value.skills.push(n)
  adding.value = false
}
const dropSkill = (n) => (form.value.skills = form.value.skills.filter((x) => x !== n))
async function suggestSkills() {
  if (busy.value) return
  busy.value = 'skills'
  msg.value = ''
  try {
    const f = form.value
    skillSug.value = await post('/api/regras', { sugerirSkills: { titulo: f.titulo, proposito: f.proposito, skills: f.skills,
                                                                  casos: cases.value.map((r) => ({ quando: r.quando, faca: r.faca })) } })
  } catch (e) {
    msg.value = e.message
  }
  busy.value = ''
}
async function copy(cmd) {
  try {
    await navigator.clipboard.writeText(cmd)
    copied.value = cmd
  } catch {}
}

watch([() => props.selected, () => !!bot.value], fill, { immediate: true })

// novo bot: um parágrafo, a IA monta, você confere e cria em sombra
const para = ref('')
const draft = ref(null)
const fromRule = computed(() => (isNew.value ? props.regras.find((r) => r.id === props.selected.split(':')[1]) ?? null : null))
watch(() => props.selected, () => {
  draft.value = null
  para.value = fromRule.value ? `${fromRule.value.quando}: ${fromRule.value.faca}` : ''
}, { immediate: true })
function withFrom(list) {
  const r = fromRule.value
  const out = list.map((a) => ({ ...a, on: true }))
  return r && !out.some((a) => a.id === r.id) ? [{ id: r.id, quando: r.quando, faca: r.faca, on: true }, ...out] : out
}
async function makeDraft() {
  if (!para.value.trim() || busy.value) return
  busy.value = 'draft'
  msg.value = ''
  const antes = JSON.stringify(draft.value)
  try {
    const d = (await post('/api/regras', { rascunhoBot: para.value })).bot
    if (JSON.stringify(draft.value) === antes) draft.value = { ...d, assumir: withFrom(d.assumir) } // começou a escrever na mão enquanto a IA montava: vale o seu
  } catch (e) {
    msg.value = e.message
  }
  busy.value = ''
}
function blank() {
  msg.value = ''
  draft.value = { nome: '', titulo: '', proposito: para.value.trim(), agente: { modelo: 'sonnet', pode: ['arquivos'] }, skills: [],
                  casos: [{ quando: '', faca: '' }], assumir: withFrom([]) }
}
const draftCases = computed(() => (draft.value?.casos ?? []).filter((c) => c.quando.trim() && c.faca.trim()))
const canCreate = computed(() => draft.value?.nome.trim() && (draftCases.value.length || draft.value.assumir.some((a) => a.on)) && !busy.value)
async function create() {
  if (!canCreate.value) return
  const d = draft.value
  busy.value = 'create'
  msg.value = ''
  try {
    const r = await post('/api/regras', { bot: { nome: d.nome, titulo: d.titulo, proposito: d.proposito, agente: d.agente, skills: d.skills,
                                                 onde: { tipo: 'todas' }, sombra: true },
                                          casos: draftCases.value, assumir: d.assumir.filter((a) => a.on).map((a) => a.id) })
    if (r.regra?.id) emit('open', r.regra.id)
  } catch (e) {
    msg.value = e.message
  }
  busy.value = ''
}

// o que ele fez
const runs = ref([])
async function loadRuns() {
  runs.value = []
  if (!bot.value) return
  try {
    runs.value = (await (await fetch(`/api/bots/${encodeURIComponent(bot.value.id)}`)).json()).runs ?? []
  } catch {}
}
watch([() => bot.value?.id, () => bot.value && sum(bot.value, 'iguais'), () => bot.value && sum(bot.value, 'usos')], loadRuns, { immediate: true })
const lesson = (x) => (x.question ? t('When the session asked “{q}”, the answer was “{a}”.', { q: x.question.slice(0, 120), a: x.reply.slice(0, 120) })
  : t('The answer was “{a}”, not “{m}”.', { a: x.reply.slice(0, 120), m: (x.mensagem ?? '').slice(0, 120) }))
function outcome(x) {
  if (x.status === 'rodando') return { text: t('working on it…') }
  if (x.status === 'erro') return { text: t('could not finish: {error}', { error: x.erro }), bad: true }
  if (x.fica_comigo) return { text: t('left it with you') }
  if (x.verdict === 'igual') return { text: t('✓ you answered the same'), ok: true }
  if (x.verdict === 'diferente') return { text: x.reply ? t('✗ you answered “{reply}”', { reply: x.reply }) : t('✗ you answered differently'), bad: true }
  if (x.verdict === 'auto' || x.modo === 'age') return { text: t('sent to the session') }
  if (x.verdict === 'escolha') return { text: t('this choice is yours') }
  if (x.verdict === 'neutro') return { text: t('you followed the next step') }
  return { text: t('waiting for your answer') }
}
</script>

<template>
  <section class="bt view on" aria-labelledby="bt-h">
    <!-- a lista -->
    <template v-if="!selected">
      <div class="bt-head">
        <h2 id="bt-h">{{ t('Bots') }}</h2>
        <span class="bt-acts">
          <button type="button" class="btn text bt-new" :disabled="!canAnswer || learnBusy" :aria-busy="learnBusy" @click="learnBots">{{ learnBusy ? t('Reading {n} days…', { n: DAYS }) : t('Suggest a bot') }}</button>
          <button type="button" class="btn rec bt-new" :disabled="!canAnswer" @click="emit('open', 'novo')">{{ t('New bot') }}</button>
        </span>
      </div>
      <p v-if="msg" class="mono note err" role="alert">{{ msg }}</p>
      <div v-if="uso" class="bt-week">
        <div class="bt-wt"><span><b>{{ uso.semana }}%</b> {{ t('of the week used') }}</span><span v-if="uso.renova" class="mono">{{ t('renews in {time}', { time: left(uso.renova) }) }}</span></div>
        <div class="bt-bar" aria-hidden="true"><i :style="{ width: uso.sessoes + '%' }"></i><i v-for="p in parts" :key="p.id" :style="{ width: p.pct + '%', background: p.cor }"></i></div>
        <div class="bt-leg"><span><i></i>{{ t('your sessions') }} {{ pct(uso.sessoes) }}</span><span v-for="p in parts" :key="p.id"><i :style="{ background: p.cor }"></i>{{ p.nome }} {{ pct(p.pct) }}</span></div>
      </div>

      <template v-for="[k, label, items] in groups" :key="k">
        <template v-if="k === 'age' || items.length || (k === 'off' && factory.some((f) => !f.on))">
          <h3 class="bt-g">{{ label }} <span class="mono">{{ items.length + factory.filter((f) => (k === 'age' ? f.on : k === 'off' && !f.on)).length }}</span></h3>
          <div class="bt-list" :class="{ dim: k === 'off' }">
            <div v-for="b in items" :key="b.id" class="bt-row bt-link" data-toque @click="emit('open', b.id)">
              <span class="bt-who"><button type="button" class="bt-nm" @click.stop="emit('open', b.id)">{{ at(b) }}</button><span>{{ b.titulo }}</span></span>
              <span class="bt-tag mono">{{ tag(b) }}<b v-if="usoOf(b)" class="bt-pct">{{ pct(usoOf(b).pct) }}</b></span>
              <ul class="bt-what bt-cases"><li v-for="r in casesOf(b)" :key="r.id">{{ r.quando }}</li></ul>
              <span v-if="b.skills?.length" class="bt-sk"><span v-for="s in b.skills" :key="s" class="mono">{{ s }}</span></span>
              <span class="mono bt-stat">{{ stat(b) }}</span>
              <button v-if="k === 'sombra'" type="button" class="more up bt-act" :disabled="!canAnswer" @click.stop="setMode(b, 'age')">{{ t('Let it act') }}</button>
            </div>
            <div v-for="f in factory.filter((x) => (k === 'age' ? x.on : k === 'off' && !x.on))" :key="f.key" class="bt-row">
              <span class="bt-who"><b>@{{ f.nome }}</b><span>{{ f.titulo }}</span></span>
              <span class="bt-tag mono">{{ t('No Claude') }}</span>
              <p class="bt-what">{{ f.text }}</p>
              <label class="pick-row bt-tg"><input type="checkbox" role="switch" :checked="f.on" :disabled="!canAnswer" :aria-label="t('@{name} on', { name: f.nome })" @change="toggleFactory(f)" /><span class="tgl" aria-hidden="true"></span></label>
            </div>
          </div>
        </template>
      </template>

      <p v-if="learn?.erro" class="mono note err" role="alert">{{ learn.erro }}</p>
      <template v-if="suggest.length || botSugs.length || (learn?.at && !learnBusy)">
        <h3 class="bt-g">{{ t('Jarbas suggests') }}</h3>
        <p v-if="learn?.at && !learnBusy && !botSugs.length" class="mono note bt-none">{{ t('No task repeats enough in {n} days to become a bot.', { n: learn.dias }) }}</p>
        <div class="bt-list">
          <div v-for="x in botSugs" :key="x.id" class="bt-row bt-sb">
            <span class="bt-who"><b>@{{ x.nome }}</b><span>{{ x.titulo }}</span></span>
            <span class="bt-tag mono">{{ tag(x) }}</span>
            <ul class="bt-what bt-cases">
              <li v-for="c in x.casos" :key="c.faca">{{ c.quando }} <span class="mono bt-n">· {{ tn(c.vezes, 'once', '{n} times', {}) }}</span></li>
              <li v-for="a in x.assumir" :key="a.id">{{ a.quando }} <span class="mono bt-n">· {{ t('your instruction') }}</span></li>
            </ul>
            <span class="mono bt-stat">{{ x.projetos.join(', ') }}</span>
            <span class="bt-act bt-sacts">
              <button type="button" class="btn text bt-sm" :disabled="!canAnswer" @click="dropSug(x)">{{ t('Discard') }}</button>
              <button type="button" class="btn rec bt-sm" :disabled="!canAnswer" @click="createSug(x)">{{ t('Create in shadow') }}</button>
            </span>
          </div>
          <div v-for="r in suggest" :key="r.id" class="bt-row">
            <span class="bt-who"><span class="bt-sug">{{ t('Your instruction') }}</span></span>
            <p class="bt-what">{{ r.quando }} → {{ r.faca }}</p>
            <span class="mono bt-stat">{{ r.usos ? tn(r.usos, 'used once', 'used {n} times', {}) : shadowText(r.iguais ?? 0, (r.iguais ?? 0) + (r.diferentes ?? 0)) }}</span>
            <button type="button" class="more up bt-act" :disabled="!canAnswer" @click="emit('open', 'novo:' + r.id)">{{ t('Make it a bot') }}</button>
          </div>
        </div>
      </template>
      <p v-if="!bots.length" class="mono note bt-empty">{{ t('No bots of your own yet. A bot has a name, a purpose and cases: “@Validator” checks what the session delivered before you look. It starts in shadow.') }}</p>
    </template>

    <!-- novo bot -->
    <template v-else-if="isNew">
      <button type="button" class="linkish bt-back" @click="emit('open', null)">← {{ t('Bots') }}</button>
      <h2 class="bt-h2">{{ t('New bot') }}</h2>
      <label class="bt-f bt-para"><span class="bt-k">{{ t('What does it have to do?') }}</span>
        <textarea v-model="para" rows="3" maxlength="1200" :placeholder="t('E.g.: When a front-end session finishes a screen, open it in the browser and compare it with the mockup I approved.')"></textarea></label>
      <div class="bt-save bt-mk1">
        <button type="button" class="btn" :class="draft ? 'text' : 'rec'" :disabled="!canAnswer || !para.trim() || !!busy" :aria-busy="busy === 'draft'" @click="makeDraft">{{ busy === 'draft' ? t('Putting it together…') : draft ? t('Build again') : t('Build the bot') }}</button>
        <button v-if="!draft" type="button" class="btn text" :disabled="!canAnswer" @click="blank">{{ t('Write it by hand') }}</button>
      </div>
      <p v-if="msg" class="mono note err" role="alert">{{ msg }}</p>

      <div v-if="draft" class="bt-draft" :inert="busy === 'create'">
        <div class="bt-dtop">
          <label class="bt-at bt-dat"><span aria-hidden="true">@</span><input v-model="draft.nome" maxlength="24" :placeholder="t('Name')" :aria-label="t('Bot name')" autocapitalize="off" autocorrect="off" spellcheck="false" /></label>
          <input v-model="draft.titulo" class="bt-title" maxlength="40" :placeholder="t('What it does, in a few words')" :aria-label="t('Task')" />
          <span class="bt-tag mono">{{ tag(draft) }}</span>
        </div>
        <label class="bt-f"><span class="bt-k">{{ t('What it is for') }}</span>
          <textarea v-model="draft.proposito" rows="2" maxlength="400"></textarea></label>
        <div class="bt-f"><span class="bt-k">{{ t('Cases') }}</span>
          <div v-for="(c, i) in draft.casos" :key="c" class="bt-case bt-dcase">
            <label class="bt-cq"><span>{{ t('When') }}</span><textarea v-model="c.quando" rows="1" maxlength="200" :aria-label="t('When')"></textarea></label>
            <textarea v-model="c.faca" rows="2" maxlength="400" :aria-label="t('What it does')"></textarea>
            <button type="button" class="bt-lx" :aria-label="t('Remove case')" @click="draft.casos.splice(i, 1)">×</button>
          </div>
          <button v-if="draft.casos.length < 8" type="button" class="more up" @click="draft.casos.push({ quando: '', faca: '' })">+ {{ t('Case') }}</button>
        </div>
        <div v-if="draft.skills.length" class="bt-f"><span class="bt-k">{{ t('Suggested skills') }} <span class="mono bt-n">~{{ kTokens(costOf(draft.skills)) }} {{ t('tokens') }}</span></span>
          <span class="bt-sk"><span v-for="s in draft.skills" :key="s" class="mono">{{ s }} <button type="button" class="bt-skx" :aria-label="t('Remove')" @click="draft.skills = draft.skills.filter((x) => x !== s)">×</button></span></span></div>
        <div v-if="draft.assumir.length" class="bt-f"><span class="bt-k">{{ t('Your instructions it takes over') }}</span>
          <label v-for="a in draft.assumir" :key="a.id" class="bt-chk bt-pull"><input v-model="a.on" type="checkbox" /> <span>{{ a.quando }} → {{ a.faca }}</span></label></div>
        <div class="bt-save">
          <span class="rl-grow"></span>
          <button type="button" class="btn rec" :disabled="!canCreate || !canAnswer" @click="create">{{ busy === 'create' ? t('Saving…') : t('Create in shadow') }}</button>
        </div>
      </div>
    </template>

    <!-- um bot -->
    <template v-else-if="bot && form">
      <button type="button" class="linkish bt-back" @click="emit('open', null)">← {{ t('Bots') }}</button>
      <div class="bt-top">
        <div class="bt-name">
          <label class="bt-at"><span aria-hidden="true">@</span><input v-model="form.nome" maxlength="24" :placeholder="t('Name')" :aria-label="t('Bot name')" autocapitalize="off" autocorrect="off" spellcheck="false" /></label>
          <input v-model="form.titulo" class="bt-title" maxlength="40" :placeholder="t('What it does, in a few words')" :aria-label="t('Task')" />
        </div>
        <span class="seg bt-mode" role="group" :aria-label="t('Mode')">
          <button v-for="[k, lb] in [['off', t('Off')], ['sombra', t('Shadow')], ['age', t('Act')]]" :key="k" type="button" :class="{ on: modeOf(bot) === k, age: k === 'age' }"
                  :aria-pressed="modeOf(bot) === k" :disabled="!canAnswer" @click="setMode(bot, k)">{{ lb }}</button>
        </span>
      </div>
      <p v-if="bot.nome" class="bt-call">{{ t('Call it in Ask Jarbas:') }} <button type="button" class="bt-cmd mono" @click="emit('ask', '@' + bot.nome + ' ')">@{{ bot.nome }} …</button></p>

      <dl v-if="usoOf(bot)" class="bt-uso">
        <div><dd>{{ pct(usoOf(bot).pct) }}</dd><dt>{{ t('of your week') }}</dt></div>
        <div><dd>{{ usoOf(bot).rodadas }}</dd><dt>{{ tn(usoOf(bot).rodadas, 'run', 'runs', {}) }}</dt></div>
        <div><dd>{{ pct(usoOf(bot).pct / usoOf(bot).rodadas) }}</dd><dt>{{ t('per run') }}</dt></div>
      </dl>

      <div class="bt-grid">
        <div class="bt-col">
          <label class="bt-f"><span class="bt-k">{{ t('What it is for') }}</span>
            <textarea v-model="form.proposito" rows="3" maxlength="400" :placeholder="t('E.g.: Check for real what the session delivered before I look. Only call me if something broke.')"></textarea>
            <small>{{ t('Jarbas reads this to pick the bot, and it goes into the bot’s prompt.') }}</small></label>
          <div class="bt-f"><span class="bt-k">{{ t('Cases') }} <span class="mono bt-n">{{ cases.length }}</span></span>
            <div class="bt-cases-l">
              <div v-for="r in cases" :key="r.id" class="bt-case" :inert="busy === 'case'">
                <template v-if="editing === r.id">
                  <label class="bt-cq"><span>{{ t('When') }}</span><textarea v-model="cform.quando" rows="2" maxlength="200" :aria-label="t('When')"></textarea></label>
                  <textarea v-model="cform.faca" rows="3" maxlength="400" :aria-label="t('What it does')"></textarea>
                  <small v-if="modeOf(bot) === 'age' && !r.sombra" class="bt-n">{{ t('Changing the text puts only this case back in shadow.') }}</small>
                  <span class="bt-cft">
                    <button type="button" class="btn rec bt-sm" :disabled="!canAnswer || !cform.quando.trim() || !cform.faca.trim() || !!busy" @click="saveCase">{{ t('Save') }}</button>
                    <button type="button" class="btn text bt-sm" @click="editing = null">{{ t('Cancel') }}</button>
                    <span class="rl-grow"></span>
                    <button type="button" class="btn text bt-sm bt-del" :disabled="!canAnswer" @click="removeCase(r)">{{ delCase === r.id ? t('Really delete?') : t('Delete') }}</button>
                  </span>
                </template>
                <template v-else>
                  <p class="bt-cq"><span>{{ t('When') }}</span> <b>{{ r.quando }}</b></p>
                  <p class="bt-cf">{{ r.faca }}</p>
                  <span class="bt-cft">
                    <span class="mono bt-n" :class="{ warn: caseStat(r).shadow }">{{ caseStat(r).text }}</span>
                    <span class="rl-grow"></span>
                    <button v-if="ownShadow(r)" type="button" class="more up" :disabled="!canAnswer" @click="call({ id: r.id, sombra: false })">{{ t('Let it act') }}</button>
                    <button type="button" class="linkish bt-ed" :disabled="!canAnswer" @click="editCase(r)">{{ t('Edit') }}</button>
                  </span>
                </template>
              </div>
              <div v-if="editing === 'novo'" class="bt-case" :inert="busy === 'case'">
                <label class="bt-cq"><span>{{ t('When') }}</span><textarea v-model="cform.quando" rows="2" maxlength="200" :aria-label="t('When')" :placeholder="t('E.g.: the session asks whether it can commit')"></textarea></label>
                <textarea v-model="cform.faca" rows="3" maxlength="400" :aria-label="t('What it does')" :placeholder="t('E.g.: Read the diff, run the tests and say what is broken before the commit.')"></textarea>
                <span class="bt-cft">
                  <button type="button" class="btn rec bt-sm" :disabled="!canAnswer || !cform.quando.trim() || !cform.faca.trim() || !!busy" @click="saveCase">{{ t('Add') }}</button>
                  <button type="button" class="btn text bt-sm" @click="editing = null">{{ t('Cancel') }}</button>
                </span>
              </div>
              <button v-else-if="cases.length < 8" type="button" class="btn text bt-sm bt-addc" :disabled="!canAnswer" @click="editCase(null)">+ {{ t('Case') }}</button>
            </div>
          </div>
        </div>
        <div class="bt-col">
          <div class="bt-f"><span class="bt-k">{{ t('Model') }}</span>
            <span class="seg" role="group" :aria-label="t('Model')">
              <button v-for="[k, lb] in MODELS" :key="k" type="button" :class="{ on: form.modelo === k }" :aria-pressed="form.modelo === k" @click="form.modelo = k">{{ t(lb) }}</button>
            </span></div>
          <div v-if="form.modelo" class="bt-f bt-skf"><span class="bt-k bt-kk">{{ t('Skills') }} <span v-if="form.skills.length" class="mono bt-n">~{{ kTokens(costOf(form.skills)) }} {{ t('tokens per run') }}</span></span>
            <div v-for="s in form.skills" :key="s" class="bt-skrow"><b class="mono">{{ s }}</b><span>{{ skillOf(s)?.descricao }}</span>
              <span class="mono bt-n">{{ kTokens(skillOf(s)?.tokens ?? 0) }}</span>
              <button type="button" class="bt-lx" :aria-label="t('Remove')" @click="dropSkill(s)">×</button></div>
            <span class="bt-sacts">
              <button type="button" class="btn text bt-sm" :disabled="!canAnswer || !!busy" :aria-busy="busy === 'skills'" @click="suggestSkills">{{ busy === 'skills' ? t('Looking…') : t('Suggest skills') }}</button>
              <button v-if="form.skills.length < MAX_SKILLS && notChosen.length" type="button" class="btn text bt-sm" @click="adding = !adding">{{ t('Add') }}</button>
            </span>
            <select v-if="adding" class="rl-sel" :aria-label="t('Skills')" @change="addSkill($event.target.value)">
              <option value="">{{ t('Choose a skill') }}</option>
              <option v-for="s in notChosen" :key="s.nome" :value="s.nome">{{ s.nome }}</option>
            </select>
            <div v-if="skillSug" class="bt-sksug">
              <p v-if="!skillSug.instaladas.length && !skillSug.online.length" class="mono note">{{ t('No skill matches this bot.') }}</p>
              <div v-for="s in skillSug.instaladas.filter((x) => !form.skills.includes(x.nome))" :key="s.nome" class="bt-skrow"><b class="mono">{{ s.nome }}</b><span>{{ s.descricao }}</span>
                <button type="button" class="more up" :disabled="form.skills.length >= MAX_SKILLS" @click="addSkill(s.nome)">{{ t('Add') }}</button></div>
              <template v-if="skillSug.online.length">
                <span class="bt-k bt-on">{{ t('Not installed, on skills.sh') }}</span>
                <div v-for="s in skillSug.online" :key="s.url" class="bt-skon">
                  <span><a :href="s.url" target="_blank" rel="noopener noreferrer" class="mono">{{ s.fonte }}@{{ s.nome }}</a> <span class="mono bt-n">{{ tn(s.instalacoes, '1 install', '{n} installs', { n: s.instalacoes.toLocaleString() }) }}</span></span>
                  <button type="button" class="bt-cmd mono" @click="copy(s.comando)">{{ copied === s.comando ? t('Copied') : s.comando }}</button>
                </div>
                <small>{{ t('Jarbas does not install anything: copy the command, run it in your terminal and add the skill here.') }}</small>
              </template>
            </div>
            <small>{{ t('A skill teaches the bot but does not unlock tools: commands stay on the list below.') }}</small></div>
          <div v-if="form.modelo" class="bt-f"><span class="bt-k">{{ t('Can use') }}</span>
            <label class="bt-chk"><input type="checkbox" checked disabled /> {{ t('Read the session') }}</label>
            <label v-for="[k, lb] in CAN" :key="k" class="bt-chk"><input type="checkbox" :checked="form.pode.includes(k)" @change="togglePode(k)" /> {{ t(lb) }}</label>
            <small>{{ t('In shadow it only reads: no edits, no srv up, no clicks.') }}</small></div>
          <div class="bt-f"><span class="bt-k">{{ t('Where') }}</span>
            <span class="seg" role="group" :aria-label="t('Where')">
              <button type="button" :class="{ on: form.tipo === 'todas' }" :aria-pressed="form.tipo === 'todas'" @click="form.tipo = 'todas'">{{ t('All sessions') }}</button>
              <button type="button" :class="{ on: form.tipo === 'projeto' }" :aria-pressed="form.tipo === 'projeto'" :disabled="!projects.length" @click="form.tipo = 'projeto'">{{ t('Project') }}</button>
              <button type="button" :class="{ on: form.tipo === 'sessao' }" :aria-pressed="form.tipo === 'sessao'" :disabled="!named.length" @click="form.tipo = 'sessao'">{{ t('Session') }}</button>
            </span>
            <select v-if="form.tipo === 'projeto'" v-model="form.raiz" class="rl-sel" :aria-label="t('Project')"><option v-for="p in projects" :key="p.root" :value="p.root">{{ p.name }}</option></select>
            <select v-if="form.tipo === 'sessao'" v-model="form.sessionId" class="rl-sel" :aria-label="t('Session')"><option v-for="s in named" :key="s.sessionId" :value="s.sessionId">{{ s.name }}</option></select>
            <small>{{ t('It only sends on its own in sessions set to Act.') }}</small></div>
          <div class="bt-f"><span class="bt-k">{{ t('Limit') }}</span><span class="bt-v">{{ t('10 per hour · 2 bots at a time · up to 5 min each') }}</span></div>
          <div class="bt-f"><span class="bt-k">{{ t('Always with you, in any bot') }}</span>
            <span class="bt-never"><span v-for="w in NEVER" :key="w" class="mono">{{ t(w) }}</span></span></div>
        </div>
      </div>

      <div v-if="bot.licoes?.length" class="bt-f bt-les">
        <span class="bt-k">{{ t('Lessons') }}</span>
        <p v-for="x in bot.licoes" :key="x" class="bt-l"><span>{{ x }}</span>
          <button type="button" class="bt-lx" :disabled="!canAnswer" :aria-label="t('Remove lesson')" @click="call({ id: bot.id, licoes: bot.licoes.filter((y) => y !== x) })">×</button></p>
        <small>{{ t('They go into the bot’s prompt, up to 5.') }}</small>
      </div>
      <p v-if="backToShadow" class="mono note">{{ t('Saving goes back to shadow: it acts again after you see it match you.') }}</p>
      <p v-if="msg" class="mono note err" role="alert">{{ msg }}</p>
      <div class="bt-save">
        <button type="button" class="btn rec" :disabled="!canSave || !canAnswer" @click="save">{{ busy === 'save' ? t('Saving…') : t('Save') }}</button>
        <button v-if="changed" type="button" class="btn text" :disabled="busy === 'save'" @click="fill">{{ t('Undo changes') }}</button>
        <span class="rl-grow"></span>
        <button type="button" class="btn text bt-del" :disabled="!canAnswer" @click="remove">{{ delAsk ? t('Really delete?') : t('Delete') }}</button>
      </div>

      <section class="bt-hist" aria-labelledby="bt-hh">
        <h3 id="bt-hh" class="bt-g">{{ t('What it did') }} <span class="mono">{{ runs.length }}</span></h3>
        <p v-if="!runs.length" class="mono note">{{ t('Nothing yet. It works when a session stops in one of its cases.') }}</p>
        <div v-for="x in runs" :key="x.ruleId + x.sessionId + x.since" class="bt-run">
          <span class="mono bt-rt"><span>{{ clock(x.at) }} · {{ x.session }}</span><span>{{ runCost(x) }}</span></span>
          <p v-if="x.question" class="bt-q">{{ x.question }}</p>
          <p v-if="x.mensagem" class="bt-m">{{ at(bot) }}: “{{ x.mensagem }}”</p>
          <span class="mono bt-out" :class="{ ok: outcome(x).ok, bad: outcome(x).bad }">{{ outcome(x).text }}</span>
          <template v-if="x.verdict === 'diferente' && x.reply">
            <span v-if="bot.licoes?.includes(lesson(x))" class="mono bt-out">{{ t('became a lesson') }}</span>
            <button v-else type="button" class="more up bt-mk" :disabled="!canAnswer" @click="call({ id: bot.id, licao: lesson(x) })">{{ t('Make it a lesson') }}</button>
          </template>
        </div>
      </section>
    </template>
    <p v-else class="mono note">{{ t('That bot no longer exists.') }} <button type="button" class="linkish" @click="emit('open', null)">{{ t('Bots') }}</button></p>
  </section>
</template>

<style>
.bt { flex-direction: column; gap: 0; max-width: 880px; width: 100%; margin: 0 auto; }
.bt-head { display: flex; align-items: center; justify-content: space-between; gap: 16px; margin-bottom: 8px; }
.bt-head h2, .bt-h2 { margin: 0; font-size: 32px; line-height: 36px; font-weight: 400; letter-spacing: -0.8px; }
.bt-head .btn.bt-new { flex: none; height: 40px; min-height: 0; padding: 0 20px; }
.bt-week { display: flex; flex-direction: column; gap: 8px; margin-top: 12px; }
.bt-wt, .bt-rt { display: flex; justify-content: space-between; align-items: baseline; gap: 4px 16px; }
.bt-wt { flex-wrap: wrap; color: var(--muted); }
.bt-wt b { font-size: 22px; font-weight: 400; letter-spacing: -0.4px; color: var(--ink); }
.bt-bar { display: flex; height: 10px; border-radius: 5px; overflow: hidden; background: var(--rule); }
.bt-bar i, .bt-leg i { background: var(--muted); }
.bt-leg { display: flex; flex-wrap: wrap; gap: 4px 18px; font-size: 12.5px; color: var(--body); }
.bt-leg span { display: flex; align-items: center; gap: 6px; }
.bt-leg i { width: 9px; height: 9px; border-radius: 2px; }
.bt-pct { margin-left: 12px; font-weight: 400; color: var(--ink); }
.bt-uso { display: flex; flex-wrap: wrap; gap: 8px 28px; margin: 20px 0 0; padding: 14px 0; border-top: 1px solid var(--rule); border-bottom: 1px solid var(--rule); }
.bt-uso > div { display: flex; flex-direction: column; }
.bt-uso dd { margin: 0; font-size: 22px; line-height: 28px; letter-spacing: -0.4px; }
.bt-uso dt { font-size: 12.5px; color: var(--muted); }
.bt-g { margin: 28px 0 8px; font-size: 15px; font-weight: 500; display: flex; gap: 8px; align-items: baseline; }
.bt-list { display: flex; flex-direction: column; border-top: 1px solid var(--rule); }
.bt-list.dim .bt-who, .bt-list.dim .bt-what { color: var(--muted); }
.bt-row { display: grid; grid-template-columns: minmax(0, 1fr) auto; grid-template-areas: 'who tag' 'what act' 'sk act' 'stat act'; column-gap: 16px; row-gap: 6px;
  align-items: center; padding: 14px 4px; border: 0; border-bottom: 1px solid var(--rule); background: none; color: var(--ink); text-align: left; font: inherit; }
.bt-link { cursor: pointer; }
.bt-link:hover .bt-nm { color: var(--orange-ink); }
.bt-nm { border: 0; background: none; padding: 0; font: inherit; font-weight: 500; color: var(--ink); cursor: pointer; }
.bt-nm:focus-visible { outline: 2px solid var(--accent-ink); outline-offset: 2px; }
.bt-who { grid-area: who; display: flex; align-items: baseline; gap: 10px; min-width: 0; }
.bt-who b { font-weight: 500; }
.bt-who span { color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.bt-tag { grid-area: tag; justify-self: end; text-align: right; }
.bt-what { grid-area: what; margin: 0; color: var(--body); font-size: 14px; line-height: 20px; }
.bt-cases { list-style: none; padding: 0; display: flex; flex-direction: column; gap: 2px; }
.bt-cases li::before { content: '· '; color: var(--muted); }
.bt-sk { grid-area: sk; display: flex; flex-wrap: wrap; gap: 6px; }
.bt-sk > span { border: 1px solid var(--line); border-radius: 10px; padding: 1px 8px; color: var(--orange-ink); display: inline-flex; align-items: center; gap: 4px; }
.bt-skx { border: 0; background: none; color: var(--muted); padding: 0 0 0 2px; cursor: pointer; font: inherit; }
.bt-stat { grid-area: stat; }
.bt-n { color: var(--muted); font-weight: 400; }
.bt-n.warn { color: var(--orange-ink); }
.bt-act, .bt-tg { grid-area: act; justify-self: end; }
.bt-act { display: inline-flex; align-items: center; }
.bt-empty { margin-top: 24px; max-width: 560px; line-height: 18px; }
.bt-back { align-self: flex-start; margin-bottom: 16px; color: var(--muted); }
.bt-top { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; flex-wrap: wrap; }
.bt-name { display: flex; flex-direction: column; gap: 4px; min-width: 0; flex: 1 1 320px; }
.bt-at { display: flex; align-items: baseline; font-size: 32px; line-height: 40px; letter-spacing: -0.8px; }
.bt-at input, .bt-title { border: 0; border-bottom: 1px solid transparent; background: none; color: var(--ink); font: inherit; padding: 0; min-width: 0; width: 100%; }
.bt-at input:hover, .bt-title:hover { border-bottom-color: var(--line); }
.bt-at input:focus-visible, .bt-title:focus-visible { outline: none; border-bottom-color: var(--ink); }
.bt-title { font-size: 16px; line-height: 24px; color: var(--muted); }
.bt-call { margin: 12px 0 0; color: var(--muted); font-size: 14px; }
.bt-cmd { border: 1px solid var(--line); border-radius: 8px; padding: 2px 8px; background: none; color: var(--ink); cursor: pointer; text-align: left; overflow-wrap: anywhere; }
.bt-cmd:hover { border-color: var(--ink); }
.bt-grid { display: grid; grid-template-columns: minmax(0, 1.2fr) minmax(0, 1fr); gap: 32px; margin-top: 24px; }
.bt-col { display: flex; flex-direction: column; gap: 22px; min-width: 0; }
.bt-f { display: flex; flex-direction: column; gap: 8px; align-items: flex-start; }
.bt-f textarea, .bt-case textarea { width: 100%; box-sizing: border-box; border: 1px solid var(--quiet); border-radius: 14px; padding: 12px 14px; font: inherit; color: var(--ink); background: var(--paper); resize: vertical; }
.bt-f textarea:focus-visible, .bt-case textarea:focus-visible { outline: 2px solid var(--accent-ink); outline-offset: 1px; }
.bt-f small { color: var(--muted); font-size: 12.5px; line-height: 17px; }
.bt-k { font-weight: 500; font-size: 14px; display: flex; gap: 8px; align-items: baseline; }
.bt-kk { width: 100%; justify-content: space-between; }
.bt-v { color: var(--body); font-size: 14px; }
.bt-chk { display: flex; align-items: center; gap: 8px; font-size: 14px; }
.bt-chk input { width: 16px; height: 16px; accent-color: var(--ink); flex: none; }
.bt-pull { align-items: flex-start; color: var(--body); }
.bt-pull input { margin-top: 2px; }
.bt-never { display: flex; flex-wrap: wrap; gap: 6px; }
.bt-never span { border: 1px solid var(--line); border-radius: 10px; padding: 1px 8px; }
.bt-cases-l { display: flex; flex-direction: column; gap: 10px; width: 100%; }
.bt-case { position: relative; border: 1px solid var(--rule); border-radius: 14px; padding: 14px 16px; display: flex; flex-direction: column; gap: 8px; }
.bt-case p { margin: 0; }
.bt-cq { color: var(--muted); font-size: 12.5px; display: flex; flex-direction: column; gap: 4px; }
p.bt-cq { display: block; }
.bt-cq b { color: var(--ink); font-weight: 500; font-size: 14px; }
.bt-cf { color: var(--body); font-size: 14px; line-height: 20px; }
.bt-cft { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.bt-ed { color: var(--orange-ink); font-size: 13px; }
.bt-addc { align-self: flex-start; }
.bt-dcase { padding-right: 40px; width: 100%; box-sizing: border-box; }
.bt-f > .more { align-self: flex-start; margin-left: 0; }
.bt-dcase .bt-lx { position: absolute; top: 10px; right: 8px; }
.bt-skf { width: 100%; }
.bt-skrow { display: flex; align-items: center; gap: 10px; width: 100%; padding: 8px 0; border-top: 1px solid var(--rule); font-size: 13px; }
.bt-skrow:first-of-type { border-top: 0; }
.bt-skrow b { font-weight: 500; font-size: 12.5px; flex: none; }
.bt-skrow > span:not(.bt-n) { color: var(--muted); flex: 1; min-width: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.bt-sksug { display: flex; flex-direction: column; gap: 6px; width: 100%; border: 1px solid var(--rule); border-radius: 14px; padding: 8px 14px 12px; }
.bt-on { margin-top: 8px; }
.bt-skon { display: flex; flex-direction: column; gap: 4px; padding: 6px 0; font-size: 13px; }
.bt-skon a { color: var(--ink); }
.bt-save { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; margin-top: 24px; }
.bt-mk1 { margin-top: 12px; }
.bt-del { border-color: transparent; color: var(--muted); }
.bt-hist { margin-top: 16px; }
.bt-sug { color: var(--muted); }
.bt-acts { display: flex; gap: 8px; flex-wrap: wrap; justify-content: flex-end; }
.bt-what p { margin: 0; }
.bt-what b { font-weight: 500; color: var(--ink); }
.bt-sb { grid-template-areas: 'who tag' 'what what' 'stat act'; }
.bt-sacts { display: flex; gap: 8px; flex-wrap: wrap; }
.bt-head .btn.bt-sm, .bt .btn.bt-sm { flex: none; height: 32px; min-height: 0; padding: 0 14px; font-size: 13px; }
.bt-none { margin: 0 0 8px; }
.bt-mk { align-self: flex-start; }
.bt-les { margin-top: 24px; }
.bt-l { display: flex; align-items: flex-start; gap: 8px; margin: 0; font-size: 14px; color: var(--body); }
.bt-lx { width: 24px; height: 24px; flex: none; border: 0; border-radius: 50%; background: none; color: var(--muted); cursor: pointer; }
.bt-lx:hover { color: var(--ink); }
.bt-para { margin-top: 20px; }
.bt-draft { margin-top: 24px; border: 1px solid var(--line); border-radius: 18px; padding: 18px 20px; display: flex; flex-direction: column; gap: 18px; }
.bt-dtop { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 12px; }
.bt-dat { font-size: 22px; line-height: 30px; flex: 0 1 220px; }
.bt-dtop .bt-title { flex: 1 1 200px; width: auto; }
.bt-dtop .bt-tag { margin-left: auto; }
.bt-draft .bt-save { margin-top: 0; }
.bt-run { display: flex; flex-direction: column; gap: 4px; padding: 12px 0; border-bottom: 1px solid var(--rule); }
.bt-run p { margin: 0; }
.bt-q { color: var(--ink); }
.bt-m { color: var(--body); font-size: 14px; }
.bt-out.ok { color: var(--ink); }
.bt-out.bad { color: var(--orange-ink); }
@media (max-width: 720px) {
  .bt-head h2, .bt-h2 { font-size: 26px; }
  .bt-grid { grid-template-columns: minmax(0, 1fr); gap: 20px; }
  .bt-at { font-size: 26px; line-height: 34px; }
  .bt-row, .bt-sb { grid-template-areas: 'who who' 'tag tag' 'what what' 'sk sk' 'stat act'; }
  .bt-tag { justify-self: start; text-align: left; }
}
</style>

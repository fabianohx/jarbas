<script setup>
// Instruções suas (~/.jarbas/regras.json): em Ajustes, todas, agrupadas por onde valem; na tela da sessão, só as que
// valem ali, e a nova começa em "esta sessão". Toda nova começa em sombra até ficar igual a você 3 vezes.
import { computed, nextTick, ref } from 'vue'
import { clock, post } from './api.js'
import { t, tn } from './i18n.js'

const props = defineProps({
  rules: { type: Array, default: () => [] },
  sessions: { type: Array, default: () => [] },
  canAnswer: Boolean,
  session: { type: Object, default: null },
  learn: { type: Object, default: null }, // "Aprender com você" (só em Ajustes): { sugestoes, lendo, at, dias, lidas, curtas, erro }
})
const PROMOTE = 3
const msg = ref('')
const form = ref(null) // { id?, texto, quando, faca, tipo, raiz, sessionId, understood }
const thinking = ref(false)
const saving = ref(false)
const menu = ref('')
const delAsk = ref('')
const want = ref({}) // id → ligada, até o retrato novo confirmar

const projects = computed(() => {
  const seen = new Map()
  for (const s of props.sessions) if (s.project?.root && !seen.has(s.project.root)) seen.set(s.project.root, s.project.name)
  for (const x of [...props.rules, ...(props.learn?.sugestoes ?? [])]) if (x.onde?.raiz && !seen.has(x.onde.raiz)) seen.set(x.onde.raiz, x.onde.nome)
  return [...seen].map(([root, name]) => ({ root, name })).sort((a, b) => a.name.localeCompare(b.name))
})
const named = computed(() => props.sessions.filter((s) => s.name).slice().sort((a, b) => a.name.localeCompare(b.name)))
const RANK = { sessao: 0, projeto: 1, todas: 2 }
const tipo = (r) => r.onde?.tipo ?? 'todas'
const shown = computed(() => {
  const list = props.session ? props.rules.filter((r) => (props.session.rules ?? []).includes(r.id)) : props.rules
  return list.map((r) => ({ ...r, ligada: want.value[r.id] ?? r.ligada }))
})
const groups = computed(() => {
  if (props.session) return [{ key: 'aqui', items: shown.value.slice().sort((a, b) => RANK[tipo(a)] - RANK[tipo(b)]) }]
  const out = new Map()
  const order = shown.value.slice().sort((a, b) => RANK[tipo(b)] - RANK[tipo(a)] || (a.onde?.nome ?? '').localeCompare(b.onde?.nome ?? ''))
  for (const r of order) {
    const k = tipo(r) === 'todas' ? 'todas' : `${tipo(r)}:${r.onde?.raiz ?? r.onde?.sessionId}`
    const title = tipo(r) === 'todas' ? t('All sessions') : t(tipo(r) === 'projeto' ? 'Project · {name}' : 'Session · {name}', { name: r.onde?.nome })
    if (!out.has(k)) out.set(k, { key: k, title, items: [] })
    out.get(k).items.push(r)
  }
  return [...out.values()]
})

function chip(r) {
  if (tipo(r) === 'todas') return t('all sessions')
  if (props.session && tipo(r) === 'sessao') return t('this session')
  return r.onde?.nome ?? '?'
}
function status(r) {
  if (!r.ligada) return { text: t('rule off') }
  if (r.sombra) {
    const miss = r.diferentes ? ` · ${tn(r.diferentes, '{n} mismatch', '{n} mismatches')}` : ''
    return { text: t('in shadow · {n} of {total}', { n: r.iguais ?? 0, total: PROMOTE }) + miss, shadow: true }
  }
  return { text: r.usos ? t('applied {n}× · {time}', { n: r.usos, time: clock(r.ultimo) }) : t('on · not used yet') }
}

const days = ref(null)
const period = computed(() => days.value ?? props.learn?.dias ?? 14)
const gone = ref(new Set()) // adicionadas/descartadas agora: somem na hora, sem esperar o retrato do servidor
const sugBusy = ref('')
const sugOk = ref('')
const sugs = computed(() => (props.learn?.sugestoes ?? []).filter((x) => !gone.value.has(x.id)))
const shownEx = ref('')
const asked = ref(false) // clicou e o retrato ainda não mostrou "lendo"
const reading = computed(() => !!props.learn?.lendo || asked.value)
async function learnNow() {
  asked.value = true
  if (!(await call({ aprender: period.value }))) asked.value = false
  setTimeout(() => (asked.value = false), 4000)
}
async function handleSug(x, body, ok) {
  if (sugBusy.value) return
  sugBusy.value = x.id
  sugOk.value = ''
  if (await call(body)) {
    gone.value = new Set(gone.value).add(x.id)
    sugOk.value = ok
  }
  sugBusy.value = ''
}
const addSug = (x) => handleSug(x, { texto: '', quando: x.quando, faca: x.faca, onde: x.onde, sombra: true, sugestao: x.id },
  t('Added in shadow. It is in Rules, right below the suggestions.'))
function editSug(x) {
  open()
  Object.assign(form.value, { quando: x.quando, faca: x.faca, tipo: x.onde.tipo, raiz: x.onde.raiz ?? form.value.raiz, understood: true, sugestao: x.id })
}
const dropSug = (x) => handleSug(x, { sugestao: x.id, descartar: true }, t("Discarded. It won't come back in later reads."))

const formEl = ref(null)
function open(r = null) {
  msg.value = ''
  menu.value = ''
  const s = props.session
  form.value = r
    ? { id: r.id, texto: r.texto || '', quando: r.quando, faca: r.faca, tipo: tipo(r), raiz: r.onde?.raiz ?? s?.project?.root ?? projects.value[0]?.root ?? '',
        sessionId: r.onde?.sessionId ?? s?.sessionId ?? named.value[0]?.sessionId ?? '', understood: true }
    : { texto: '', quando: '', faca: '', tipo: s ? 'sessao' : 'todas', raiz: s?.project?.root ?? projects.value[0]?.root ?? '',
        sessionId: s?.sessionId ?? named.value[0]?.sessionId ?? '', understood: false }
  nextTick(() => formEl.value?.scrollIntoView({ block: 'center' })) // abre no topo da lista: quem edita a última instrução não o veria
}
async function understand() {
  const f = form.value
  if (!f.texto.trim() || thinking.value) return
  thinking.value = true
  msg.value = ''
  try {
    const d = await post('/api/regras', { rascunho: f.texto })
    Object.assign(f, { quando: d.quando, faca: d.faca, understood: true })
  } catch (e) {
    msg.value = t('{error} Or write the When and the Do below.', { error: e.message })
    f.understood = true
  } finally {
    thinking.value = false
  }
}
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
async function save(direct) {
  const f = form.value
  const onde = f.tipo === 'todas' ? { tipo: 'todas' } : f.tipo === 'projeto' ? { tipo: 'projeto', raiz: f.raiz } : { tipo: 'sessao', sessionId: f.sessionId }
  const body = { texto: f.texto, quando: f.quando, faca: f.faca, onde }
  saving.value = true
  const ok = await call(f.id ? { id: f.id, ...body, ...(direct ? { sombra: false } : {}) } : { ...body, sombra: !direct, ...(f.sugestao ? { sugestao: f.sugestao } : {}) })
  saving.value = false
  if (ok && f.sugestao && !f.id) gone.value = new Set(gone.value).add(f.sugestao) // veio de "Editar" numa sugestão: sai da lista na hora
  if (ok && form.value === f) form.value = null // você já abriu outra: o texto dela fica
}
async function toggle(r) {
  want.value = { ...want.value, [r.id]: !r.ligada }
  if (!(await call({ id: r.id, ligada: !r.ligada }))) {
    const rest = { ...want.value }
    delete rest[r.id]
    want.value = rest
  }
}
async function unshadow(r) {
  menu.value = ''
  await call({ id: r.id, sombra: false })
}
async function remove(r) {
  if (delAsk.value !== r.id) return (delAsk.value = r.id)
  delAsk.value = ''
  menu.value = ''
  await call({ id: r.id, apagar: true })
}
const canSave = computed(() => form.value && form.value.quando.trim() && form.value.faca.trim() && !saving.value &&
  (form.value.tipo !== 'projeto' || form.value.raiz) && (form.value.tipo !== 'sessao' || form.value.sessionId))
</script>

<template>
  <div class="rl" :class="{ 'rl-session': session }">
    <p v-if="!session" class="rl-intro">{{ t('Tell Jarbas how to act, the way you would say it. Applies to all sessions, one project or one session. It starts in shadow: Jarbas only notes what it would do until it gets it right {n} times, the same as you.', { n: PROMOTE }) }}</p>

    <form v-if="form" ref="formEl" class="rl-form" :inert="saving || (thinking && form.understood)" @submit.prevent="save(false)">
      <textarea v-model="form.texto" rows="3" maxlength="600" :aria-label="form.id ? t('Rule') : t('New rule')"
                :placeholder="t('E.g.: Whenever the session brings “Findings”, check whether they are errors that can be fixed; if so, fix and test.')"
                @keydown.meta.enter.prevent="understand"></textarea>
      <button v-if="!form.understood" type="button" class="btn rec rl-understand" :disabled="!form.texto.trim() || thinking || !canAnswer" @click="understand">
        {{ thinking ? t('Reading…') : t('Understand') }}</button>
      <template v-else>
        <div class="rl-und">
          <span class="rl-k">{{ t('How Jarbas understood it') }}{{ thinking ? '…' : '' }}</span>
          <label><b>{{ t('When:') }}</b><input v-model="form.quando" maxlength="200" :aria-label="t('When')" /></label>
          <label><b>{{ t('Do:') }}</b><textarea v-model="form.faca" rows="2" maxlength="400" :aria-label="t('Do (the text Jarbas sends)')"></textarea></label>
          <button v-if="form.texto.trim()" type="button" class="linkish rl-again" :disabled="thinking" @click="understand">{{ t('Read again') }}</button>
        </div>
        <div class="rl-where">
          <span class="rl-fl">{{ t('Applies to') }}</span>
          <span class="seg" role="group" :aria-label="t('Applies to')">
            <template v-if="session">
              <button type="button" :class="{ on: form.tipo === 'sessao' }" :aria-pressed="form.tipo === 'sessao'" @click="Object.assign(form, { tipo: 'sessao', sessionId: session.sessionId })">{{ t('This session') }}</button>
              <button v-if="session.project" type="button" :class="{ on: form.tipo === 'projeto' }" :aria-pressed="form.tipo === 'projeto'" @click="Object.assign(form, { tipo: 'projeto', raiz: session.project.root })">{{ session.project.name }}</button>
              <button type="button" :class="{ on: form.tipo === 'todas' }" :aria-pressed="form.tipo === 'todas'" @click="form.tipo = 'todas'">{{ t('All') }}</button>
            </template>
            <template v-else>
              <button type="button" :class="{ on: form.tipo === 'todas' }" :aria-pressed="form.tipo === 'todas'" @click="form.tipo = 'todas'">{{ t('All sessions') }}</button>
              <button type="button" :class="{ on: form.tipo === 'projeto' }" :aria-pressed="form.tipo === 'projeto'" :disabled="!projects.length" @click="form.tipo = 'projeto'">{{ t('Project') }}</button>
              <button type="button" :class="{ on: form.tipo === 'sessao' }" :aria-pressed="form.tipo === 'sessao'" :disabled="!named.length" @click="form.tipo = 'sessao'">{{ t('Session') }}</button>
            </template>
          </span>
          <select v-if="!session && form.tipo === 'projeto'" v-model="form.raiz" class="rl-sel" :aria-label="t('Project')">
            <option v-for="p in projects" :key="p.root" :value="p.root">{{ p.name }}</option>
          </select>
          <select v-if="!session && form.tipo === 'sessao'" v-model="form.sessionId" class="rl-sel" :aria-label="t('Session')">
            <option v-for="s in named" :key="s.sessionId" :value="s.sessionId">{{ s.name }}</option>
          </select>
        </div>
        <p class="rl-lim">{{ t('Same limits as Act: it only sends on its own in sessions set to Act (in Watch it becomes a suggestion on the card) and counts toward the nudges-per-hour limit. Push, deploy and delete stay with you.') }}</p>
        <div class="rl-actions">
          <button type="submit" class="btn rec" :disabled="!canSave || !canAnswer">{{ saving ? t('Saving…') : t('Save · starts in shadow') }}</button>
          <button type="button" class="btn text" :disabled="!canSave || !canAnswer" @click="save(true)">{{ t('Turn on right away') }}</button>
          <span class="rl-grow"></span>
          <button type="button" class="btn text" @click="form = null">{{ t('Cancel') }}</button>
        </div>
      </template>
    </form>
    <div v-else class="rl-start">
      <button type="button" class="rl-add" :disabled="!canAnswer" @click="open()"><b aria-hidden="true">+</b>{{ session ? t('Teach this session') : t('New rule') }}</button>
      <div v-if="!session" class="rl-learn">
        <span class="rl-fl">{{ t('look at the last') }}</span>
        <span class="seg" role="group" :aria-label="t('Period')">
          <button v-for="d in [7, 14, 30]" :key="d" type="button" :class="{ on: period === d }" :aria-pressed="period === d" :disabled="reading" @click="days = d">{{ t('{d} days', { d }) }}</button>
        </span>
        <button type="button" class="btn rec" :disabled="!canAnswer || reading" @click="learnNow"><span v-if="reading" class="rl-spin" aria-hidden="true"></span>{{ reading ? t('Reading…') : t('Learn from you') }}</button>
      </div>
    </div>
    <p v-if="!session && reading" class="mono note" role="status">{{ t('Reading what you answered to sessions over the last {days} days. Takes about 1 minute; you can leave this screen, the suggestions stay here.', { days: learn?.lendoDias ?? period }) }}</p>
    <p v-if="msg" class="mono note err" role="alert">{{ msg }}</p>
    <p v-if="!session && learn?.erro && !reading" class="mono note err" role="alert">{{ learn.erro }}</p>

    <template v-if="!session && learn?.at">
      <div class="rl-sh"><b>{{ t('Suggestions · {n}', { n: sugs.length }) }}</b><span>{{ t('{days} days · {read} stops read · {time}', { days: learn.dias, read: learn.lidas, time: clock(learn.at) }) }}</span></div>
      <p v-if="sugOk" class="mono note ok" role="status">{{ sugOk }}</p>
      <div v-for="x in sugs" :key="x.id" class="rl-sug">
        <div class="rl-top">
          <span class="rl-scp" :class="x.onde.tipo">{{ x.onde.tipo === 'todas' ? t('all sessions') : x.onde.nome }}</span>
          <span class="rl-ev">{{ x.projetos.length > 1 ? t('you sent this {n}× in {count} projects', { n: x.vezes, count: x.projetos.length }) : x.onde.tipo === 'projeto' ? t('you sent this {n}× in this project', { n: x.vezes }) : t('you sent this {n}× in {name}', { n: x.vezes, name: x.projetos[0] }) }}</span>
        </div>
        <p class="rl-text"><b>{{ t('When') }}</b> {{ x.quando }} → <b>“{{ x.faca }}”</b></p>
        <div class="rl-ex mono">
          <template v-for="(e, i) in x.exemplos" :key="i"><span v-if="i === 0 || shownEx === x.id">{{ e.projeto }} · {{ clock(e.at) }} · “{{ e.resposta }}”</span></template>
          <button v-if="x.exemplos.length > 1" type="button" class="linkish" @click="shownEx = shownEx === x.id ? '' : x.id">{{ shownEx === x.id ? t('hide') : t(x.exemplos.length - 1 === 1 ? '+ see the other one' : '+ see the others') }}</button>
        </div>
        <div class="rl-actions">
          <button type="button" class="btn rec" :disabled="!canAnswer || !!sugBusy" @click="addSug(x)"><span v-if="sugBusy === x.id" class="rl-spin" aria-hidden="true"></span>{{ sugBusy === x.id ? t('Adding…') : t('Add · in shadow') }}</button>
          <button type="button" class="btn text" :disabled="!canAnswer || !!sugBusy" @click="editSug(x)">{{ t('Edit') }}</button>
          <span class="rl-grow"></span>
          <button type="button" class="btn text" :disabled="!canAnswer || !!sugBusy" @click="dropSug(x)">{{ t('Discard') }}</button>
        </div>
      </div>
      <p class="mono note">{{ sugs.length ? '' : t('Nothing repeated 3 times in this period.') + ' ' }}{{ t('I left out {n} short answers (“continue”, “yes”, “1”): Act already answers those. And nothing that touches commit, push, deploy or delete.', { n: learn.curtas }) }}</p>
    </template>

    <template v-for="g in groups" :key="g.key">
      <div v-if="g.title" class="rl-grp"><span>{{ g.title }}</span><span>{{ g.items.length }}</span></div>
      <div v-for="r in g.items" :key="r.id" class="rl-item" :class="{ off: !r.ligada }">
        <div class="rl-top">
          <span class="rl-scp" :class="tipo(r)">{{ chip(r) }}</span>
          <span class="rl-st" :class="{ sh: status(r).shadow }">{{ status(r).text }}</span>
          <label class="pick-row rl-tg" :title="r.ligada ? t('Turn off') : t('Turn on')">
            <input type="checkbox" role="switch" :checked="r.ligada" :disabled="!canAnswer" :aria-label="t('Rule on: {when}', { when: r.quando })" @change="toggle(r)" />
            <span class="tgl" aria-hidden="true"></span>
          </label>
          <span class="rl-menu-w">
            <button type="button" class="rl-more" :aria-expanded="menu === r.id" :aria-label="t('Edit or delete')" @click="menu = menu === r.id ? '' : r.id; delAsk = ''">⋯</button>
            <span v-if="menu === r.id" class="rl-menu" role="menu" @vue:mounted="({ el }) => el.scrollIntoView({ block: 'nearest' })">
              <button type="button" role="menuitem" :disabled="!canAnswer" @click="open(r)">{{ t('Edit') }}</button>
              <button v-if="r.sombra && r.ligada" type="button" role="menuitem" :disabled="!canAnswer" @click="unshadow(r)">{{ t('Turn on without shadow') }}</button>
              <button type="button" role="menuitem" class="danger" :disabled="!canAnswer" @click="remove(r)">{{ delAsk === r.id ? t('Really delete?') : t('Delete') }}</button>
            </span>
          </span>
        </div>
        <p class="rl-text"><b>{{ t('When') }}</b> {{ r.quando }} → <b>“{{ r.faca }}”</b></p>
      </div>
    </template>
    <p v-if="!shown.length && !form" class="mono note">{{ session ? t('No rule applies to this session.') : t('No rules yet.') }}</p>
  </div>
</template>

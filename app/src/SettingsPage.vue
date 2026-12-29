<script>
const want = ref({}) // mudança enviada e ainda não confirmada pelo retrato novo; de módulo: sair de Ajustes no meio não perde o que está indo
</script>
<script setup>
// Ajustes: tudo o que o Jarbas faz sozinho, para todas as sessões. Cada mudança salva na hora (~/.jarbas/ajustes.json).
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { post, recemTrocado } from './api.js'
import RulesPanel from './RulesPanel.vue'
import { LANGS, idioma, setIdioma, t } from './i18n.js'
import MiniTema from './MiniTema.vue'
import { CLAROS, ESCUROS, TEMAS, setTema, tema } from './temas.js'

const props = defineProps({
  ajustes: { type: Object, default: null },
  quota: { type: Object, default: null },
  canAnswer: Boolean,
  inicio: { type: String, default: '' }, // a seção em que abre
  ignored: { type: Array, default: () => [] },
  paused: Boolean,
  setPaused: { type: Function, required: true },
  defaultLevel: { type: String, default: 'fora' },
  setDefault: { type: Function, required: true },
  retryOn: Boolean,
  setRetry: { type: Function, required: true },
  pushState: { type: String, default: 'unsupported' },
  enablePush: { type: Function, required: true },
  testPush: { type: Function, required: true },
  regras: { type: Array, default: () => [] },
  sessions: { type: Array, default: () => [] },
  learn: { type: Object, default: null },
})
const emit = defineEmits(['close', 'scope', 'servers'])

const LEVELS = [['avisa', 'Watch'], ['age', 'Act']]
const SECTIONS = [['ins', 'Rules'], ['geral', 'General'], ['tema', 'Appearance'], ['sozinho', 'When it acts alone'], ['empurra', 'Nudges'], ['auto', 'Autonomous'], ['conexao', 'Connection error'],
  ['login', 'Automatic login'], ['artefatos', 'Artifacts'], ['vigia', 'Watching and alerts'], ['sempre', 'Always with you']]
const ALWAYS = ['commit', 'push', 'deploy', 'merge', 'rebase', 'delete', 'production', 'publish']
// chave: [mínimo, máximo, passo, unidade]
const NUM = {
  avisoAntes: [0, 600, 10, 's'], esperaTecla: [0, 600, 10, 's'], empurroHora: [0, 30, 1, ''], empurroParada: [1, 10, 1, ''],
  loginTentativas: [1, 10, 1, ''], loginIntervalo: [1, 240, 5, 'min'],
  compact: [10, 95, 5, '%'], circulo: [2, 20, 1, '×'], resumoHora: [0, 23, 1, 'h'],
}

const v = computed(() => ({ ...(props.ajustes ?? {}), ...want.value }))
const msg = ref('')
const resetAsk = ref(false)
const scroller = ref(null)
const active = ref('ins')
const rulesCount = computed(() => {
  const on = props.regras.filter((r) => r.ligada)
  const sh = on.filter((r) => r.sombra).length
  return props.regras.length ? (sh ? t('{n} · {sh} in shadow', { n: props.regras.length, sh }) : String(props.regras.length)) : ''
})

watch(() => props.ajustes, (a) => {
  if (!a) return
  const left = {}
  for (const [k, x] of Object.entries(want.value)) if (JSON.stringify(a[k]) !== JSON.stringify(x)) left[k] = x
  want.value = left
}, { immediate: true })

async function save(changes) {
  if (!props.canAnswer) return
  msg.value = ''
  want.value = { ...want.value, ...changes }
  try {
    await post('/api/ajustes', changes)
    setTimeout(() => { // já valeu: daqui em diante manda o retrato, que pode ter mudado noutro aparelho
      want.value = Object.fromEntries(Object.entries(want.value).filter(([k, x]) => !(k in changes) || x !== changes[k]))
    }, 10000)
  } catch (e) {
    const rest = { ...want.value }
    for (const k of Object.keys(changes)) if (rest[k] === changes[k]) delete rest[k] // a mudança seguinte na mesma chave ainda está indo
    want.value = rest
    msg.value = e.message
  }
}
function pickLang(k) {
  setIdioma(k)
  save({ idioma: k })
}
const clamp = (k, x) => Math.min(NUM[k][1], Math.max(NUM[k][0], Math.round(x)))
const step = (k, dir) => save({ [k]: clamp(k, (v.value[k] ?? 0) + dir * NUM[k][2]) })
// o retrato novo chega a cada poucos segundos: não pode trocar o número que você está digitando
const poe = (el) => { if (document.activeElement !== el && el.value !== String(el._num ?? '')) el.value = el._num ?? '' }
const vNum = {
  mounted(el, b) { el._num = b.value; poe(el); el.addEventListener('blur', () => nextTick(() => poe(el))) },
  updated(el, b) { el._num = b.value; poe(el) },
}
function typed(k, e) {
  const n = Number(e.target.value)
  if (e.target.value === '' || Number.isNaN(n)) return (e.target.value = v.value[k])
  e.target.value = clamp(k, n)
  if (clamp(k, n) !== v.value[k]) save({ [k]: clamp(k, n) })
}
function typedWait(i, e) {
  const n = Math.min(3600, Math.max(5, Math.round(Number(e.target.value) || 0)))
  e.target.value = n
  const list = [...(v.value.retryEsperas ?? [30, 120, 300])]
  if (list[i] === n) return
  list[i] = n
  save({ retryEsperas: list })
}
// Autônomo: as skills que a missão leva, por tipo de tarefa
const TIPOS = [['funcionalidade', 'New feature'], ['correcao', 'Bug fix'], ['tela', 'Screen'], ['pesquisa', 'Research'], ['outro', 'Anything else']]
const LIVRE = { srv: 'Restart servers', npm: 'Install global npm packages', docker: 'Start and stop Docker containers', commit: 'Commit' }
const livres = computed(() => Object.entries(v.value.missaoLivre || {}).flatMap(([proj, tipos]) => tipos.map((tipo) => ({ proj, tipo, nome: proj.split('/').pop() }))))
const tirar = (l) => save({ missaoLivre: { ...v.value.missaoLivre, [l.proj]: v.value.missaoLivre[l.proj].filter((x) => x !== l.tipo) } })
const skills = ref([])
const saveSkills = (k, list) => save({ missaoSkills: { ...v.value.missaoSkills, [k]: list } })
function addSkill(k, e) {
  const s = e.target.value
  e.target.value = ''
  if (s) saveSkills(k, [...v.value.missaoSkills[k], s])
}
onMounted(async () => { try { skills.value = ((await (await fetch('/api/skills')).json()).skills || []).map((s) => s.nome) } catch { /* sem a lista, só dá para tirar */ } })
const cotaDraft = ref(null)
const cota = computed(() => cotaDraft.value ?? v.value.cota ?? 80)
const weekly = computed(() => props.quota?.weekly ?? null)
const holding = computed(() => weekly.value !== null && weekly.value >= cota.value)
const raiseTo = computed(() => (weekly.value === null || weekly.value >= 100 ? null : Math.min(100, Math.max(95, Math.ceil((weekly.value + 1) / 5) * 5))))
const outroLimite = recemTrocado(raiseTo)
function cotaDone() {
  if (cotaDraft.value !== null && cotaDraft.value !== v.value.cota) save({ cota: cotaDraft.value })
  cotaDraft.value = null
}
async function reset() {
  if (!resetAsk.value) return (resetAsk.value = true)
  resetAsk.value = false
  msg.value = ''
  try {
    await post('/api/ajustes', { reset: true })
    want.value = {}
  } catch (e) {
    msg.value = e.message
  }
}
let alvo = null // a seção clicada no menu: vale até você rolar (as últimas nem sempre chegam ao topo)
function jump(id) {
  active.value = alvo = id
  document.getElementById(`aj-${id}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}
function onScroll() {
  if (alvo) return
  const s = scroller.value
  if (s && s.scrollTop + s.clientHeight >= s.scrollHeight - 2) { active.value = SECTIONS.at(-1)[0]; return }
  const top = s?.getBoundingClientRect().top ?? 0
  let cur = SECTIONS[0][0]
  for (const [id] of SECTIONS) {
    const el = document.getElementById(`aj-${id}`)
    if (el && el.getBoundingClientRect().top - top < 140) cur = id
  }
  active.value = cur
}
const back = ref(null)
onMounted(async () => {
  await nextTick()
  back.value?.focus()
  if (props.inicio) jump(props.inicio)
})
const PUSH_NOTE = {
  on: 'Active on this device.', off: 'Off on this device.', denied: 'Blocked in this browser: allow them in the site settings.',
  install: 'On iPhone, open from the Home Screen to receive alerts.', unsupported: 'This browser cannot receive alerts.',
}
</script>

<template>
  <div ref="scroller" class="spage aj" role="dialog" aria-modal="true" aria-labelledby="aj-title" @scroll.passive="onScroll" @wheel.passive="alvo = null" @touchmove.passive="alvo = null" @pointerdown="alvo = null" @keydown="alvo = null">
    <header class="sp-head">
      <button ref="back" type="button" class="close back" :aria-label="t('Back')" @click="emit('close')">
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" style="stroke: var(--ink)" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 6l-6 6 6 6" /></svg>
      </button>
    </header>

    <div class="aj-main">
      <nav class="aj-nav" :aria-label="t('Settings sections')">
        <button v-for="[id, label] in SECTIONS" :key="id" type="button" :class="{ on: active === id }" :aria-current="active === id ? 'true' : null" @click="jump(id)">{{ t(label) }}</button>
      </nav>

      <div class="aj-body">
        <div class="aj-top">
          <h1 id="aj-title">{{ t('Settings') }}</h1>
          <p class="mono">{{ t('apply to all sessions · every change saves instantly') }}</p>
        </div>

        <p v-if="!ajustes" class="mono note">{{ t('Loading…') }}</p>
        <template v-else>
          <div v-if="holding" class="aj-alert" role="status">
            <p v-html="t('Weekly quota at <b>{weekly}%</b>. Above the <b>{cota}%</b> limit, Jarbas holds back what it would do on its own.', { weekly, cota })"></p>
            <button v-if="raiseTo && raiseTo > cota" type="button" class="btn rec" :disabled="!canAnswer || outroLimite" @click="save({ cota: raiseTo })">{{ t('Raise limit to {n}%', { n: raiseTo }) }}</button>
          </div>

          <section id="aj-ins" aria-labelledby="aj-h-ins">
            <div class="aj-hrow"><h2 id="aj-h-ins" class="aj-h">{{ t('Rules') }}</h2><span class="mono">{{ rulesCount }}</span></div>
            <div class="aj-card rl-card">
              <RulesPanel :rules="regras" :sessions="sessions" :can-answer="canAnswer" :learn="learn" />
            </div>
          </section>

          <section id="aj-geral" aria-labelledby="aj-h-geral">
            <h2 id="aj-h-geral" class="aj-h">{{ t('General') }}</h2>
            <div class="aj-card">
              <div class="aj-row">
                <span class="aj-lab"><b>{{ t('Language') }}</b><span>{{ t('Automatic follows this browser\'s language. Notifications and messages to sessions use it too.') }}</span></span>
                <span class="seg" role="group" :aria-label="t('Language')">
                  <button v-for="[k, label] in LANGS" :key="k" type="button" :class="{ on: idioma === k }" :aria-pressed="idioma === k" :disabled="!canAnswer" @click="pickLang(k)">{{ t(label) }}</button>
                </span>
              </div>
              <label class="aj-row pick-row">
                <span class="aj-lab"><b>{{ t('Jarbas on') }}</b><span>{{ t('When off, it only shows pending items: it does not read deeply, send alerts or type in any session.') }}</span></span>
                <input type="checkbox" role="switch" :checked="!paused" :disabled="!canAnswer" @change="setPaused" />
                <span class="tgl" aria-hidden="true"></span>
              </label>
              <div class="aj-row">
                <span class="aj-lab"><b>{{ t('New session starts at') }}</b><span>{{ t('Watch: only shows and notes what it would do. Act: answers what is safe.') }}</span></span>
                <span class="seg" role="group" :aria-label="t('New session starts at')">
                  <button v-for="[k, label] in LEVELS" :key="k" type="button" :class="{ on: defaultLevel === k, age: k === 'age' }" :aria-pressed="defaultLevel === k" :disabled="!canAnswer" @click="setDefault(k)">{{ t(label) }}</button>
                </span>
              </div>
              <div class="aj-row">
                <span class="aj-lab"><b>{{ t('Ignored folders') }}</b><span>{{ t('Never read, at any level.') }}</span></span>
                <span class="aj-chips">
                  <span v-for="g in ignored" :key="g.path" class="aj-chip">{{ g.label }}</span>
                  <span v-if="!ignored.length" class="mono note">{{ t('none') }}</span>
                  <button type="button" class="linkish" @click="emit('scope')">{{ t('Edit') }}</button>
                </span>
              </div>
              <div class="aj-row">
                <span class="aj-lab"><b>{{ t('Servers') }}</b><span>{{ t('Dev servers on this machine, with the live screen of each one.') }}</span></span>
                <button type="button" class="btn text" @click="emit('servers')">{{ t('Open') }}</button>
              </div>
            </div>
          </section>

          <section id="aj-tema" aria-labelledby="aj-h-tema">
            <h2 id="aj-h-tema" class="aj-h">{{ t('Appearance') }}</h2>
            <div class="aj-card tm-card">
              <div class="tm-g" role="group" :aria-label="t('Theme')">
                <button type="button" class="tm-op" :aria-pressed="tema.modo === 'sistema'" @click="setTema({ modo: 'sistema' })">
                  <span class="tm-mini"><MiniTema :tema="tema.claro" /><MiniTema :tema="tema.escuro" /></span><b>{{ t('Follow the system') }}</b>
                </button>
                <button v-for="[k, nome] in TEMAS" :key="k" type="button" class="tm-op" :aria-pressed="tema.modo === k" @click="setTema({ modo: k })">
                  <span class="tm-mini"><MiniTema :tema="k" /></span><b>{{ t(nome) }}</b>
                </button>
              </div>
              <div v-if="tema.modo === 'sistema'" class="tm-par">
                <label v-for="[k, rotulo, lista] in [['claro', 'In light', CLAROS], ['escuro', 'In dark', ESCUROS]]" :key="k">{{ t(rotulo) }}
                  <select class="tm-sel" :value="tema[k]" @change="setTema({ [k]: $event.target.value })"><option v-for="[x, nome] in lista" :key="x" :value="x">{{ t(nome) }}</option></select>
                </label>
              </div>
            </div>
          </section>

          <section id="aj-sozinho" aria-labelledby="aj-h-sozinho">
            <h2 id="aj-h-sozinho" class="aj-h">{{ t('When it acts alone') }}</h2>
            <div class="aj-card">
              <div class="aj-row">
                <label class="aj-lab" for="aj-cota"><b>{{ t('Holds everything when the weekly quota is above') }}</b>
                  <span v-if="weekly !== null" class="mono" :class="holding ? 'aj-warn' : 'aj-ok'">{{ holding ? t('now at {weekly}% → holding', { weekly }) : t('now at {weekly}% → acting', { weekly }) }}</span>
                  <span v-else class="mono">{{ t('quota not read yet') }}</span></label>
                <span class="aj-range"><input id="aj-cota" type="range" min="50" max="100" step="5" :value="cota" :disabled="!canAnswer"
                  @input="cotaDraft = Number($event.target.value)" @change="cotaDone" /><span class="mono">{{ cota }}%</span></span>
              </div>
              <div class="aj-row">
                <span class="aj-lab"><b>{{ t('Warn before typing') }}</b><span>{{ t('Shows “I will answer X” and waits. You can cancel in the app.') }}</span></span>
                <span class="aj-num"><button type="button" :aria-label="t('Less')" :disabled="!canAnswer" @click="step('avisoAntes', -1)">−</button><input v-num="v.avisoAntes" inputmode="numeric" :aria-label="t('Warn before typing, in seconds')" :disabled="!canAnswer" @change="typed('avisoAntes', $event)" /><em>s</em><button type="button" :aria-label="t('More')" :disabled="!canAnswer" @click="step('avisoAntes', 1)">+</button></span>
              </div>
              <div class="aj-row">
                <span class="aj-lab"><b>{{ t('Wait after your last keystroke') }}</b><span>{{ t('If you typed in the session through the app, it does not jump in.') }}</span></span>
                <span class="aj-num"><button type="button" :aria-label="t('Less')" :disabled="!canAnswer" @click="step('esperaTecla', -1)">−</button><input v-num="v.esperaTecla" inputmode="numeric" :aria-label="t('Wait after your last keystroke, in seconds')" :disabled="!canAnswer" @change="typed('esperaTecla', $event)" /><em>s</em><button type="button" :aria-label="t('More')" :disabled="!canAnswer" @click="step('esperaTecla', 1)">+</button></span>
              </div>
            </div>
          </section>

          <section id="aj-empurra" aria-labelledby="aj-h-empurra">
            <h2 id="aj-h-empurra" class="aj-h">{{ t('Nudges') }}</h2>
            <div class="aj-card">
              <label class="aj-row pick-row">
                <span class="aj-lab"><b>{{ t('Nudge a session that stopped before its goal') }}</b><span>{{ t('Sends the next safe step, always reminding it to stop at commit and push.') }}</span></span>
                <input type="checkbox" role="switch" :checked="v.empurra" :disabled="!canAnswer" @change="save({ empurra: !v.empurra })" />
                <span class="tgl" aria-hidden="true"></span>
              </label>
              <div class="aj-row" :class="{ dim: !v.empurra }">
                <span class="aj-lab"><b>{{ t('Maximum per session, per hour') }}</b></span>
                <span class="aj-num"><button type="button" :aria-label="t('Less')" :disabled="!canAnswer" @click="step('empurroHora', -1)">−</button><input v-num="v.empurroHora" inputmode="numeric" :aria-label="t('Nudges per hour')" :disabled="!canAnswer" @change="typed('empurroHora', $event)" /><button type="button" :aria-label="t('More')" :disabled="!canAnswer" @click="step('empurroHora', 1)">+</button></span>
              </div>
              <div class="aj-row" :class="{ dim: !v.empurra }">
                <span class="aj-lab"><b>{{ t('Calls you after') }}</b><span>{{ t('Nudges in a row with no progress toward the goal.') }}</span></span>
                <span class="aj-num"><button type="button" :aria-label="t('Less')" :disabled="!canAnswer" @click="step('empurroParada', -1)">−</button><input v-num="v.empurroParada" inputmode="numeric" :aria-label="t('Nudges with no progress')" :disabled="!canAnswer" @change="typed('empurroParada', $event)" /><button type="button" :aria-label="t('More')" :disabled="!canAnswer" @click="step('empurroParada', 1)">+</button></span>
              </div>
            </div>
          </section>

          <section v-if="v.missaoSkills" id="aj-auto" aria-labelledby="aj-h-auto">
            <h2 id="aj-h-auto" class="aj-h">{{ t('Autonomous') }}</h2>
            <h3 class="aj-sub first">{{ t('Skills by task type') }}</h3>
            <div class="aj-card">
              <div v-for="[k, label] in TIPOS" :key="k" class="aj-row">
                <span class="aj-lab"><b>{{ t(label) }}</b></span>
                <span class="aj-chips">
                  <span v-for="s in v.missaoSkills[k]" :key="s" class="aj-chip">{{ s }}<button type="button" class="aj-chip-x" :aria-label="t('Remove {name}', { name: s })" :disabled="!canAnswer" @click="saveSkills(k, v.missaoSkills[k].filter((x) => x !== s))">×</button></span>
                  <select v-if="v.missaoSkills[k].length < 5" class="aj-add" :aria-label="t('Add a skill to {type}', { type: t(label) })" :disabled="!canAnswer" @change="addSkill(k, $event)"><option value="">{{ t('Add skill') }}</option><option v-for="s in skills.filter((x) => !v.missaoSkills[k].includes(x))" :key="s">{{ s }}</option></select>
                </span>
              </div>
            </div>
            <h3 class="aj-sub">{{ t('Always allowed') }}</h3>
            <div class="aj-card">
              <div v-for="l in livres" :key="l.proj + l.tipo" class="aj-row aj-one">
                <span class="aj-lab"><b>{{ t(LIVRE[l.tipo]) }}</b><span>{{ l.nome }}</span></span>
                <button type="button" class="btn text sm" :aria-label="t('Remove {name}', { name: t(LIVRE[l.tipo]) + ', ' + l.nome })" :disabled="!canAnswer" @click="tirar(l)">{{ t('Remove') }}</button>
              </div>
              <div v-if="!livres.length" class="aj-row"><span class="aj-lab"><span>{{ t('Nothing is always allowed. When Jarbas asks, you choose.') }}</span></span></div>
            </div>
            <h3 class="aj-sub">{{ t('Always yours') }}</h3>
            <p class="aj-p">{{ t('Push, merge, deploy, deleting outside the mission folder and passwords. For these, “Always” never shows up.') }}</p>
          </section>

          <section id="aj-conexao" aria-labelledby="aj-h-conexao">
            <h2 id="aj-h-conexao" class="aj-h">{{ t('Connection error') }}</h2>
            <div class="aj-card">
              <label class="aj-row pick-row">
                <span class="aj-lab"><b>{{ t('Send “continue” on its own') }}</b><span>{{ t('When Claude’s reply drops midway, in Watch and Act. Usage limits and login stay with you.') }}</span></span>
                <input type="checkbox" role="switch" :checked="retryOn" :disabled="!canAnswer" @change="setRetry" />
                <span class="tgl" aria-hidden="true"></span>
              </label>
              <div class="aj-row" :class="{ dim: !retryOn }">
                <span class="aj-lab"><b>{{ t('Wait before each attempt') }}</b><span>{{ t('1st, 2nd and 3rd, in seconds. After that, it is up to you.') }}</span></span>
                <span class="aj-chips">
                  <input v-for="(w, i) in v.retryEsperas" :key="i" class="aj-wait" v-num="w" inputmode="numeric" :aria-label="t('Wait before attempt {n}, in seconds', { n: i + 1 })" :disabled="!canAnswer" @change="typedWait(i, $event)" />
                </span>
              </div>
            </div>
          </section>

          <section id="aj-login" aria-labelledby="aj-h-login">
            <h2 id="aj-h-login" class="aj-h">{{ t('Automatic login') }}</h2>
            <div class="aj-card">
              <label class="aj-row pick-row">
                <span class="aj-lab"><b>{{ t('Sign in on its own on local screens') }}</b><span>{{ t('localhost and *.localhost, in a dedicated Jarbas tab in Chrome.') }}</span></span>
                <input type="checkbox" role="switch" :checked="v.login" :disabled="!canAnswer" @change="save({ login: !v.login })" />
                <span class="tgl" aria-hidden="true"></span>
              </label>
              <div class="aj-row" :class="{ dim: !v.login }">
                <span class="aj-lab"><b>{{ t('Attempts on failure') }}</b></span>
                <span class="aj-num"><button type="button" :aria-label="t('Less')" :disabled="!canAnswer" @click="step('loginTentativas', -1)">−</button><input v-num="v.loginTentativas" inputmode="numeric" :aria-label="t('Attempts')" :disabled="!canAnswer" @change="typed('loginTentativas', $event)" /><button type="button" :aria-label="t('More')" :disabled="!canAnswer" @click="step('loginTentativas', 1)">+</button></span>
              </div>
              <div class="aj-row" :class="{ dim: !v.login }">
                <span class="aj-lab"><b>{{ t('Interval between attempts') }}</b></span>
                <span class="aj-num"><button type="button" :aria-label="t('Less')" :disabled="!canAnswer" @click="step('loginIntervalo', -1)">−</button><input v-num="v.loginIntervalo" inputmode="numeric" :aria-label="t('Minutes')" :disabled="!canAnswer" @change="typed('loginIntervalo', $event)" /><em>min</em><button type="button" :aria-label="t('More')" :disabled="!canAnswer" @click="step('loginIntervalo', 1)">+</button></span>
              </div>
              <div class="aj-row">
                <span class="aj-lab"><b>{{ t('Login used') }}</b><span>{{ t('The password never shows here. To change it, edit the file.') }}</span></span>
                <span class="aj-chip">{{ ajustes.loginEnv ? t('~/.jarbas/.env · configured') : t('no .env · password saved in Chrome') }}</span>
              </div>
            </div>
          </section>

          <section id="aj-artefatos" aria-labelledby="aj-h-artefatos">
            <h2 id="aj-h-artefatos" class="aj-h">{{ t('Artifacts') }}</h2>
            <div class="aj-card">
              <label class="aj-row pick-row">
                <span class="aj-lab"><b>{{ t('Session mockups in Jarbas') }}</b><span>{{ t('The session publishes here and sends the link, to view on Desktop and Mobile. When off, it uses Claude Artifacts.') }}</span></span>
                <input type="checkbox" role="switch" :checked="v.artefatos" :disabled="!canAnswer" @change="save({ artefatos: !v.artefatos })" />
                <span class="tgl" aria-hidden="true"></span>
              </label>
              <div class="aj-row">
                <span class="aj-lab"><b>{{ t('Published') }}</b><span>{{ t('The ones already in Jarbas keep opening even when off.') }}</span></span>
                <a class="btn text sm" href="/a">{{ t('View artifacts') }}</a>
              </div>
            </div>
          </section>

          <section id="aj-vigia" aria-labelledby="aj-h-vigia">
            <h2 id="aj-h-vigia" class="aj-h">{{ t('Watching and alerts') }}</h2>
            <div class="aj-card">
              <div class="aj-row">
                <span class="aj-lab"><b>{{ t('Suggest /compact when context reaches') }}</b></span>
                <span class="aj-num"><button type="button" :aria-label="t('Less')" :disabled="!canAnswer" @click="step('compact', -1)">−</button><input v-num="v.compact" inputmode="numeric" :aria-label="t('Percent of context')" :disabled="!canAnswer" @change="typed('compact', $event)" /><em>%</em><button type="button" :aria-label="t('More')" :disabled="!canAnswer" @click="step('compact', 1)">+</button></span>
              </div>
              <div class="aj-row">
                <span class="aj-lab"><b>{{ t('“Going in circles” with the same error') }}</b><span>{{ t('Times in a row in the same turn.') }}</span></span>
                <span class="aj-num"><button type="button" :aria-label="t('Less')" :disabled="!canAnswer" @click="step('circulo', -1)">−</button><input v-num="v.circulo" inputmode="numeric" :aria-label="t('Times')" :disabled="!canAnswer" @change="typed('circulo', $event)" /><em>×</em><button type="button" :aria-label="t('More')" :disabled="!canAnswer" @click="step('circulo', 1)">+</button></span>
              </div>
              <div class="aj-row">
                <span class="aj-lab"><b>{{ t('Daily summary at') }}</b><span>{{ t('On your phone, once a day.') }}</span></span>
                <span class="aj-num"><button type="button" :aria-label="t('Less')" :disabled="!canAnswer" @click="step('resumoHora', -1)">−</button><input v-num="v.resumoHora" inputmode="numeric" :aria-label="t('Hour')" :disabled="!canAnswer" @change="typed('resumoHora', $event)" /><em>h</em><button type="button" :aria-label="t('More')" :disabled="!canAnswer" @click="step('resumoHora', 1)">+</button></span>
              </div>
              <div class="aj-row">
                <span class="aj-lab"><b>{{ t('Phone alerts') }}</b><span>{{ t(PUSH_NOTE[pushState]) }} <button v-if="pushState === 'on'" type="button" class="linkish" @click="testPush">{{ t('Test') }}</button></span></span>
                <button v-if="pushState === 'off'" type="button" class="btn text sm" @click="enablePush">{{ t('Enable') }}</button>
              </div>
            </div>
          </section>

          <section id="aj-sempre" aria-labelledby="aj-h-sempre">
            <h2 id="aj-h-sempre" class="aj-h">{{ t('Always with you') }}</h2>
            <div class="aj-card aj-always">
              <p><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><rect x="5" y="11" width="14" height="9" rx="2" /><path d="M8 11V8a4 4 0 0 1 8 0v3" /></svg>
                {{ t('Never acts on its own on these, under any setting.') }}</p>
              <span class="aj-chips"><span v-for="w in ALWAYS" :key="w" class="aj-chip">{{ t(w) }}</span></span>
            </div>
          </section>

          <p v-if="msg" class="mono note err" role="status">{{ msg }}</p>
          <p class="aj-reset">
            <button type="button" class="linkish" :disabled="!canAnswer" @click="reset">{{ resetAsk ? t('Click again to reset everything to default') : t('Reset everything to default') }}</button>
            <span v-if="resetAsk" class="mono note"> · {{ t('session levels and ignored folders do not change') }} · <button type="button" class="linkish" @click="resetAsk = false">{{ t('cancel') }}</button></span>
          </p>
        </template>
      </div>
    </div>
  </div>
</template>

<style scoped>
.tm-card { padding: 20px; }
.tm-g { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 20px 16px; }
.tm-op { display: grid; gap: 8px; padding: 0; border: 0; background: none; color: var(--ink); font: inherit; font-size: 14px; line-height: 20px; text-align: left; cursor: pointer; }
.tm-op b { font-weight: 400; }
.tm-mini { display: flex; aspect-ratio: 16 / 10; border: 1px solid var(--ctl); border-radius: 12px; overflow: hidden; }
.tm-op:hover .tm-mini { border-color: var(--accent-ink); }
.tm-op[aria-pressed="true"] .tm-mini { border-color: var(--accent-ink); box-shadow: 0 0 0 1px var(--accent-ink); }
.tm-op[aria-pressed="true"] b { font-weight: 500; }
.tm-op:focus-visible { outline: 0; } .tm-op:focus-visible .tm-mini { outline: 2px solid var(--accent-ink); outline-offset: 4px; }
.tm-par { display: flex; flex-wrap: wrap; gap: 12px 20px; margin-top: 20px; padding-top: 16px; border-top: 1px solid var(--rule); }
.tm-par label { display: flex; align-items: center; gap: 10px; font-size: 15px; }
.tm-sel { height: 40px; padding: 0 10px; border: 1px solid var(--ctl); border-radius: 10px; background: var(--paper); color: var(--ink); font: inherit; }
@media (max-width: 820px) { .tm-card { padding: 14px; } .tm-g { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 18px 12px; } .tm-mini { aspect-ratio: 4 / 3; } .tm-par label { width: 100%; justify-content: space-between; } .tm-sel { height: 44px; font-size: 16px; } }
</style>

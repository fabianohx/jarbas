<script setup>
// Ajustes: tudo o que o Jarbas faz sozinho, para todas as sessões. Cada mudança salva na hora (~/.jarbas/ajustes.json).
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { post } from './api.js'
import RulesPanel from './RulesPanel.vue'

const props = defineProps({
  ajustes: { type: Object, default: null },
  quota: { type: Object, default: null },
  canAnswer: Boolean,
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
const emit = defineEmits(['close', 'scope'])

const LEVELS = [['fora', 'Fora'], ['avisa', 'Avisa'], ['age', 'Age']]
const SECTIONS = [['ins', 'Instruções'], ['geral', 'Geral'], ['sozinho', 'Quando age sozinho'], ['empurra', 'Empurrões'], ['conexao', 'Erro de conexão'],
  ['login', 'Login automático'], ['artefatos', 'Artefatos'], ['vigia', 'Vigia e avisos'], ['sempre', 'Sempre com você']]
const ALWAYS = ['commit', 'push', 'deploy', 'merge', 'rebase', 'apagar', 'produção', 'publicar']
// chave: [mínimo, máximo, passo, unidade]
const NUM = {
  avisoAntes: [0, 600, 10, 's'], esperaTecla: [0, 600, 10, 's'], empurroHora: [0, 30, 1, ''], empurroParada: [1, 10, 1, ''],
  retryJanela: [5, 1440, 5, 'min'], loginTentativas: [1, 10, 1, ''], loginIntervalo: [1, 240, 5, 'min'],
  compact: [10, 95, 5, '%'], circulo: [2, 20, 1, '×'], resumoHora: [0, 23, 1, 'h'],
}

const want = ref({}) // mudança enviada e ainda não confirmada pelo retrato novo
const v = computed(() => ({ ...(props.ajustes ?? {}), ...want.value }))
const msg = ref('')
const resetAsk = ref(false)
const scroller = ref(null)
const active = ref('ins')
const rulesCount = computed(() => {
  const on = props.regras.filter((r) => r.ligada)
  const sh = on.filter((r) => r.sombra).length
  return props.regras.length ? `${props.regras.length}${sh ? ` · ${sh} em sombra` : ''}` : ''
})

watch(() => props.ajustes, (a) => {
  if (!a) return
  const left = {}
  for (const [k, x] of Object.entries(want.value)) if (JSON.stringify(a[k]) !== JSON.stringify(x)) left[k] = x
  want.value = left
})

async function save(changes) {
  if (!props.canAnswer) return
  msg.value = ''
  want.value = { ...want.value, ...changes }
  try {
    await post('/api/ajustes', changes)
  } catch (e) {
    const rest = { ...want.value }
    for (const k of Object.keys(changes)) delete rest[k]
    want.value = rest
    msg.value = e.message
  }
}
const clamp = (k, x) => Math.min(NUM[k][1], Math.max(NUM[k][0], Math.round(x)))
const step = (k, dir) => save({ [k]: clamp(k, (v.value[k] ?? 0) + dir * NUM[k][2]) })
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
const cotaDraft = ref(null)
const cota = computed(() => cotaDraft.value ?? v.value.cota ?? 80)
const weekly = computed(() => props.quota?.weekly ?? null)
const holding = computed(() => weekly.value !== null && weekly.value >= cota.value)
const raiseTo = computed(() => (weekly.value === null || weekly.value >= 100 ? null : Math.min(100, Math.max(95, Math.ceil((weekly.value + 1) / 5) * 5))))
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
function jump(id) {
  active.value = id
  document.getElementById(`aj-${id}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}
function onScroll() {
  const top = scroller.value?.getBoundingClientRect().top ?? 0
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
})
const PUSH_NOTE = {
  on: 'Ativos neste aparelho.', off: 'Desligados neste aparelho.', denied: 'Bloqueados neste navegador: libere nas configurações do site.',
  install: 'No iPhone, abra pela Tela de Início para receber avisos.', unsupported: 'Este navegador não recebe avisos.',
}
</script>

<template>
  <div ref="scroller" class="spage aj" role="dialog" aria-modal="true" aria-labelledby="aj-title" @scroll.passive="onScroll" @keydown.esc="emit('close')">
    <header class="sp-head">
      <button ref="back" type="button" class="close back" aria-label="Voltar" @click="emit('close')">
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" style="stroke: var(--ink)" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 6l-6 6 6 6" /></svg>
      </button>
    </header>

    <div class="aj-main">
      <nav class="aj-nav" aria-label="Seções dos ajustes">
        <button v-for="[id, label] in SECTIONS" :key="id" type="button" :class="{ on: active === id }" :aria-current="active === id ? 'true' : null" @click="jump(id)">{{ label }}</button>
      </nav>

      <div class="aj-body">
        <div class="aj-top">
          <h1 id="aj-title">Ajustes</h1>
          <p class="mono">valem para todas as sessões · cada mudança salva na hora</p>
        </div>

        <p v-if="!ajustes" class="mono note">Carregando…</p>
        <template v-else>
          <div v-if="holding" class="aj-alert" role="status">
            <p>Cota semanal em <b>{{ weekly }}%</b>. Acima do limite de <b>{{ cota }}%</b>, o Jarbas segura o que faria sozinho.</p>
            <button v-if="raiseTo && raiseTo > cota" type="button" class="btn rec" :disabled="!canAnswer" @click="save({ cota: raiseTo })">Subir limite para {{ raiseTo }}%</button>
          </div>

          <section id="aj-ins" aria-labelledby="aj-h-ins">
            <div class="aj-hrow"><h2 id="aj-h-ins" class="aj-h">Instruções</h2><span class="mono">{{ rulesCount }}</span></div>
            <div class="aj-card rl-card">
              <RulesPanel :rules="regras" :sessions="sessions" :can-answer="canAnswer" :learn="learn" />
            </div>
          </section>

          <section id="aj-geral" aria-labelledby="aj-h-geral">
            <h2 id="aj-h-geral" class="aj-h">Geral</h2>
            <div class="aj-card">
              <label class="aj-row pick-row">
                <span class="aj-lab"><b>Jarbas ligado</b><span>Desligado, ele só mostra as pendências: não lê a fundo, não avisa e não digita em nenhuma sessão.</span></span>
                <input type="checkbox" role="switch" :checked="!paused" :disabled="!canAnswer" @change="setPaused" />
                <span class="tgl" aria-hidden="true"></span>
              </label>
              <div class="aj-row">
                <span class="aj-lab"><b>Sessão nova entra em</b><span>Fora: não lê. Avisa: só mostra e anota o que faria. Age: responde o que é simples.</span></span>
                <span class="seg" role="group" aria-label="Sessão nova entra em">
                  <button v-for="[k, label] in LEVELS" :key="k" type="button" :class="{ on: defaultLevel === k, age: k === 'age' }" :aria-pressed="defaultLevel === k" :disabled="!canAnswer" @click="setDefault(k)">{{ label }}</button>
                </span>
              </div>
              <div class="aj-row">
                <span class="aj-lab"><b>Pastas ignoradas</b><span>Nunca são lidas, em nenhum nível.</span></span>
                <span class="aj-chips">
                  <span v-for="g in ignored" :key="g.path" class="aj-chip">{{ g.label }}</span>
                  <span v-if="!ignored.length" class="mono note">nenhuma</span>
                  <button type="button" class="linkish" @click="emit('scope')">Editar</button>
                </span>
              </div>
            </div>
          </section>

          <section id="aj-sozinho" aria-labelledby="aj-h-sozinho">
            <h2 id="aj-h-sozinho" class="aj-h">Quando age sozinho</h2>
            <div class="aj-card">
              <div class="aj-row">
                <label class="aj-lab" for="aj-cota"><b>Segura tudo com a cota semanal acima de</b>
                  <span v-if="weekly !== null" class="mono" :class="holding ? 'aj-warn' : 'aj-ok'">agora em {{ weekly }}% → {{ holding ? 'segurando' : 'age' }}</span>
                  <span v-else class="mono">cota ainda não lida</span></label>
                <span class="aj-range"><input id="aj-cota" type="range" min="50" max="100" step="5" :value="cota" :disabled="!canAnswer"
                  @input="cotaDraft = Number($event.target.value)" @change="cotaDone" /><span class="mono">{{ cota }}%</span></span>
              </div>
              <div class="aj-row">
                <span class="aj-lab"><b>Aviso antes de digitar</b><span>Mostra “vou responder X” e espera. Dá para cancelar no app.</span></span>
                <span class="aj-num"><button type="button" aria-label="Menos" :disabled="!canAnswer" @click="step('avisoAntes', -1)">−</button><input :value="v.avisoAntes" inputmode="numeric" aria-label="Aviso antes de digitar, em segundos" :disabled="!canAnswer" @change="typed('avisoAntes', $event)" /><em>s</em><button type="button" aria-label="Mais" :disabled="!canAnswer" @click="step('avisoAntes', 1)">+</button></span>
              </div>
              <div class="aj-row">
                <span class="aj-lab"><b>Espera depois da sua última tecla</b><span>Se você digitou na sessão pelo app, ele não entra no meio.</span></span>
                <span class="aj-num"><button type="button" aria-label="Menos" :disabled="!canAnswer" @click="step('esperaTecla', -1)">−</button><input :value="v.esperaTecla" inputmode="numeric" aria-label="Espera depois da sua última tecla, em segundos" :disabled="!canAnswer" @change="typed('esperaTecla', $event)" /><em>s</em><button type="button" aria-label="Mais" :disabled="!canAnswer" @click="step('esperaTecla', 1)">+</button></span>
              </div>
            </div>
          </section>

          <section id="aj-empurra" aria-labelledby="aj-h-empurra">
            <h2 id="aj-h-empurra" class="aj-h">Empurrões</h2>
            <div class="aj-card">
              <label class="aj-row pick-row">
                <span class="aj-lab"><b>Empurrar sessão que parou antes do objetivo</b><span>Manda o próximo passo seguro, sempre lembrando de parar em commit e push.</span></span>
                <input type="checkbox" role="switch" :checked="v.empurra" :disabled="!canAnswer" @change="save({ empurra: !v.empurra })" />
                <span class="tgl" aria-hidden="true"></span>
              </label>
              <div class="aj-row" :class="{ dim: !v.empurra }">
                <span class="aj-lab"><b>Máximo por sessão, por hora</b></span>
                <span class="aj-num"><button type="button" aria-label="Menos" :disabled="!canAnswer" @click="step('empurroHora', -1)">−</button><input :value="v.empurroHora" inputmode="numeric" aria-label="Empurrões por hora" :disabled="!canAnswer" @change="typed('empurroHora', $event)" /><button type="button" aria-label="Mais" :disabled="!canAnswer" @click="step('empurroHora', 1)">+</button></span>
              </div>
              <div class="aj-row" :class="{ dim: !v.empurra }">
                <span class="aj-lab"><b>Chama você depois de</b><span>Empurrões seguidos sem o objetivo andar.</span></span>
                <span class="aj-num"><button type="button" aria-label="Menos" :disabled="!canAnswer" @click="step('empurroParada', -1)">−</button><input :value="v.empurroParada" inputmode="numeric" aria-label="Empurrões sem avanço" :disabled="!canAnswer" @change="typed('empurroParada', $event)" /><button type="button" aria-label="Mais" :disabled="!canAnswer" @click="step('empurroParada', 1)">+</button></span>
              </div>
            </div>
          </section>

          <section id="aj-conexao" aria-labelledby="aj-h-conexao">
            <h2 id="aj-h-conexao" class="aj-h">Erro de conexão</h2>
            <div class="aj-card">
              <label class="aj-row pick-row">
                <span class="aj-lab"><b>Mandar “continua” sozinho</b><span>Quando a resposta do Claude cai no meio, em Avisa e Age. Limite de uso e login ficam com você.</span></span>
                <input type="checkbox" role="switch" :checked="retryOn" :disabled="!canAnswer" @change="setRetry" />
                <span class="tgl" aria-hidden="true"></span>
              </label>
              <div class="aj-row" :class="{ dim: !retryOn }">
                <span class="aj-lab"><b>Espera antes de cada tentativa</b><span>1ª, 2ª e 3ª, em segundos. Depois disso, fica com você.</span></span>
                <span class="aj-chips">
                  <input v-for="(w, i) in v.retryEsperas" :key="i" class="aj-wait" :value="w" inputmode="numeric" :aria-label="`Espera antes da tentativa ${i + 1}, em segundos`" :disabled="!canAnswer" @change="typedWait(i, $event)" />
                </span>
              </div>
              <div class="aj-row" :class="{ dim: !retryOn }">
                <span class="aj-lab"><b>Erro mais velho que isso fica com você</b></span>
                <span class="aj-num"><button type="button" aria-label="Menos" :disabled="!canAnswer" @click="step('retryJanela', -1)">−</button><input :value="v.retryJanela" inputmode="numeric" aria-label="Minutos" :disabled="!canAnswer" @change="typed('retryJanela', $event)" /><em>min</em><button type="button" aria-label="Mais" :disabled="!canAnswer" @click="step('retryJanela', 1)">+</button></span>
              </div>
            </div>
          </section>

          <section id="aj-login" aria-labelledby="aj-h-login">
            <h2 id="aj-h-login" class="aj-h">Login automático</h2>
            <div class="aj-card">
              <label class="aj-row pick-row">
                <span class="aj-lab"><b>Entrar sozinho em telas locais</b><span>localhost e *.localhost, numa aba própria do Jarbas no Chrome.</span></span>
                <input type="checkbox" role="switch" :checked="v.login" :disabled="!canAnswer" @change="save({ login: !v.login })" />
                <span class="tgl" aria-hidden="true"></span>
              </label>
              <div class="aj-row" :class="{ dim: !v.login }">
                <span class="aj-lab"><b>Tentativas quando falha</b></span>
                <span class="aj-num"><button type="button" aria-label="Menos" :disabled="!canAnswer" @click="step('loginTentativas', -1)">−</button><input :value="v.loginTentativas" inputmode="numeric" aria-label="Tentativas" :disabled="!canAnswer" @change="typed('loginTentativas', $event)" /><button type="button" aria-label="Mais" :disabled="!canAnswer" @click="step('loginTentativas', 1)">+</button></span>
              </div>
              <div class="aj-row" :class="{ dim: !v.login }">
                <span class="aj-lab"><b>Intervalo entre tentativas</b></span>
                <span class="aj-num"><button type="button" aria-label="Menos" :disabled="!canAnswer" @click="step('loginIntervalo', -1)">−</button><input :value="v.loginIntervalo" inputmode="numeric" aria-label="Minutos" :disabled="!canAnswer" @change="typed('loginIntervalo', $event)" /><em>min</em><button type="button" aria-label="Mais" :disabled="!canAnswer" @click="step('loginIntervalo', 1)">+</button></span>
              </div>
              <div class="aj-row">
                <span class="aj-lab"><b>Login usado</b><span>A senha nunca aparece aqui. Para trocar, edite o arquivo.</span></span>
                <span class="aj-chip">{{ ajustes.loginEnv ? '~/.jarbas/.env · configurado' : 'sem .env · senha salva no Chrome' }}</span>
              </div>
            </div>
          </section>

          <section id="aj-artefatos" aria-labelledby="aj-h-artefatos">
            <h2 id="aj-h-artefatos" class="aj-h">Artefatos</h2>
            <div class="aj-card">
              <label class="aj-row pick-row">
                <span class="aj-lab"><b>Mockups das sessões no Jarbas</b><span>A sessão publica aqui e manda o link, para ver em Desktop e Mobile. Desligado, ela usa o Claude Artifacts.</span></span>
                <input type="checkbox" role="switch" :checked="v.artefatos" :disabled="!canAnswer" @change="save({ artefatos: !v.artefatos })" />
                <span class="tgl" aria-hidden="true"></span>
              </label>
              <div class="aj-row">
                <span class="aj-lab"><b>Publicados</b><span>Os que já estão no Jarbas continuam abrindo mesmo desligado.</span></span>
                <a class="btn text sm" href="/a">Ver artefatos</a>
              </div>
            </div>
          </section>

          <section id="aj-vigia" aria-labelledby="aj-h-vigia">
            <h2 id="aj-h-vigia" class="aj-h">Vigia e avisos</h2>
            <div class="aj-card">
              <div class="aj-row">
                <span class="aj-lab"><b>Propor /compact com o contexto em</b></span>
                <span class="aj-num"><button type="button" aria-label="Menos" :disabled="!canAnswer" @click="step('compact', -1)">−</button><input :value="v.compact" inputmode="numeric" aria-label="Por cento do contexto" :disabled="!canAnswer" @change="typed('compact', $event)" /><em>%</em><button type="button" aria-label="Mais" :disabled="!canAnswer" @click="step('compact', 1)">+</button></span>
              </div>
              <div class="aj-row">
                <span class="aj-lab"><b>“Andando em círculos” com o mesmo erro</b><span>Vezes seguidas no mesmo turno.</span></span>
                <span class="aj-num"><button type="button" aria-label="Menos" :disabled="!canAnswer" @click="step('circulo', -1)">−</button><input :value="v.circulo" inputmode="numeric" aria-label="Vezes" :disabled="!canAnswer" @change="typed('circulo', $event)" /><em>×</em><button type="button" aria-label="Mais" :disabled="!canAnswer" @click="step('circulo', 1)">+</button></span>
              </div>
              <div class="aj-row">
                <span class="aj-lab"><b>Resumo do dia às</b><span>No celular, uma vez por dia.</span></span>
                <span class="aj-num"><button type="button" aria-label="Menos" :disabled="!canAnswer" @click="step('resumoHora', -1)">−</button><input :value="v.resumoHora" inputmode="numeric" aria-label="Hora" :disabled="!canAnswer" @change="typed('resumoHora', $event)" /><em>h</em><button type="button" aria-label="Mais" :disabled="!canAnswer" @click="step('resumoHora', 1)">+</button></span>
              </div>
              <div class="aj-row">
                <span class="aj-lab"><b>Avisos no celular</b><span>{{ PUSH_NOTE[pushState] }} <button v-if="pushState === 'on'" type="button" class="linkish" @click="testPush">Testar</button></span></span>
                <button v-if="pushState === 'off'" type="button" class="btn text sm" @click="enablePush">Ativar</button>
              </div>
            </div>
          </section>

          <section id="aj-sempre" aria-labelledby="aj-h-sempre">
            <h2 id="aj-h-sempre" class="aj-h">Sempre com você</h2>
            <div class="aj-card aj-always">
              <p><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><rect x="5" y="11" width="14" height="9" rx="2" /><path d="M8 11V8a4 4 0 0 1 8 0v3" /></svg>
                Nunca age sozinho nisso, em nenhum ajuste.</p>
              <span class="aj-chips"><span v-for="w in ALWAYS" :key="w" class="aj-chip">{{ w }}</span></span>
            </div>
          </section>

          <p v-if="msg" class="mono note err" role="status">{{ msg }}</p>
          <p class="aj-reset">
            <button type="button" class="linkish" :disabled="!canAnswer" @click="reset">{{ resetAsk ? 'Clique de novo para voltar tudo ao padrão' : 'Voltar tudo ao padrão' }}</button>
            <span v-if="resetAsk" class="mono note"> · os níveis das sessões e as pastas ignoradas não mudam · <button type="button" class="linkish" @click="resetAsk = false">cancelar</button></span>
          </p>
        </template>
      </div>
    </div>
  </div>
</template>

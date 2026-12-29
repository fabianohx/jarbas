<script setup>
// Watch closely (mockup A, docs/mockups/de-perto-falar): uma linha por escolha, pedidos do fim em checklist e a mensagem final dobrada.
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { clock, post } from './api.js'
import { t, tn } from './i18n.js'

const props = defineProps({
  session: { type: Object, required: true },
  canAnswer: Boolean,
})
const emit = defineEmits(['close', 'done'])

const on = computed(() => props.session.deperto)
const goal = computed(() => props.session.goal)
const TEMPOS = [[30, '30 min'], [60, '1 h'], [120, '2 h'], [240, '4 h'], ['', 'Until done']]
const f0 = on.value?.fim || { testes: true, loop: { limpos: 2, max: 5 }, design: false, clareza: true }
const tempo = ref(on.value?.concluir ? '' : 120)
const alvo = ref(goal.value?.text ? 'mapeado' : 'outro')
const alvoText = ref('')
const parada = ref(on.value?.instrucao ? 'minha' : 'seguir')
const instrucao = ref(on.value?.instrucao || '')
const pedidos = ref({ testes: !!f0.testes, loop: !!f0.loop, design: !!f0.design, clareza: !!f0.clareza })
const limpos = ref(f0.loop?.limpos || 2)
const maxC = ref(f0.loop?.max || 5)
const busy = ref('')
const err = ref('')

const CHECKS = [
  ['testes', 'Tests', 'failures + summary'],
  ['loop', 'Validation loop', ''],
  ['design', 'Design review', 'frontend-design'],
  ['clareza', 'Clarity review', 'product-designer'],
]

// o mesmo texto de deperto.final_message(): numa linha só
const mensagem = computed(() => {
  const p = pedidos.value
  const items = []
  if (p.testes) items.push(t('run the tests and show me only failures and the summary'))
  if (p.loop) items.push(tn(limpos.value, 'run the browser validation loop (skill n-loop-validacao-e2e) until {n} clean cycle in a row, max {max}',
    'run the browser validation loop (skill n-loop-validacao-e2e) until {n} clean cycles in a row, max {max}', { max: maxC.value }))
  if (p.design) items.push(t('review the design with the frontend-design skill and fix what you find'))
  if (p.clareza) items.push(t('review clarity and objectivity with the product-designer skill and fix what you find'))
  if (!items.length) return ''
  return t('Goal reached. Before wrapping up, in order: {items}.', { items: items.map((s, i) => `${i + 1}) ${s}`).join('; ') })
})

const ate = computed(() => clock(new Date(Date.now() + (tempo.value || 480) * 60000).toISOString()))
const sessLeft = computed(() => (goal.value?.left || []).filter((l) => l.who !== 'voce'))
const yoursLeft = computed(() => (goal.value?.left || []).find((l) => l.who === 'voce'))
const canStart = computed(() => props.canAnswer && !busy.value && (alvo.value === 'mapeado' || alvoText.value.trim())
  && (parada.value === 'seguir' || instrucao.value.trim()))

function step(which, d) {
  if (which === 'limpos') limpos.value = Math.min(maxC.value, Math.max(1, limpos.value + d))
  else maxC.value = Math.min(20, Math.max(limpos.value, maxC.value + d))
}

async function start() {
  if (!canStart.value) return
  busy.value = 'start'
  const [minutos, hora] = [tempo.value, ate.value] // o que foi enviado, mesmo que a escolha mude durante a espera
  err.value = ''
  try {
    await post('/api/deperto', {
      sessionId: props.session.sessionId,
      minutos: minutos || null,
      alvo: alvo.value === 'outro' ? alvoText.value.trim() : '',
      instrucao: parada.value === 'minha' ? instrucao.value.trim() : '',
      fim: { testes: pedidos.value.testes, design: pedidos.value.design, clareza: pedidos.value.clareza,
        loop: pedidos.value.loop ? { limpos: limpos.value, max: maxC.value } : null },
    })
    emit('done', on.value ? t('Saved. Jarbas keeps watching closely.') : minutos ? t('Watching closely until {time}.', { time: hora }) : t('Watching closely until done.'))
  } catch (e) {
    err.value = e.message
  } finally {
    busy.value = ''
  }
}

async function stop() {
  busy.value = 'stop'
  err.value = ''
  try {
    await post('/api/deperto', { sessionId: props.session.sessionId, parar: true })
    emit('done', t('Stopped watching closely. Back to the previous level.'))
  } catch (e) {
    err.value = e.message
  } finally {
    busy.value = ''
  }
}

const box = ref(null)
const fecha = () => { if (!busy.value) emit('close') } // no meio do envio, fechar pareceria desistir
const onKey = (e) => { if (e.key === 'Escape') { e.preventDefault(); fecha() } } // preventDefault: não fecha também a sessão de trás
onMounted(() => { document.addEventListener('keydown', onKey); nextTick(() => box.value?.querySelector('.dp-seg [aria-pressed="true"]')?.focus()) })
onBeforeUnmount(() => document.removeEventListener('keydown', onKey))
</script>

<template>
  <div class="dp-wrap">
    <div class="dp-scrim" aria-hidden="true" @click="fecha"></div>
    <section ref="box" class="dp" :inert="!!busy" role="dialog" aria-modal="true" aria-labelledby="dp-t">
      <header class="dp-top">
        <div>
          <h2 id="dp-t" class="dp-title">{{ on ? t('Adjust watching closely') : t('Watch closely') }}</h2>
          <span class="dp-who"><i aria-hidden="true"></i>{{ session.name }}</span>
        </div>
        <button type="button" class="close" :aria-label="t('Close')" @click="emit('close')">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" style="stroke: var(--ink)" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18" /></svg>
        </button>
      </header>

      <div class="dp-row">
        <span class="dp-lbl" id="dp-l-for">{{ t('For') }}</span>
        <div class="dp-seg" role="group" aria-labelledby="dp-l-for">
          <button v-for="[v, label] in TEMPOS" :key="v" type="button" :aria-pressed="tempo === v" @click="tempo = v">{{ t(label) }}</button>
        </div>
      </div>

      <div class="dp-row">
        <span class="dp-lbl" id="dp-l-until">{{ t('Keep going until') }}</span>
        <div class="dp-opts" role="radiogroup" aria-labelledby="dp-l-until">
          <button v-if="goal?.text" type="button" class="dp-opt" role="radio" :aria-checked="alvo === 'mapeado'" @click="alvo = 'mapeado'">
            <span class="dp-r" aria-hidden="true"></span>
            <span>
              <span class="dp-ot">{{ t('The mapped goal') }}</span>
              <span class="dp-os">{{ goal.text }}<template v-if="sessLeft.length"> · {{ tn(sessLeft.length, '{n} step left for the session', '{n} steps left for the session') }}</template><template v-if="yoursLeft">. {{ t('Stops at') }} <em>“{{ yoursLeft.item }}”</em>: {{ t('that one is yours.') }}</template></span>
            </span>
          </button>
          <button type="button" class="dp-opt" role="radio" :aria-checked="alvo === 'outro'" @click="alvo = 'outro'">
            <span class="dp-r" aria-hidden="true"></span><span class="dp-ot">{{ t('Another goal…') }}</span>
          </button>
          <input v-if="alvo === 'outro'" v-model="alvoText" class="dp-input" maxlength="200" :aria-label="t('What must be ready at the end')"
            :placeholder="t('E.g.: agents screen matching the mockup, with the save error handled')" />
        </div>
      </div>

      <div class="dp-row">
        <span class="dp-lbl" id="dp-l-stop">{{ t('At each stop') }}</span>
        <div class="dp-col">
          <div class="dp-seg" role="group" aria-labelledby="dp-l-stop">
            <button type="button" :aria-pressed="parada === 'seguir'" @click="parada = 'seguir'">{{ t('Continue without asking') }}</button>
            <button type="button" :aria-pressed="parada === 'minha'" @click="parada = 'minha'">{{ t('Send my instruction…') }}</button>
          </div>
          <textarea v-if="parada === 'minha'" v-model="instrucao" class="dp-input" rows="2" maxlength="400"
            :aria-label="t('Jarbas sends this, plus the next step, at each stop')" :placeholder="t('Jarbas sends this, plus the next step, at each stop')"></textarea>
        </div>
      </div>

      <div class="dp-row">
        <span class="dp-lbl" id="dp-l-end">{{ t('When done, ask for') }}</span>
        <div class="dp-checks" role="group" aria-labelledby="dp-l-end">
          <div v-for="[k, label, hint] in CHECKS" :key="k" class="dp-chk">
            <button type="button" class="dp-box" role="checkbox" :aria-checked="pedidos[k]" :aria-label="t(label)" @click="pedidos[k] = !pedidos[k]"></button>
            <span class="dp-name" @click="pedidos[k] = !pedidos[k]">{{ t(label) }}</span>
            <span v-if="k === 'loop'" class="mono dp-step">
              <button type="button" :aria-label="t('Fewer clean cycles')" @click="step('limpos', -1)">−</button><b>{{ limpos }}</b><button type="button" :aria-label="t('More clean cycles')" @click="step('limpos', 1)">+</button>
              {{ t('clean in a row, max') }}
              <button type="button" :aria-label="t('Fewer cycles at most')" @click="step('max', -1)">−</button><b>{{ maxC }}</b><button type="button" :aria-label="t('More cycles at most')" @click="step('max', 1)">+</button>
            </span>
            <span v-else class="mono dp-hint">{{ t(hint) }}</span>
          </div>
        </div>
      </div>

      <details class="dp-prev">
        <summary>{{ t('Message Jarbas sends at the end') }}</summary>
        <p class="mono">{{ mensagem || t('Nothing: when only your part is left, Jarbas stops pushing and lets you know.') }}</p>
      </details>

      <p v-if="err" class="mono note err" role="alert">{{ err }}</p>
      <footer class="dp-foot">
        <span class="dp-when"><template v-if="tempo">{{ t('Until') }} <b>{{ ate }}</b>.</template><template v-else>{{ t('Until done, 8 h at most.') }}</template> {{ t('Never commits, pushes or deletes. Stop anytime.') }}</span>
        <button v-if="on" type="button" class="btn text" :disabled="!!busy" @click="stop">{{ busy === 'stop' ? t('Stopping…') : t('Stop') }}</button>
        <button v-else type="button" class="btn text" @click="emit('close')">{{ t('Cancel') }}</button>
        <button type="button" class="btn rec" :disabled="!canStart" @click="start">{{ busy === 'start' ? t('Starting…') : on ? t('Save') : t('Start watching') }}</button>
      </footer>
    </section>
  </div>
</template>

<style scoped>
.dp-wrap { position: fixed; inset: 0; z-index: 80; display: flex; justify-content: center; align-items: flex-start; padding: 56px 24px; overflow: auto; }
.dp-scrim { position: fixed; inset: 0; background: var(--shade); }
.dp {
  position: relative; width: 100%; max-width: 700px; background: var(--card); border: 1px solid var(--rule); border-radius: 22px;
  padding: 28px 30px; box-sizing: border-box; display: flex; flex-direction: column; gap: 22px; box-shadow: 0 30px 80px rgba(0, 0, 0, 0.3);
}
.dp-top { display: flex; align-items: flex-start; gap: 12px; }
.dp-top > div { flex: 1; min-width: 0; }
.dp-title { margin: 0; font-size: 20px; font-weight: 500; letter-spacing: -0.2px; color: var(--ink); }
.dp-who { display: block; margin-top: 2px; font-size: 13px; color: var(--muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.dp-who i { display: inline-block; width: 7px; height: 7px; border-radius: 50%; background: var(--orange); margin-right: 6px; vertical-align: 1px; }

.dp-row { display: grid; grid-template-columns: 136px 1fr; gap: 16px; align-items: start; }
.dp-lbl { font-size: 14px; color: var(--muted); padding-top: 9px; }
.dp-col { display: flex; flex-direction: column; gap: 8px; min-width: 0; }

.dp-seg { display: inline-flex; flex-wrap: wrap; gap: 2px; padding: 3px; border: 1px solid var(--line); border-radius: 12px; justify-self: start; }
.dp-seg button { white-space: nowrap; height: 32px; padding: 0 13px; border: 0; border-radius: 9px; background: transparent; color: var(--body); font: inherit; font-size: 14px; cursor: pointer; }
.dp-seg button[aria-pressed="true"] { background: var(--ink); color: var(--paper); font-weight: 500; }

.dp-opts { display: flex; flex-direction: column; gap: 6px; min-width: 0; }
.dp-opt {
  display: flex; gap: 12px; align-items: flex-start; width: 100%; padding: 10px 12px; border-radius: 12px; border: 1px solid var(--line);
  background: transparent; color: var(--ink); font: inherit; text-align: left; cursor: pointer;
}
.dp-opt[aria-checked="true"] { border-color: var(--accent-ink); background: var(--tint); }
.dp-r { width: 16px; height: 16px; flex: none; margin-top: 2px; border-radius: 50%; border: 1.5px solid var(--quiet); box-sizing: border-box; }
.dp-opt[aria-checked="true"] .dp-r { border: 5px solid var(--accent); }
.dp-ot { font-size: 14px; }
.dp-os { display: block; margin-top: 2px; font-size: 13px; line-height: 1.45; color: var(--muted); }
.dp-os em { font-style: normal; color: var(--orange-ink); }
.dp-input {
  font: inherit; font-size: 14px; line-height: 21px; color: var(--ink); background: var(--paper); border: 1px solid var(--line);
  border-radius: 12px; padding: 10px 12px; resize: vertical; box-sizing: border-box; width: 100%;
}

.dp-checks { display: flex; flex-direction: column; }
.dp-chk { display: flex; align-items: center; gap: 12px; padding: 9px 0; border-bottom: 1px solid var(--rule); font-size: 14px; }
.dp-chk:last-child { border-bottom: 0; }
.dp-box { width: 18px; height: 18px; flex: none; padding: 0; border-radius: 5px; border: 1.5px solid var(--quiet); background: transparent; cursor: pointer; display: grid; place-items: center; }
.dp-box[aria-checked="true"] { background: var(--accent); border-color: var(--accent); }
.dp-box[aria-checked="true"]::after { content: ""; width: 9px; height: 5px; border: 2px solid var(--on-accent); border-top: 0; border-right: 0; transform: rotate(-45deg) translate(1px, -1px); }
.dp-name { flex: 1; color: var(--ink); cursor: pointer; }
.dp-hint { font-size: 12px; color: var(--muted); }
.dp-step { display: inline-flex; align-items: center; gap: 4px; font-size: 12px; color: var(--muted); }
.dp-step button { width: 24px; height: 24px; padding: 0; border-radius: 50%; border: 1px solid var(--line); background: transparent; color: var(--ink); cursor: pointer; font-size: 13px; line-height: 1; }
.dp-step b { min-width: 12px; text-align: center; color: var(--ink); font-weight: 500; }

.dp-prev { border-radius: 12px; background: var(--paper); border: 1px solid var(--rule); }
.dp-prev summary { display: flex; gap: 8px; padding: 11px 14px; font-size: 13px; color: var(--body); cursor: pointer; list-style: none; }
.dp-prev summary::-webkit-details-marker { display: none; }
.dp-prev summary::before { content: "›"; color: var(--muted); transition: transform 0.15s; }
.dp-prev[open] summary::before { transform: rotate(90deg); }
.dp-prev p { margin: 0; padding: 0 14px 14px; font-size: 12.5px; line-height: 1.65; color: var(--body); }

.dp-seg button:focus-visible, .dp-opt:focus-visible, .dp-box:focus-visible, .dp-step button:focus-visible, .dp-prev summary:focus-visible { outline: 2px solid var(--accent-ink); outline-offset: 2px; }
.dp-foot { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; padding-top: 18px; border-top: 1px solid var(--rule); }
.dp-when { flex: 1 1 220px; font-size: 13px; line-height: 1.45; color: var(--muted); }
.dp-when b { color: var(--ink); font-weight: 500; }

@media (max-width: 720px) {
  .dp-wrap { padding: 0; align-items: flex-end; }
  .dp { max-width: none; border-radius: 24px 24px 0 0; padding: 20px 20px calc(env(safe-area-inset-bottom) + 20px); gap: 18px; max-height: 92vh; overflow: auto; }
  .dp-row { grid-template-columns: 1fr; gap: 8px; }
  .dp-lbl { padding-top: 0; }
  .dp-seg { display: flex; }
  .dp-seg button { flex: 1; padding: 0 6px; font-size: 13px; }
  .dp-chk { flex-wrap: wrap; }
  .dp-chk .dp-step { width: 100%; padding-left: 30px; }
  .dp-foot .btn { flex: 1; }
}
@media (prefers-reduced-motion: reduce) { .dp-prev summary::before { transition: none; } }
</style>

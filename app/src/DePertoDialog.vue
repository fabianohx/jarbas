<script setup>
// Acompanhar de perto (proposta B): uma frase com as escolhas, os pedidos do fim e a mensagem exata que vai no fim.
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { clock, post } from './api.js'

const props = defineProps({
  session: { type: Object, required: true },
  canAnswer: Boolean,
})
const emit = defineEmits(['close', 'done'])

const on = computed(() => props.session.deperto)
const goal = computed(() => props.session.goal)
const TEMPOS = [[30, '30 min'], [60, '1 hora'], [120, '2 horas'], [240, '4 horas'], ['', 'até concluir']]
const SEGUIR = 'Siga para o próximo passo do objetivo sem me perguntar. Só pare para commit, push, apagar ou produção.'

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

const CHIPS = computed(() => [
  ['testes', 'Testes'],
  ['loop', `Loop de validação · ${limpos.value} limpo${limpos.value > 1 ? 's' : ''}, máx. ${maxC.value}`],
  ['design', 'Design · frontend-design'],
  ['clareza', 'Clareza · product-designer'],
])
// o mesmo texto de deperto.final_message(): numa linha só
const mensagem = computed(() => {
  const p = pedidos.value
  const items = []
  if (p.testes) items.push('rode os testes e me mostre só falhas e o resumo')
  if (p.loop) {
    const s = limpos.value > 1 ? 's' : ''
    items.push(`rode o loop de validação no navegador (skill n-loop-validacao-e2e) até ${limpos.value} ciclo${s} seguido${s} sem ajuste, no máximo ${maxC.value}`)
  }
  if (p.design) items.push('revise o design com a skill frontend-design e corrija o que achar')
  if (p.clareza) items.push('revise clareza e objetividade com a skill product-designer e corrija o que achar')
  if (!items.length) return ''
  return `Objetivo atingido. Antes de encerrar, em ordem: ${items.map((t, i) => `${i + 1}) ${t}`).join('; ')}.`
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
  err.value = ''
  try {
    await post('/api/deperto', {
      sessionId: props.session.sessionId,
      minutos: tempo.value || null,
      alvo: alvo.value === 'outro' ? alvoText.value.trim() : '',
      instrucao: parada.value === 'minha' ? instrucao.value.trim() : '',
      fim: { testes: pedidos.value.testes, design: pedidos.value.design, clareza: pedidos.value.clareza,
        loop: pedidos.value.loop ? { limpos: limpos.value, max: maxC.value } : null },
    })
    emit('done', on.value ? 'Ajustado. O Jarbas segue de perto.' : `Acompanhando de perto até ${tempo.value ? ate.value : 'concluir'}.`)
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
    emit('done', 'Parei de acompanhar de perto. Voltou ao nível de antes.')
  } catch (e) {
    err.value = e.message
  } finally {
    busy.value = ''
  }
}
const box = ref(null)
const onKey = (e) => { if (e.key === 'Escape') emit('close') }
onMounted(() => { document.addEventListener('keydown', onKey); nextTick(() => box.value?.querySelector('select')?.focus()) })
onBeforeUnmount(() => document.removeEventListener('keydown', onKey))
</script>

<template>
  <div class="dp-wrap">
    <div class="dp-scrim" aria-hidden="true" @click="emit('close')"></div>
    <section ref="box" class="dp" role="dialog" aria-modal="true" aria-labelledby="dp-t">
      <header class="dp-top">
        <h2 id="dp-t" class="mono dp-eyebrow">{{ on ? 'AJUSTAR · DE PERTO' : 'ACOMPANHAR DE PERTO' }} · {{ session.name }}</h2>
        <button type="button" class="close" aria-label="Fechar" @click="emit('close')">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" style="stroke: var(--ink)" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18" /></svg>
        </button>
      </header>

      <p class="dp-sentence">
        Olhar de perto por
        <select v-model="tempo" class="dp-pill" aria-label="Por quanto tempo">
          <option v-for="[v, t] in TEMPOS" :key="v" :value="v">{{ t }}</option>
        </select>
        e insistir até
        <select v-model="alvo" class="dp-pill" aria-label="Até onde">
          <option v-if="goal?.text" value="mapeado">o objetivo mapeado</option>
          <option value="outro">outro objetivo…</option>
        </select>.
        Em cada parada,
        <select v-model="parada" class="dp-pill" aria-label="O que mandar em cada parada">
          <option value="seguir">seguir sem perguntar</option>
          <option value="minha">mandar uma instrução minha…</option>
        </select>.
        No fim, pedir:
      </p>

      <label v-if="alvo === 'outro'" class="dp-field">
        <span>O que precisa estar pronto no fim</span>
        <input v-model="alvoText" maxlength="200" placeholder="Ex.: tela de agentes igual ao mockup, com erro de salvar tratado" />
      </label>
      <label v-if="parada === 'minha'" class="dp-field">
        <span>O Jarbas manda isto, mais o próximo passo, em cada parada</span>
        <textarea v-model="instrucao" rows="2" maxlength="400" :placeholder="SEGUIR"></textarea>
      </label>

      <div class="dp-chips" role="group" aria-label="Pedidos do fim">
        <button v-for="[k, t] in CHIPS" :key="k" type="button" class="dp-chip" :class="{ on: pedidos[k] }" :aria-pressed="pedidos[k]" @click="pedidos[k] = !pedidos[k]">
          {{ pedidos[k] ? '✓' : '+' }} {{ t }}
        </button>
      </div>
      <div v-if="pedidos.loop" class="mono dp-loop">
        <span>loop: até</span>
        <button type="button" aria-label="Menos ciclos limpos" @click="step('limpos', -1)">−</button><b>{{ limpos }}</b><button type="button" aria-label="Mais ciclos limpos" @click="step('limpos', 1)">+</button>
        <span>limpos seguidos · no máximo</span>
        <button type="button" aria-label="Menos ciclos no máximo" @click="step('max', -1)">−</button><b>{{ maxC }}</b><button type="button" aria-label="Mais ciclos no máximo" @click="step('max', 1)">+</button>
      </div>

      <section class="dp-prev" aria-labelledby="dp-prev">
        <h3 id="dp-prev" class="mono dp-eyebrow">O QUE O JARBAS VAI MANDAR NO FIM</h3>
        <p class="mono">{{ mensagem || 'Nada: quando só faltar o que é seu, o Jarbas para de insistir e te avisa.' }}</p>
      </section>

      <p v-if="alvo === 'mapeado' && goal?.text" class="mono dp-goal">
        Objetivo: {{ goal.text }}<template v-if="sessLeft.length"> · falta{{ sessLeft.length > 1 ? 'm' : '' }} {{ sessLeft.length }} da sessão</template><template v-if="yoursLeft">. Para em “{{ yoursLeft.item }}”: isso é seu.</template>
      </p>
      <p v-if="err" class="mono note err" role="alert">{{ err }}</p>

      <footer class="dp-foot">
        <span class="mono dp-when">{{ tempo ? `até ${ate}` : 'até concluir · no máximo 8 h' }} · nunca commit, push ou apagar · pare quando quiser</span>
        <button v-if="on" type="button" class="btn text" :disabled="!!busy" @click="stop">{{ busy === 'stop' ? 'Parando…' : 'Parar' }}</button>
        <button v-else type="button" class="btn text" @click="emit('close')">Cancelar</button>
        <button type="button" class="btn rec" :disabled="!canStart" @click="start">{{ busy === 'start' ? 'Ligando…' : on ? 'Salvar ajuste' : 'Começar' }}</button>
      </footer>
    </section>
  </div>
</template>

<style scoped>
.dp-wrap { position: fixed; inset: 0; z-index: 80; display: flex; justify-content: center; align-items: flex-start; padding: 56px 24px; overflow: auto; }
.dp-scrim { position: fixed; inset: 0; background: var(--shade); }
.dp {
  position: relative; width: 100%; max-width: 760px; background: var(--card); border: 1px solid var(--rule); border-radius: 24px;
  padding: 32px 36px; box-sizing: border-box; display: flex; flex-direction: column; gap: 24px; box-shadow: 0 30px 80px rgba(0, 0, 0, 0.35);
}
.dp-top { display: flex; align-items: center; gap: 16px; }
.dp-eyebrow { margin: 0; flex: 1; font-size: 12px; font-weight: 400; letter-spacing: 1px; color: var(--muted); text-transform: uppercase; }
.dp-sentence { margin: 0; font-size: 28px; line-height: 52px; letter-spacing: -0.4px; color: var(--ink); }
.dp-pill {
  font: inherit; font-size: 24px; height: 44px; padding: 0 14px; border-radius: 40px; border: 1px dashed var(--orange);
  background: color-mix(in srgb, var(--orange) 12%, transparent); color: var(--orange-ink); cursor: pointer; vertical-align: middle; max-width: 100%;
  field-sizing: content; appearance: none; -webkit-appearance: none; padding-right: 38px;
  background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='12' height='8'%3E%3Cpath d='M1 1l5 5 5-5' fill='none' stroke='%23ff5900' stroke-width='1.8'/%3E%3C/svg%3E");
  background-repeat: no-repeat; background-position: right 16px center;
}
.dp-pill option { color: initial; background: initial; }
.dp-pill:focus-visible, .dp-chip:focus-visible, .dp-loop button:focus-visible { outline: 2px solid var(--ink); outline-offset: 2px; }
.dp-field { display: flex; flex-direction: column; gap: 6px; font-size: 14px; color: var(--body); }
.dp-field input, .dp-field textarea {
  font: inherit; font-size: 15px; line-height: 22px; color: var(--ink); background: var(--paper); border: 1px solid var(--line);
  border-radius: 14px; padding: 12px 14px; resize: vertical;
}
.dp-chips { display: flex; flex-wrap: wrap; gap: 8px; }
.dp-chip {
  height: 44px; padding: 0 18px; border-radius: 40px; border: 1px solid var(--line); background: transparent; color: var(--body);
  font: inherit; font-size: 15px; cursor: pointer;
}
.dp-chip.on { background: var(--orange); border-color: var(--orange); color: var(--paper); font-weight: 500; }
.dp-loop { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; font-size: 12px; color: var(--text-2); margin-top: -12px; }
.dp-loop button { width: 32px; height: 32px; border-radius: 50%; border: 1px solid var(--line); background: transparent; color: var(--ink); cursor: pointer; font-size: 15px; }
.dp-loop b { min-width: 14px; text-align: center; color: var(--ink); font-weight: 500; font-size: 14px; }
.dp-prev { background: var(--paper); border: 1px solid var(--rule); border-radius: 16px; padding: 16px 20px; display: flex; flex-direction: column; gap: 8px; }
.dp-prev p { margin: 0; font-size: 13px; line-height: 21px; color: var(--body); }
.dp-goal { margin: 0; font-size: 12px; line-height: 18px; color: var(--muted); }
.dp-foot { display: flex; align-items: center; gap: 12px; padding-top: 20px; border-top: 1px solid var(--rule); flex-wrap: wrap; }
.dp-when { flex: 1 1 220px; font-size: 12px; line-height: 18px; color: var(--text-2); }
@media (max-width: 720px) {
  .dp-wrap { padding: 0; align-items: flex-end; }
  .dp { max-width: none; border-radius: 24px 24px 0 0; padding: 20px 20px calc(env(safe-area-inset-bottom) + 20px); gap: 18px; max-height: 92vh; overflow: auto; }
  .dp-sentence { font-size: 20px; line-height: 40px; }
  .dp-pill { font-size: 17px; height: 36px; padding: 0 30px 0 12px; background-position: right 12px center; }
  .dp-chip { font-size: 14px; padding: 0 14px; }
  .dp-foot .btn { flex: 1; }
}
</style>

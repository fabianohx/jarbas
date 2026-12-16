<script setup>
// Objetivo da sessão: de onde veio, progresso, o que falta e o que foi feito; editar, trocar e responder sozinho.
import { ref, watch } from 'vue'
import { post } from './api.js'

const props = defineProps({ item: { type: Object, required: true }, canAnswer: Boolean, showAuto: { type: Boolean, default: true }, compact: Boolean })
const SOURCE_LABEL = { voce: 'definido por você', goal: 'do /goal', inferido: 'deduzido dos seus pedidos' }
const total = (g) => (g?.done?.length || 0) + (g?.left?.length || 0)
const pct = (g) => (total(g) ? Math.round((g.done.length * 100) / total(g)) : 0)
const editing = ref(false)
const doneOpen = ref(false) // compacto: o feito fica recolhido numa linha
const draft = ref('')
const msg = ref('')
watch(() => props.item.sessionId, () => { editing.value = false; msg.value = '' })

async function send(url, body) {
  msg.value = ''
  try {
    await post(url, body)
    return true
  } catch (e) {
    msg.value = e.message
    return false
  }
}
function start() {
  draft.value = props.item.goal?.text || ''
  editing.value = true
}
async function save(text) {
  if (await send('/api/goal', { sessionId: props.item.sessionId, text })) editing.value = false
}
const keep = () => send('/api/goal', { sessionId: props.item.sessionId, keep: props.item.goal.suggest })
const setAuto = (on) => send('/api/auto', { sessionId: props.item.sessionId, on })
</script>

<template>
  <section class="block goal-sec" :aria-labelledby="`goal-${item.sessionId}`">
    <div class="goal-head">
      <h3 :id="`goal-${item.sessionId}`" class="eyebrow">Objetivo</h3>
      <span v-if="item.goal && !compact" class="chip src">{{ SOURCE_LABEL[item.goal.source] }}</span>
      <button v-if="!editing" type="button" class="link" :disabled="!canAnswer" @click="start">{{ item.goal ? 'Editar' : 'Definir' }}</button>
    </div>
    <form v-if="editing" class="goal-edit" @submit.prevent="save(draft)">
      <textarea v-model="draft" rows="2" maxlength="200" aria-label="Objetivo da sessão" placeholder="O resultado que essa sessão precisa entregar"></textarea>
      <div class="goal-edit-actions">
        <button type="submit" class="btn alt" :disabled="!draft.trim()">Salvar</button>
        <button type="button" class="btn text" @click="editing = false">Cancelar</button>
        <button v-if="item.goal?.source === 'voce'" type="button" class="link" @click="save('')">Voltar ao deduzido</button>
      </div>
    </form>
    <template v-else-if="item.goal">
      <p class="goal-big">{{ item.goal.text }}<span v-if="item.goal.reached" class="chip ok">atingido</span></p>
      <span v-if="total(item.goal)" class="prog wide"><span class="bar"><span :style="{ width: pct(item.goal) + '%' }"></span></span><span class="mono">{{ item.goal.done.length }} de {{ total(item.goal) }}</span></span>
      <div v-if="item.goal.suggest" class="goal-suggest">
        <p>Parece que o objetivo mudou para <b>“{{ item.goal.suggest }}”</b>, pelos seus últimos pedidos.</p>
        <div><button type="button" class="link" @click="save(item.goal.suggest)">Trocar</button><button type="button" class="link" @click="keep">Manter o atual</button></div>
      </div>
      <ol v-if="compact && item.goal.left.length" class="todo">
        <li v-for="(l, i) in item.goal.left" :key="l.item"><span class="mono n">{{ i + 1 }}</span><span>{{ l.item }}</span><span class="mono who" :class="{ you: l.who === 'voce' }">{{ l.who === 'voce' ? 'você' : 'sessão' }}</span></li>
      </ol>
      <div v-else-if="item.goal.left.length">
        <p class="mono list-eye">Falta</p>
        <div v-for="l in item.goal.left" :key="l.item" class="check"><span class="box" aria-hidden="true"></span><span>{{ l.item }}</span><span class="mono who" :class="{ you: l.who === 'voce' }">{{ l.who === 'voce' ? 'espera você' : 'a sessão' }}</span></div>
      </div>
      <button v-if="compact && item.goal.done.length" type="button" class="fold mono" :aria-expanded="doneOpen" @click="doneOpen = !doneOpen">
        <span>✓ {{ item.goal.done.length }} {{ item.goal.done.length === 1 ? 'feito' : 'feitos' }}<template v-if="!doneOpen"> · último: {{ item.goal.done[item.goal.done.length - 1] }}</template></span><span>{{ doneOpen ? '▾' : '▸' }}</span>
      </button>
      <div v-if="item.goal.done.length && (!compact || doneOpen)">
        <p v-if="!compact" class="mono list-eye">Feito</p>
        <div v-for="d in item.goal.done" :key="d" class="check done"><span class="box" aria-hidden="true"><svg width="12" height="12" viewBox="0 0 24 24" fill="none" style="stroke: var(--paper)" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12l5 5L19 7" /></svg></span><span>{{ d }}</span></div>
      </div>
    </template>
    <p v-else class="mono">O Jarbas ainda não deduziu o objetivo desta sessão. Ele lê quando a sessão para; defina você, se quiser.</p>
    <p v-if="msg" class="mono note err" role="status">{{ msg }}</p>
    <label v-if="showAuto && item.scope === 'atua'" class="pick-row auto-row">
      <span class="ses-text">
        <span class="auto-title">Age: segue sozinho nas decisões simples</span>
        <span class="mono path wrap">Responde opções seguras que o Claude recomendou e, se a sessão parar antes do objetivo, manda o próximo passo (até 5 por hora; para se o objetivo não andar em 2). Commit, push, deploy e apagar nunca. Avisa 1 min antes e dá para cancelar.</span>
      </span>
      <input type="checkbox" role="switch" :checked="item.auto" :disabled="!canAnswer" @change="setAuto($event.target.checked)" />
      <span class="tgl" aria-hidden="true"></span>
    </label>
  </section>
</template>
